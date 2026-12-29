"""
Convert RCAEval benchmark cases into the recorded-incident format.

Input (downloaded from Hugging Face into data/rcaeval/):
    cases.parquet                        the index: one row per case, with its answer
    re2ob_checkoutservice_cpu_1/         one folder per downloaded case
        metrics.parquet                  a WIDE table: one row per second, one column per metric
        inject_time.txt, logs.parquet, traces.parquet (logs/traces are used in phase 3)

Output (data/recorded/re2-ob-NNNN/, see ingest/record.py):
    incident.json                       an IncidentRecord
    metrics.parquet                     the same LONG table as our synthetic incidents

The case folder names gives the answer away (checkoutservice, cpu), so recorded incidents
get neutral ids like "re2-ob-0001"; the original name is kept in the record's note.

Command line (converts every downloaded RE2-OB case):
    uv run python -m rca_copilot.ingest.rcaeval
"""

from pathlib import Path

import pandas as pd
from pydantic import BaseModel

from rca_copilot.config import get_settings
from rca_copilot.faults.runner import FaultType
from rca_copilot.ingest.record import (
    IncidentRecord,
    RootCause,
    Signal,
    Source,
    record_dir,
    save_record,
)
from rca_copilot.ingest.synthetic import COLUMNS

# RCAEval's fault names -> our common fault families. A dict: key = RCAEval's "fault"
# column, value = FaultType. RCAEval's "mem" is memory stress, the same family as our
# memory leak for diagnosis: the service's memory climbs until something gives
RCAEVAL_FAULTS = {
    "cpu": FaultType.CPU_SATURATION,
    "mem": FaultType.MEMORY_LEAK,
    "disk": FaultType.DISK_IO,
    "delay": FaultType.NETWORK_DELAY,
    "loss": FaultType.PACKET_LOSS,
    "socket": FaultType.SOCKET_EXHAUSTION,
}

# RCAEval's system names -> the "system" field of our records
SYSTEMS = {"Online Boutique": "online-boutique", "Sock Shop": "sock-shop"}


class CaseInfo(BaseModel):
    """
    The columns we use from one row of cases.parquet (the other 14 are ignored).

    Example row: case="re2ob_checkoutservice_cpu_1", dataset="RE2-OB",
    system_name="Online Boutique", root_cause_service="checkoutservice", fault="cpu",
    inject_time=1705354566, time_start=1705353846, time_end=1705355286 (unix seconds).
    """

    case: str
    dataset: str
    system_name: str
    root_cause_service: str
    fault: str
    inject_time: int
    time_start: int
    time_end: int


def load_cases(rcaeval_dir: Path, dataset: str) -> list[CaseInfo]:
    """
    Every case of one dataset (e.g. "RE2-OB") in the index, sorted by case name.
    Sorting fixes each case's position, so its neutral id never changes, whichever
    cases you happen to have downloaded.
    """
    index = pd.read_parquet(rcaeval_dir / "cases.parquet")
    rows = index[index["dataset"] == dataset].sort_values("case")
    # to_dict("records") gives one dict per row: [{"case": "re2ob_...", "fault": "cpu", ...}]
    return [CaseInfo.model_validate(row) for row in rows.to_dict("records")]


def wide_to_long(wide: pd.DataFrame) -> pd.DataFrame:
    """Turn RCAEval's wide metrics table into our long one (COLUMNS).

    Wide (one row per second, one column per "<service>_<metric>"):
        time        checkoutservice_cpu  frontend-external_latency-50
        1705353846  19.0                 120.0
    Long (one row per sample):
        timestamp                  service            metric      value
        2024-01-15 21:24:06+00:00  checkoutservice    cpu         19.0
        2024-01-15 21:24:06+00:00  frontend-external  latency-50  120.0
    """
    # melt: every non-"time" column become rows of (time, column name, value).
    long = wide.melt(id_vars="time", var_name="column", value_name="value")
    # Split only at the FIRST "_": service names have no "_", but metric names may
    # contain "-" (latency-50), and "frontend-external" is one service.
    parts = long["column"].str.split("_", n=1, expand=True)  # 2 columns: [service, metric]
    frame = pd.DataFrame(
        {
            "timestamp": pd.to_datetime(long["time"], unit="s", utc=True),
            "service": parts[0],
            "metric": parts[1],
            "value": long["value"].astype(float),
        }
    )
    return frame[COLUMNS]


def case_to_record(info: CaseInfo, incident_id: str) -> IncidentRecord:
    """Build the IncidentRecord for one RCAEval case."""

    def utc(seconds: int) -> pd.Timestamp:
        """Unix seconds -> timezone aware UTC time."""
        return pd.Timestamp(seconds, unit="s", tz="UTC")

    return IncidentRecord(
        incident_id=incident_id,
        source=Source.RCAEVAL,
        system=SYSTEMS.get(info.system_name, info.system_name),
        window_start=utc(info.time_start),
        window_end=utc(info.time_end),
        fault_start=utc(info.inject_time),
        fault_end=None,  # RCAEval records only when the fault  was injected
        root_cause=RootCause(
            service=info.root_cause_service,
            fault_type=RCAEVAL_FAULTS[info.fault],
            raw_fault=info.fault,
        ),
        signals=[Signal.METRICS],  # logs and traces are converted in Phase 3
        note=f"rcaeval case {info.case}",
    )


def convert_cases(rcaeval_dir: Path, recorded_root: Path, dataset: str = "RE2-OB") -> list[str]:
    """
    Convert every downloaded case of `daraset`; return the new incident ids.
    """
    prefix = dataset.lower()  # RE2-OB -> re2-ob
    converted = []

    # enumerate(..., start=1) numbers the cases 1, 2, 3, ... in sorted order
    for number, info in enumerate(load_cases(rcaeval_dir, dataset), start=1):
        case_dir = rcaeval_dir / info.case
        if not case_dir.exists():
            continue  # not downloaded; that is fine

        incident_id = f"{prefix}-{number:04d}"  # e.g. "re2-ob-0001"
        save_record(recorded_root, case_to_record(info, incident_id))
        frame = wide_to_long(pd.read_parquet(case_dir / "metrics.parquet"))
        frame.to_parquet(record_dir(recorded_root, incident_id) / "metrics.parquet")
        print(f"{incident_id} <- {info.case}: {len(frame)} rows")
        converted.append(incident_id)
    return converted


def main() -> None:
    """
    CLI: convert every downloaded RE20OB case and print a summary.
    """
    settings = get_settings()
    converted = convert_cases(settings.rcaeval_dir, settings.recorded_dir)
    print(f"converted {len(converted)} RCAEval cases into {settings.recorded_dir}/")


if __name__ == "__main__":
    main()
