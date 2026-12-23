"""Tests for the recorded-incident format (rca_copilot.ingest.record)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from rca_copilot.faults.runner import FaultType
from rca_copilot.ingest.record import (
    IncidentRecord,
    RootCause,
    Signal,
    Source,
    load_record,
    save_record,
)

FAULT_START = datetime(2026, 12, 21, 14, 30, tzinfo=UTC)


def make_record(**changes: Any) -> IncidentRecord:
    """A valid synthetic record; `changes` overrides any field, e.g. valid=False."""
    # fields is a dict: key = an IncidentRecord field name, value = what to put in it
    fields: dict[str, Any] = {
        "incident_id": "syn-0012",
        "source": Source.SYNTHETIC,
        "system": "otel-demo-3.2.0",
        "window_start": FAULT_START - timedelta(minutes=10),
        "window_end": FAULT_START + timedelta(minutes=10),
        "fault_start": FAULT_START,
        "fault_end": FAULT_START + timedelta(minutes=5),
        "root_cause": RootCause(
            service="email", fault_type=FaultType.MEMORY_LEAK, raw_fault="emailMemoryLeak=1000x"
        ),
        "signals": [Signal.METRICS],
    }
    fields.update(changes)  # e.g. {"signals": []} replaces just that one field
    return IncidentRecord(**fields)


def test_save_then_load_gives_the_same_record(tmp_path: Path) -> None:
    record = make_record()
    path = save_record(tmp_path, record)

    assert path == tmp_path / "syn-0012" / "incident.json"
    assert load_record(tmp_path, "syn-0012") == record


def test_naive_times_are_refused() -> None:
    """A time without a timezone is ambiguous (UTC? IST?), so validation rejects it."""
    with pytest.raises(ValidationError):
        make_record(fault_start=datetime(2026, 12, 21, 14, 30))


# Each dict is one test case: the fields to break in an otherwise valid record.
@pytest.mark.parametrize(
    "changes",
    [
        {"fault_start": FAULT_START + timedelta(hours=1)},  # fault after the window ends
        {"fault_end": FAULT_START - timedelta(minutes=1)},  # fault ends before it starts
        {"signals": []},  # no telemetry at all
    ],
)
def test_impossible_records_are_refused(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        make_record(**changes)


def test_benchmarks_may_omit_fault_end() -> None:
    """RCAEval only records when a fault started, so fault_end may be None."""
    assert make_record(fault_end=None).fault_end is None
