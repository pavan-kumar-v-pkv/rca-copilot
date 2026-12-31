"""Tests for the robust z-score metric baseline (rca_copilot.detect.metric_anomalies)."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pandas as pd

from rca_copilot.detect.metric_anomalies import mad, rank_services, score_metrics

ALERT = datetime(2026, 12, 21, 14, 30, tzinfo=UTC)
# One row of a recorded metrics table: (timestamp, service, metric, value).
Row = tuple[datetime, str, str, float]


def minute_rows(service: str, metric: str, values: Sequence[float], start: datetime) -> list[Row]:
    """Rows (timestamp, service, metric, value), one per minute from `start`."""
    return [
        (start + timedelta(minutes=i), service, metric, value) for i, value in enumerate(values)
    ]


def make_frame() -> pd.DataFrame:
    """email memory jumps from ~50 to ~90 at the alert; cart CPU stays flat;
    cart's error_rate only appears after the alert; flagd (tooling) goes wild."""
    before = ALERT - timedelta(minutes=10)
    rows = (
        minute_rows("email", "memory_mb", [50, 52, 49, 51, 50, 48, 50, 51, 49, 50], before)
        + minute_rows("email", "memory_mb", [85, 88, 90, 91, 89], ALERT)
        + minute_rows("cart", "cpu_cores", [0.05] * 15, before)
        + minute_rows("cart", "error_rate", [0.02, 0.03, 0.02, 0.02, 0.03], ALERT)
        + minute_rows("flagd", "memory_mb", [10] * 10 + [900] * 5, before)
    )
    return pd.DataFrame(rows, columns=["timestamp", "service", "metric", "value"])


def test_mad_ignores_one_outlier() -> None:
    assert mad(pd.Series([10.0, 11.0, 12.0, 50.0])) == 1.0


def value_of(scores: pd.DataFrame, service: str, metric: str, column: str) -> float:
    """One cell of the scores table, e.g. the "z" of ("email", "memory_mb")."""
    row = scores[(scores["service"] == service) & (scores["metric"] == metric)]
    return float(row[column].iloc[0])  # .iloc[0] = the first (only) matching row


def test_the_jumping_metric_scores_highest_and_flat_ones_score_zero() -> None:
    scores = score_metrics(make_frame(), ALERT)

    assert value_of(scores, "email", "memory_mb", "z") > 10
    assert value_of(scores, "cart", "cpu_cores", "z") == 0
    # error_rate had no rows before the alert, so its baseline counts as 0, not missing
    assert value_of(scores, "cart", "error_rate", "baseline") == 0


def test_rank_services_skips_tooling_containers() -> None:
    ranking = rank_services(score_metrics(make_frame(), ALERT))

    assert "flagd" not in ranking  # it moved the most, but it is never the answer
    assert ranking[0] in {"email", "cart"}
    assert set(ranking) == {"email", "cart"}
