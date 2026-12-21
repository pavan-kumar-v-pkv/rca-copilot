"""Tests for incident metric snapshots, using a canned Prometheus response."""

import re
from datetime import UTC, datetime
from pathlib import Path

from rca_copilot.faults.health import ERROR_RATE_QUERY, SAMPLE_INTERVAL_S
from rca_copilot.faults.runner import FaultType, IncidentLabel
from rca_copilot.faults.snapshot import (
    QUERIES,
    MetricsSnapshot,
    load_labels,
    parse_matrix,
    peak_errors,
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


def test_peak_errors_uses_only_the_window_and_skips_nan() -> None:
    snapshot = MetricsSnapshot(
        incident_id="syn-0001",
        window_start=datetime.fromtimestamp(0, UTC),
        window_end=datetime.fromtimestamp(200, UTC),
        step_s=15,
        series={"error_rate": parse_matrix(MATRIX)},
    )

    assert peak_errors(snapshot, "payment", 110, 200) == 0.1  # the NaN at t=130 is ignored
    assert peak_errors(snapshot, "payment", 0, 105) == 0.0  # before the fault: calm
    assert peak_errors(snapshot, "cart", 0, 200) == 0.0  # a service with no errors at all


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
    """peak_errors() reads series["error_rate"]; a renamed key would crash it later."""
    assert set(QUERIES) == {"request_rate", "error_rate", "latency_p95_ms"}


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
