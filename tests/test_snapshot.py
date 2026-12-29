"""Tests for incident metric snapshots, using a canned Prometheus response."""

import math
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from rca_copilot.faults.health import ERROR_RATE_QUERY, SAMPLE_INTERVAL_S
from rca_copilot.faults.runner import FAULTS, FaultType, IncidentLabel
from rca_copilot.faults.snapshot import (
    QUERIES,
    SIGNAL_FOR_FAULT,
    MetricsSnapshot,
    Series,
    is_visible,
    load_labels,
    parse_matrix,
    peak,
    typical,
)

# The shape Prometheus returns for a range query (trimmed to what we read).
MATRIX = {
    "status": "success",
    "data": {
        "resultType": "matrix",
        "result": [
            {
                "metric": {"service_name": "payment"},
                "values": [[100.0, "0"], [115.0, "0.1"], [130.0, "NaN"]],
            }
        ],
    },
}


def test_parse_matrix_converts_strings_to_numbers() -> None:
    series = parse_matrix(MATRIX)

    assert series[0].labels == {"service_name": "payment"}
    assert series[0].values[:2] == [(100.0, 0.0), (115.0, 0.1)]


def test_peak_uses_only_the_window_and_skips_nan() -> None:
    snapshot = MetricsSnapshot(
        incident_id="syn-0001",
        window_start=datetime.fromtimestamp(0, UTC),
        window_end=datetime.fromtimestamp(200, UTC),
        step_s=15,
        series={"error_rate": parse_matrix(MATRIX)},
    )

    assert peak(snapshot, "error_rate", "payment", 110, 200) == 0.1  # NaN at t=130 is ignored
    assert peak(snapshot, "error_rate", "payment", 0, 105) == 0.0  # before the fault: calm
    assert peak(snapshot, "error_rate", "cart", 0, 200) == 0.0  # a service with no errors
    assert peak(snapshot, "memory_mb", "payment", 0, 200) == 0.0  # a query we didn't save


def test_typical_is_the_median_and_skips_nan() -> None:
    snapshot = MetricsSnapshot(
        incident_id="syn-0001",
        window_start=datetime.fromtimestamp(0, UTC),
        window_end=datetime.fromtimestamp(200, UTC),
        step_s=15,
        series={"error_rate": parse_matrix(MATRIX)},
    )

    # MATRIX holds 0, 0.1 and NaN; NaN is dropped, so the median of [0.0, 0.1] is 0.05
    assert typical(snapshot, "error_rate", "payment", 0, 200) == 0.05
    assert typical(snapshot, "error_rate", "cart", 0, 200) == 0.0  # no points at all


def test_load_labels_reads_jsonl(tmp_path: Path) -> None:
    label = IncidentLabel(
        incident_id="syn-0001",
        fault_flag="paymentFailure",
        fault_variant="50%",
        root_cause_service="payment",
        root_cause_type=FaultType.SERVICE_ERROR,
        start=datetime(2026, 12, 15, 16, 45, tzinfo=UTC),
        end=datetime(2026, 12, 15, 16, 55, tzinfo=UTC),
        demo_version="3.2.0",
    )
    path = tmp_path / "labels.jsonl"
    path.write_text(label.model_dump_json() + "\n")

    assert load_labels(path) == [label]


def test_query_windows_use_valid_promql_units() -> None:
    """Every [window] must be a number plus a lowercase PromQL unit, like [1m] or [30s].

    PromQL units are case-sensitive: [1M] is rejected by Prometheus with a 400 error.
    """
    queries = [*QUERIES.values(), ERROR_RATE_QUERY]
    windows = [w for q in queries for w in re.findall(r"\[([^\]]+)\]", q)]

    assert windows  # make sure we actually found some
    for window in windows:
        assert re.fullmatch(r"\d+(ms|s|m|h|d|w|y)", window), f"bad window [{window}]"


def test_query_names_match_what_the_code_reads() -> None:
    """SIGNAL_FOR_FAULT and peak() use these names; a renamed key would break them."""
    assert set(QUERIES) == {
        "request_rate",
        "error_rate",
        "latency_p95_ms",
        "memory_mb",
        "cpu_cores",
    }


def test_every_fault_type_has_a_saved_signal() -> None:
    """Each fault we can inject must map to a saved query, or the verdict would crash.

    Only faults in our FAULTS catalog are snapshotted; benchmark-only families (disk_io,
    packet_loss, ...) come with their own recorded data and need no entry.
    """
    injectable = {spec.root_cause_type for spec in FAULTS.values()}
    assert injectable <= set(SIGNAL_FOR_FAULT)


# Each tuple is one test case: (fault type, peak before, peak during, expected verdict).
@pytest.mark.parametrize(
    ("fault_type", "before", "during", "expected"),
    [
        (FaultType.SERVICE_ERROR, 0.0, 0.1, True),  # errors above CALM_THRESHOLD (0.02)
        (FaultType.SERVICE_ERROR, 0.0, 0.01, False),  # tiny errors: just noise
        (FaultType.MEMORY_LEAK, 100.0, 150.0, True),  # memory grew 50%
        (FaultType.MEMORY_LEAK, 100.0, 105.0, False),  # memory grew only 5%
        (FaultType.CPU_SATURATION, 0.5, 2.0, True),  # CPU 4x higher
    ],
)
def test_is_visible(fault_type: FaultType, before: float, during: float, expected: bool) -> None:
    assert is_visible(fault_type, before, during) is expected


# Seconds in one PromQL unit, e.g. "3m" -> 3 * SECONDS_PER_UNIT["m"] = 180 seconds.
SECONDS_PER_UNIT = {"s": 1, "m": 60, "h": 3600}


def test_rate_windows_hold_at_least_two_samples() -> None:
    """rate() returns nothing unless its window spans 2+ samples (60 s apart).

    A [1m] window left every snapshot empty; require at least 3 sample intervals.
    """
    queries = [*QUERIES.values(), ERROR_RATE_QUERY]
    # re.findall returns a list of (number, unit) pairs, e.g. [("3", "m"), ("3", "m")]
    windows = [w for q in queries for w in re.findall(r"\[(\d+)(s|m|h)\]", q)]

    assert windows  # make sure we actually found some
    for number, unit in windows:
        seconds = int(number) * SECONDS_PER_UNIT[unit]
        assert seconds >= 3 * SAMPLE_INTERVAL_S, f"[{number}{unit}] is too short"


def test_nan_survives_a_round_trip_through_json() -> None:
    """NaN is saved as null (JSON has no NaN) and must load back as NaN, not crash."""
    series = Series(labels={"service_name": "cart"}, values=[(0.0, math.nan), (60.0, 1.5)])
    text = series.model_dump_json()
    assert "null" in text  # this is what syn-0036's metrics.json contains

    loaded = Series.model_validate_json(text)
    assert math.isnan(loaded.values[0][1])
    assert loaded.values[1] == (60.0, 1.5)
