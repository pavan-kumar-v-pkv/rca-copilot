"""
Find which metrics moved when an incident started, and rank services by it.

The idea (a "robust z-score"): for every (service, metric) pair, compare its typical
value during the incident with its normal behaviour just before the alert:

    z = |median during incident - median before| / (normal spread before)

A metric that barely moved scores ~0; email's memory jumping from 50 to 90 MB, with a
normal wobble of ~3MB, scores ~13. The service owning the highest-scoring metric is our
first guess for the root cause. This is the classical baseline later phases must beat,
and its top-scoring metrics become evidence for the copilot.

Medians and the MAD (median absolute deviation) are used instead of mean and standard
deviation because one spike barelt moves them.
"""

from datetime import datetime, timedelta

import pandas as pd

# How much normal behaviour to learn from, and how much of the incident to look at
BASELINE = timedelta(minutes=10)
INCIDENT = timedelta(minutes=5)
# MAD * 1.4826 is comparable to a standard deviation for normally distributes noise.
MAD_TO_SIGMA = 1.4826
# Spread floors, so a perfectly flat baseline doesn't divide by ~0: at least 1% of the
# baseline level, and never below MIN_SCALE.
RELATIVE_FLOOR = 0.001
MIN_SCALE = 1e-6
# OTel Demo containers that are the observability/tooling stack, not the shop itself.
# They show up in Docker metrics but can never be the answer, so they are not ranked.
NOT_CANDIDATES = frozenset(
    {
        "flagd",
        "flagd-ui",
        "grafana",
        "load-generator",
        "opamp-server",
        "opensearch",
        "otel-collector",
        "prometheus",
        "telemetry-docs",
    }
)


def mad(values: pd.Series) -> float:
    """
    Median absolute deviation: the median distance of the values from their median.

    Example: [10, 11, 12, 50] has median 11.5 and distances [1.5, 0.5, 0.5, 38.5],
    so MAD = 1.0. The outlier 50 barely matters (a standard deviation would be ~19).
    """
    return float((values - values.median()).abs().median())


def score_metrics(frame: pd.DataFrame, alert_time: datetime) -> pd.DataFrame:
    """
    Score every (service, metric) of one incident; highest z first.

    frame is a recorded metrics table (columns timestamp, service, metric, value).
    Returns one row per (service, metric), e.g.
        service  metric     baseline  incident  z
        email    memory_mb  50.2      88.1      12.6
        cart     cpu_cores  0.05      0.05      0.0
    """
    ts = frame["timestamp"]
    before = frame[(ts >= alert_time - BASELINE) & (ts < alert_time)]
    during = frame[(ts >= alert_time) & (ts < alert_time + INCIDENT)]
    keys = ["service", "metric"]

    # One row per (service, metric): its normal level and mormal spread before the alert
    normal = before.groupby(keys)["value"].agg(baseline="median", spread=mad)
    # one row per (service, metric): its typical level during the incident.
    now = during.groupby(keys)["value"].median().rename("incident")

    # how="left" keeps every metric seen during the incident; even if it has no rows
    # before (e.g. a service's error_rate only exists once it starts failing).
    table = now.to_frame().join(normal, how="left")
    table["baseline"] = table["baseline"].fillna(0.0)  # no rows before = it was 0
    table["spread"] = table["spread"].fillna(0.0)

    floor = (RELATIVE_FLOOR * table["baseline"].abs()).clip(lower=MIN_SCALE)
    scale = (MAD_TO_SIGMA * table["spread"]).clip(lower=floor)
    table["z"] = (table["incident"] - table["baseline"]).abs() / scale
    result = table.reset_index()[["service", "metric", "baseline", "incident", "z"]]
    return result.sort_values("z", ascending=False, ignore_index=True)


def rank_services(scores: pd.DataFrame) -> list[str]:
    """
    Services ordered by their signle most anomalous metric (most suspicious first).
    """
    candidates = scores[~scores["service"].isin(NOT_CANDIDATES)]
    # groupby(...).max(): for each service, the highest z among its metrics
    worst = candidates.groupby("service")["z"].max().sort_values(ascending=False)
    return [str(service) for service in worst.index]
