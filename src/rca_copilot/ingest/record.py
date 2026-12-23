"""
The recorded-incident format: one shape for every incident we evaluate on.

Synthetic incidents (our OTel Demo runs) and benchmark incidents (RCAEval now,
OpenRCA maybe later) are converted into this format once. Every later phase (evidence bundles,
baselines, evals, MCP tools) then reads only this format, never a live Prometheus,
so an incident can be relayed long after the demo that produced it was shut down.

See docs/adr/0003-recorded-incident-format.md for why.

On disk, one folder per incident:
    data/recorded/<incident_id>/
        incident.json      # an IncidentRecord (below): what happened, when and where
        metrics.parquest    # added in the next step: one row per sample
"""

from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import AwareDatetime, BaseModel, Field, model_validator

from rca_copilot.faults.runner import FaultType


class Source(StrEnum):
    """Where an incident came from."""

    SYNTHETIC = "synthetic"  # our fault runner on the OTel Demo
    RCAEVAL = "rcaeval"  # the RCAEval benchmark (MIT licence)
    OPENRCA = "openrca"  # the OpenRCA benchmark (later, if disk allows)


class Signal(StrEnum):
    """A kind of telemetry an incident has recorded."""

    METRICS = "metrics"
    LOGS = "logs"
    TRACES = "traces"


class RootCause(BaseModel):
    """
    The ground-truth answer the copilot must find.

    Example:
        RootCause(
            service="email",
            fault_type=FaultType.MEMORY_LEAK,
            raw_fault="emailMemoryLeak=1000x",
        )
    """

    service: str  # the service where the fault was injected, e.g. "email"
    fault_type: FaultType  # our common fault family, so sources can be compared
    raw_fault: str  # the source's own name for it, kept for traceability, e.g. "mem"


class IncidentRecord(BaseModel):
    """
    Everything we know about one incident, except the telemetry itself.

    All times are timezon-aware (AwareDatetime). A native time like 12:26 is refused,
    because we could not tell whether it means UTC or local time (IST).
    """

    incident_id: str  # unique across source, e.g. "syn-0012" or "re2-ob-cartservice-cpu-1"
    source: Source
    system: str  # the system that failed, e.g. "otel-demo-3.2.0" or "online-boutique"
    window_start: AwareDatetime  # first moment of recorded telemetry
    window_end: AwareDatetime  # last moment of recorded telemetry
    fault_start: AwareDatetime  # when the fault was switched on
    fault_end: AwareDatetime | None  # when it was switched off; benchmarks often omit it
    # Ground truth for this incident; signal availability is recorded below.
    root_cause: RootCause
    # min_length = 1: an incident with no telemetry at all is useless, so refuse it.
    signals: list[Signal] = Field(
        min_length=1
    )  # False for incidents we keep for the record but must not evaluate on, e.g. the
    # productCatalogFailure runs where the fault never actually fired
    valid: bool = True
    note: str = ""  # why it is invalid, or anything unusual about it

    @model_validator(mode="after")
    def times_are_in_order(self) -> Self:
        """
        Refuse impossible timelines: the fault must sit inside the recorded window.
        """
        if not self.window_start <= self.fault_start <= self.window_end:
            raise ValueError("fault_start must be inside [window_start, window_end]")
        if self.fault_end is not None and not self.fault_start <= self.fault_end:
            raise ValueError("fault_end must not be before fault_start")
        return self


def record_dir(recorded_root: Path, incident_id: str) -> Path:
    """
    Folder of one recorded incident: data/recorded/<incident_id/.
    """
    return recorded_root / incident_id


def save_record(recorded_root: Path, record: IncidentRecord) -> Path:
    """
    Write record to <its folder>/incident.json and return that file's path.
    """
    path = record_dir(recorded_root, record.incident_id) / "incident.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.model_dump_json(indent=2) + "\n")
    return path


def load_record(recorded_root: Path, incident_id: str) -> IncidentRecord:
    """
    Read one incident.json back into an IncidentRecord (validating it again).
    """
    path = record_dir(recorded_root, incident_id) / "incident.json"
    return IncidentRecord.model_validate_json(path.read_text())
