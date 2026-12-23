"""Tests for converting synthetic incidents into the recorded format."""

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from rca_copilot.faults.runner import FaultType, IncidentLabel
from rca_copilot.faults.snapshot import MetricsSnapshot, Series
from rca_copilot.ingest.record import load_record
from rca_copilot.ingest.synthetic import COLUMNS, convert_all, snapshot_to_frame

START = datetime(2026, 12, 21, 14, 30, tzinfo=UTC)
END = datetime(2026, 12, 21, 14, 35, tzinfo=UTC)

# A tiny snapshot: 2 memory samples for email and 1 error sample for cart.
SNAPSHOT = MetricsSnapshot(
    incident_id="syn-0001",
    window_start=datetime(2026, 12, 21, 14, 20, tzinfo=UTC),
    window_end=datetime(2026, 12, 21, 14, 40, tzinfo=UTC),
    step_s=60,
    series={
        "memory_mb": [Series(labels={"service_name": "email"}, values=[(0.0, 52.0), (60.0, 44.0)])],
        "error_rate": [Series(labels={"service_name": "cart"}, values=[(0.0, 0.1)])],
    },
)


def make_label(incident_id: str) -> IncidentLabel:
    """A ground-truth label for an email memory leak with the given id."""
    return IncidentLabel(
        incident_id=incident_id,
        fault_flag="emailMemoryLeak",
        fault_variant="1000x",
        root_cause_service="email",
        root_cause_type=FaultType.MEMORY_LEAK,
        start=START,
        end=END,
        demo_version="3.2.0",
    )


def test_snapshot_becomes_one_row_per_sample() -> None:
    frame = snapshot_to_frame(SNAPSHOT)

    assert list(frame.columns) == COLUMNS
    assert len(frame) == 3  # 2 email samples + 1 cart sample
    first = frame.iloc[0]  # .iloc[0] = the first row
    assert (first["service"], first["metric"], first["value"]) == ("email", "memory_mb", 52.0)
    assert first["timestamp"] == pd.Timestamp(0, unit="s", tz="UTC")  # timezone-aware


def test_convert_all_writes_records_and_respects_markers(tmp_path: Path) -> None:
    """syn-0001 is fine, syn-0002 is INVALID, syn-0003 has no metrics at all."""
    incidents = tmp_path / "incidents"
    labels_path = incidents / "labels.jsonl"
    incidents.mkdir()
    labels_path.write_text(
        "".join(make_label(f"syn-000{n}").model_dump_json() + "\n" for n in (1, 2, 3))
    )
    for incident_id in ("syn-0001", "syn-0002"):
        (incidents / incident_id).mkdir()
        (incidents / incident_id / "metrics.json").write_text(SNAPSHOT.model_dump_json())
    (incidents / "syn-0002" / "INVALID").write_text("fault never fired\n")

    recorded = tmp_path / "recorded"
    assert convert_all(labels_path, recorded) == ["syn-0001", "syn-0002"]

    good = load_record(recorded, "syn-0001")
    assert good.valid
    assert good.root_cause.raw_fault == "emailMemoryLeak=1000x"
    assert not load_record(recorded, "syn-0002").valid
    assert load_record(recorded, "syn-0002").note == "fault never fired"
    # The parquet file reads back to the same 3 rows.
    assert len(pd.read_parquet(recorded / "syn-0001" / "metrics.parquet")) == 3
