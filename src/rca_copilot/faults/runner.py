"""
Inject one known fault for a fixed time and record its ground-truth label.

Each run: turn all flags off, switch one fault on, wait, turn it off again, then
append an IncidentLabel (what broke, where, and when) to
`data/incidents/label.jsonl`.
Because we caused the fault ourselves, the label is the right answer for free.

Command line:
    uv run python -m rca_copilot.faults.runner list
    uv run python -m rca_copilot.faults.runner run cartFailure --minutes 10
"""

import argparse
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from rca_copilot.config import get_settings
from rca_copilot.faults.flags import FLAG_FILE, reset_all, set_flag


class FaultType(StrEnum):
    """
    The fault families our diagnosis must name. Grows as we add injectors.
    """

    CPU_SATURATION = "cpu_saturation"
    MEMORY_LEAK = "memory_leak"
    SERVICE_ERROR = "service_error"  # the service itself returns errors
    DEPENDENCY_DOWN = "dependency_down"  # something the service relies on in unreachable
    # Families that so far only come from the RCAEval benchmarks (we cannot inject them yet).
    DISK_IO = "disk_io"  # heavy disk reads/writes slow the service down
    NETWORK_DELAY = "network_delay"  # extra latency on the service's network
    PACKET_LOSS = "packet_loss"  # a share of the service's network packets are dropped
    SOCKET_EXHAUSTION = "socket_exhaustion"  # the service runs out of network sockets


@dataclass(frozen=True)
class FaultSpec:
    """
    One injectable fault: which flag/variant to set and what the right answer is.
    """

    flag: str
    variant: str
    root_cause_service: str  # must match service.name seen in traces
    root_cause_type: FaultType


# The faults we trust the labels for. Keyed by the flag name you type on the CLI.
FAULTS: dict[str, FaultSpec] = {
    spec.flag: spec
    for spec in [
        FaultSpec("adHighCpu", "on", "ad", FaultType.CPU_SATURATION),
        FaultSpec("adFailure", "on", "ad", FaultType.SERVICE_ERROR),
        # Cart reports "can't reach redis", but redis is healthy: the cart's own
        # Storage access is what fails, so the label points at cart
        FaultSpec("cartFailure", "50%", "cart", FaultType.DEPENDENCY_DOWN),
        FaultSpec("emailMemoryLeak", "1000x", "email", FaultType.MEMORY_LEAK),
        FaultSpec("paymentFailure", "50%", "payment", FaultType.SERVICE_ERROR),
        FaultSpec("productCatalogFailure", "on", "product-catalog", FaultType.SERVICE_ERROR),
    ]
}


class IncidentLabel(BaseModel):
    """
    Ground truth for one injected incident. Phase 2 extends this into the full format.
    """

    incident_id: str  # e.g. "syn-001"
    source: Literal["synthetic"] = "synthetic"
    fault_flag: str
    fault_variant: str
    root_cause_service: str
    root_cause_type: FaultType
    start: datetime  # UTC, when the flag was switched on
    end: datetime  # UTC, when it was switched off again
    demo_version: str


def next_incident_id(labels_path: Path) -> str:
    """
    Number incidents in order: one line per incident, so count the lines.
    """
    count = len(labels_path.read_text().splitlines()) if labels_path.exists() else 0
    return f"syn-{count + 1:04d}"


def run_fault(spec: FaultSpec, flag_file: Path, labels_path: Path, seconds: float) -> IncidentLabel:
    """
    Inject `spec` for `seconds`, always heal afterwards, then save and return its label.
    """
    reset_all(flag_file)  # start from a healthy system, so only one fault is active
    set_flag(flag_file, spec.flag, spec.variant)
    start = datetime.now(UTC)
    try:
        time.sleep(seconds)
    finally:
        # `finally` run even on Ctrl-C or a crash, so we never leave the shop broken
        reset_all(flag_file)
    end = datetime.now(UTC)

    label = IncidentLabel(
        incident_id=next_incident_id(labels_path),
        fault_flag=spec.flag,
        fault_variant=spec.variant,
        root_cause_service=spec.root_cause_service,
        root_cause_type=spec.root_cause_type,
        start=start,
        end=end,
        demo_version=get_settings().otel_demo_version,
    )
    labels_path.parent.mkdir(parents=True, exist_ok=True)

    # Append mode: earlier labels are never rewritten. One JSON object per line (JSONL)
    with labels_path.open("a") as f:
        f.write(label.model_dump_json() + "\n")
    return label


def main() -> None:
    """CLI: list the known faults, or run one and record its label."""
    parser = argparse.ArgumentParser(description="Inject a labelled fault into the OTel Demo.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show the faults we can inject and their labels")
    run_cmd = commands.add_parser("run", help="inject one fault and record its label")
    run_cmd.add_argument("fault", choices=sorted(FAULTS), help="flag name of the fault")
    run_cmd.add_argument("--minutes", type=float, default=10, help="how long to keep it on")
    args = parser.parse_args()

    if args.command == "list":
        for spec in FAULTS.values():
            answer = f"{spec.root_cause_service}/{spec.root_cause_type}"
            print(f"{spec.flag:22} {spec.variant:5} -> {answer}")
        return

    settings = get_settings()
    flag_file = settings.otel_demo_dir / FLAG_FILE
    if not flag_file.exists():
        sys.exit(f"flag file not found: {flag_file} (check OTEL_DEMO_DIR in .env)")
    spec = FAULTS[args.fault]
    print(f"injecting {spec.flag}={spec.variant} for {args.minutes} min (Ctrl-C heals early)")
    label = run_fault(spec, flag_file, settings.labels_path, args.minutes * 60)
    print(f"recorded {label.incident_id}: {label.start:%H:%M:%S} -> {label.end:%H:%M:%S} UTC")


if __name__ == "__main__":
    main()
