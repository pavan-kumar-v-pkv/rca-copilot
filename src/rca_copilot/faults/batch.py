"""
Generate many labelled incidents unattended, e.g. overnight.

For rach incident: wait until is calm, inject one fault for a while, heal,
record the label, then cool down so the next incident starts from a clean baseline.

Command line (demo must be running: `make up` first):
    uv run python -m rca_copilot.faults.batch --count 12 --minutes 5 --cooldown 5
"""

import argparse
import random
import sys
import time

import httpx

from rca_copilot.config import get_settings
from rca_copilot.faults.flags import FLAG_FILE, reset_all
from rca_copilot.faults.health import wait_until_calm
from rca_copilot.faults.runner import FAULTS, FaultSpec, run_fault
from rca_copilot.faults.snapshot import save_missing_snapshots


def plan_faults(count: int, seed: int) -> list[FaultSpec]:
    """
    Pick `count` faults so each fault type appears about equally often.
    We shuffle the full catalog once per round instead of drawing at random,
    so the dataset stays balanced (no fault gets 5 incidents while another gets 0).
    The seed makes the plan repeatable: same seed, same order.
    """
    rng = random.Random(seed)
    plan: list[FaultSpec] = []
    while len(plan) < count:
        round_ = list(FAULTS.values())
        rng.shuffle(round_)
        plan.extend(round_)
    return plan[:count]


def main() -> None:
    """CLI: run a balanced batch of labelled incidents."""
    parser = argparse.ArgumentParser(description="Generate labelled incidents unattended.")
    parser.add_argument("--count", type=int, default=12, help="how many incidents")
    parser.add_argument("--minutes", type=float, default=5, help="how long each fault stays on")
    parser.add_argument("--cooldown", type=float, default=5, help="minutes to rest after each")
    parser.add_argument("--seed", type=int, default=42, help="seed for the fault order")
    args = parser.parse_args()

    settings = get_settings()
    flag_file = settings.otel_demo_dir / FLAG_FILE
    if not flag_file.exists():
        sys.exit(f"flag file not found: {flag_file} (check OTEL_DEMO_DIR in .env)")
    reset_all(flag_file)  # never start with a fault left on from an earlier run

    plan = plan_faults(args.count, args.seed)
    total_min = args.count * (args.minutes + args.cooldown)
    print(f"plan: {args.count} incidents, about {total_min:.0f} min plus calm-waits")

    for number, spec in enumerate(plan, start=1):
        print(f"[{number}/{args.count}] waiting for a calm system before {spec.flag}")
        if not wait_until_calm(settings.prometheus_url, timeout_s=15 * 60):
            # Skip rather than record an incident with a hidden second cause.
            print(" still not calm after 15 min; skipping this incident")
            continue
        label = run_fault(spec, flag_file, settings.labels_path, args.minutes * 60)
        print(f"    recorded {label.incident_id} ({spec.flag}); cooling down")
        time.sleep(args.cooldown * 60)
        # Save metrics now: the cool-down covered the recovery window, and the data
        # disappears at `make down`
        try:
            save_missing_snapshots(settings.labels_path, settings.prometheus_url)
        except httpx.HTTPError as err:
            # A failed save must not stop an overnight run: the label is already on disk,
            # and the next loop retries any incident that still has no metrics.json.
            print(f"  could not save metrics: {err}")
    print("batch finished")


if __name__ == "__main__":
    main()
