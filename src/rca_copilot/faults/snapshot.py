"""
Save each incident's metrics to disk before the demo is stopped.

The demo's Prometheus keeps its data inside its container, and `make down` delete the
container, so every incident's metrics vanish at shutdown. This module copies the time
series around each incident into data/incidents/<incident_id>/metrics.json, and reports
whether the fault is actually visible in them.

Command line (demo must be running, and the incidents must be from this session):
    uv run python -m rca_copilot.faults.snapshot
"""

import math
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Annotated, Any

import httpx
from pydantic import BaseModel, BeforeValidator

from rca_copilot.config import get_settings
from rca_copilot.faults.health import (
    CALM_THRESHOLD,
    ERROR_RATE_QUERY,
    RATE_WINDOW,
    SAMPLE_INTERVAL_S,
)
from rca_copilot.faults.runner import FaultType, IncidentLabel

# RED metrics per service, from the span-derived counters we explored in Prometheus.
# Same RATE_WINDOW as health.py, so "calm" and the snapshots measure errors the same way.
#
# QUERIES is a dict: key = a short name we choose, value = the PromQL text to run.
#   {"request_rate": "sum by (service_name) (rate(...[3m]))", "error_rate": "...", ...}
# The keys become the keys of MetricsSnapshot.series, and SIGNAL_FOR_FAULT (below) names
# them, so keep these exact names (a test checks them).
QUERIES = {
    # requests per second, per service
    "request_rate": (
        "sum by (service_name) (rate(traces_span_metrics_calls_total[" + RATE_WINDOW + "]))"
    ),
    # failed requests per second, per service (spans whose status is ERROR)
    "error_rate": ERROR_RATE_QUERY,
    # 95th-percentile latency in milliseconds, per service, from the duration histogram
    "latency_p95_ms": (
        "histogram_quantile(0.95, "
        "sum by (service_name, le) "
        "(rate(traces_span_metrics_duration_milliseconds_bucket[" + RATE_WINDOW + "])))"
    ),
    # Memory in use per container, in megabytes (bytes / 1048576). Memory is a level, not
    # a counter, so no rate() is needed. Docker metrics label the container as
    # container_name, so label_replace copies it into service_name, the same label the
    # span queries use (the demo names each container after its service, e.g. "email").
    "memory_mb": (
        "sum by (service_name) (label_replace(container_memory_usage_total_bytes, "
        '"service_name", "$1", "container_name", "(.*)")) / 1048576'
    ),
    # CPU cores in use per container (1.0 = one full core). We take the rate of the CPU-time
    # counter (nanoseconds) and divide by 1e9 (ns per second): CPU-seconds per second.
    # Not container_cpu_utilization_ratio: on OrbStack it behaved like an average since
    # the container started, so it rose slowly and stayed high after the fault ended.
    "cpu_cores": (
        "sum by (service_name) (label_replace(rate(container_cpu_usage_nanoseconds_total["
        + RATE_WINDOW
        + ']), "service_name", "$1", "container_name", "(.*)")) / 1e9'
    ),
}
# Which saved query shows each kind of fault. A dict: key = FaultType, value = a QUERIES key.
#   e.g. SIGNAL_FOR_FAULT[FaultType.MEMORY_LEAK] == "memory_mb"
SIGNAL_FOR_FAULT = {
    FaultType.SERVICE_ERROR: "error_rate",
    FaultType.DEPENDENCY_DOWN: "error_rate",
    FaultType.MEMORY_LEAK: "memory_mb",
    FaultType.CPU_SATURATION: "cpu_cores",
}
# Errors are ~0 when calm, so a fixed threshold (CALM_THRESHOLD) works for them. Memory and
# CPU are never 0, so they count as visible when the peak during the fault is at least
# GROWTH_FACTOR times their typical (median) level before it (1.2 = 20% higher).
# We use the median, not the peak, before the fault: email's calm memory jumped between
# 44 and 54 MB, and once such spike should not hide a real leak.
GROWTH_FACTOR = 1.2
# Keep some normal time before the fault (the baseline) and after it (the recovery).
BEFORE = timedelta(minutes=10)
AFTER = timedelta(minutes=5)
# One point per sample interval (60 s). A smaller step would only repeat the same value.
STEP_S = SAMPLE_INTERVAL_S


def none_to_nan(value: Any) -> Any:
    """Turn a JSON null back into NaN; pass every other value through unchanged."""
    return math.nan if value is None else value


# A float that may be NaN ("no data at this moment", e.g. p95 latency with no requests).
# JSON has no NaN, so pydantic writes NaN as null in metrics.json. Reading the file back,
# BeforeValidator runs none_to_nan first, so that null becomes NaN again instead of an error.
MaybeNan = Annotated[float, BeforeValidator(none_to_nan)]


class Series(BaseModel):
    """
    one time series: its labels (e.g. service_name) and (unix_time, value) points.
    """

    labels: dict[str, str]
    values: list[tuple[float, MaybeNan]]  # (unix_time, value); value may be NaN


class MetricsSnapshot(BaseModel):
    """
    Everything we saved for one incident's metrics.
    """

    incident_id: str
    window_start: datetime
    window_end: datetime
    step_s: int
    series: dict[str, list[Series]]  # query name -> one series per service


def parse_matrix(response_json: dict[str, Any]) -> list[Series]:
    """
    Turn a Prometheus range-query response into a list of Series.
    """
    return [
        Series(
            labels={str(k): str(v) for k, v in item["metric"].items()},
            # Prometheus sends values as strings ("0.1"); "NaN" appears when there's no data.
            values=[(float(t), float(v)) for t, v in item["values"]],
        )
        for item in response_json["data"]["result"]
    ]


def query_range(url: str, query: str, start: datetime, end: datetime) -> list[Series]:
    """
    Ask Prometheus for `query` evaluated every STEP_S seconds between start and end.
    """
    response = httpx.get(
        f"{url}/api/v1/query_range",
        params={"query": query, "start": start.timestamp(), "end": end.timestamp(), "step": STEP_S},
        timeout=30,
    )
    response.raise_for_status()
    return parse_matrix(response.json())


def take_snapshot(label: IncidentLabel, url: str) -> MetricsSnapshot:
    """
    Fetch every query in QUERIES for the window around one incident.
    """
    start, end = label.start - BEFORE, label.end + AFTER
    return MetricsSnapshot(
        incident_id=label.incident_id,
        window_start=start,
        window_end=end,
        step_s=STEP_S,
        series={name: query_range(url, q, start, end) for name, q in QUERIES.items()},
    )


def points_in(
    snapshot: MetricsSnapshot, query: str, service: str, start: float, end: float
) -> list[float]:
    """
    All values of one saved query for `service` between two unix times, NaNs dropped.

    `query` is a QUERIES key, e.g. "error_rate" or "memory_mb".
    Return a plain list of numbers in time order,  e.g. [52.0, 44.0, 50.0], or [] if there are none.
    """
    return [
        value
        # snapshot.series[query] is a list of Series, one per service
        for series in snapshot.series.get(query, [])
        if series.labels.get("service_name") == service
        for t, value in series.values
        if start <= t <= end and value == value
    ]


def peak(snapshot: MetricsSnapshot, query: str, service: str, start: float, end: float) -> float:
    """
    Highest value in the window (0 if none: for error_rate, no errors at all).
    """
    return max(points_in(snapshot, query, service, start, end), default=0.0)


def typical(snapshot: MetricsSnapshot, query: str, service: str, start: float, end: float) -> float:
    """
    Median value in the window (0 if none): the usual level, ignoring one-off spikes.
    """
    points = points_in(snapshot, query, service, start, end)
    return median(points) if points else 0.0


def is_visible(fault_type: FaultType, before: float, during: float) -> bool:
    """Did the fault's signal clearly move? (see SIGNAL_FOR_FAULT and GROWTH_FACTOR)

    `before` is the typical (median) level before the fault, `during` the peak during it.
    """
    if SIGNAL_FOR_FAULT[fault_type] == "error_rate":
        return during > CALM_THRESHOLD
    return during > before * GROWTH_FACTOR


def snapshot_path(incidents_dir: Path, incident_id: str) -> Path:
    """
    Where one incident's metrics live:
    data/incidents/<incident_id>/metrics.json
    """
    return incidents_dir / incident_id / "metrics.json"


def load_labels(labels_path: Path) -> list[IncidentLabel]:
    """
    Read every label from the JSONL file (one IncidentLabel per line).
    """
    if not labels_path.exists():
        return []
    lines = labels_path.read_text().splitlines()
    return [IncidentLabel.model_validate_json(line) for line in lines if line.strip()]


def save_missing_snapshots(labels_path: Path, url: str) -> None:
    """
    Snapshot every labelled incident that has no metricsjson yet, and report it.
    """
    incidents_dir = labels_path.parent
    for label in load_labels(labels_path):
        path = snapshot_path(incidents_dir, label.incident_id)
        # A marker file records "we tried, the data was already gone", so we don't retry.
        missing_marker = path.with_name("NO_METRICS")
        if path.exists() or missing_marker.exists():
            continue  # already handled; never overwrite (the data may be gone now)

        snapshot = take_snapshot(label, url)
        path.parent.mkdir(parents=True, exist_ok=True)
        if not any(snapshot.series.values()):
            print(f"{label.incident_id}: no data left in Prometheus (demo was restarted)")
            missing_marker.touch()
            continue
        path.write_text(snapshot.model_dump_json(indent=2))

        # Is the fault visible? Compare the root service's signal during vs before it.
        service = label.root_cause_service
        signal = SIGNAL_FOR_FAULT[label.root_cause_type]  # e.g. "memory_mb" for a leak
        fault_start, fault_end = label.start.timestamp(), label.end.timestamp()
        during = peak(snapshot, signal, service, fault_start, fault_end)
        window_start = snapshot.window_start.timestamp()
        before = typical(snapshot, signal, service, window_start, fault_start)
        verdict = "VISIBLE" if is_visible(label.root_cause_type, before, during) else "not visible"
        print(
            f"{label.incident_id} {label.fault_flag:22} {service:16} {signal:15} "
            f"typical before={before:.3f} peak during={during:.3f} -> {verdict}"
        )


def main() -> None:
    """
    CLI: snapshot every incident that has no saved metrics yet.
    """
    settings = get_settings()
    save_missing_snapshots(settings.labels_path, settings.prometheus_url)


if __name__ == "__main__":
    main()
