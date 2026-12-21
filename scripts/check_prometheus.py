"""
Diagnose incident snapshots: does Prometheus return data for the last few minutes?

Runs the exact queries that snapshot.py saves (QUERIES), over the last 10 minutes, and
prints how many time series each one returns. If every count is 0 while the demo is
running, snapshots will be empty too, and we know the problem is in Prometheus, not
in the incident code.

Usage (demo must be running, wait ~3 minutes after `make up`):
    uv run python scripts/check_prometheus.py
"""

from datetime import UTC, datetime, timedelta

from rca_copilot.config import get_settings
from rca_copilot.faults.snapshot import QUERIES, query_range


def main() -> None:
    url = get_settings().prometheus_url
    end = datetime.now(UTC)
    start = end - timedelta(minutes=10)

    # QUERIES is a dict = a short name we chose, value = the PromQL text.
    # e.g. {"request_rate": "sum by (service_name) (rate(...[1m]))", "error_rate": ...}
    for name, promql in QUERIES.items():
        # query_range returns a list of Secries, one per service, e.g.
        # [Series(labels={"service_name": "cart"}, values=[(1797..., 2.1) ...]), ...]
        series_list = query_range(url, promql, start, end)
        # count the data points across all series, to see if values exist, not just names.
        points = sum(len(series.values) for series in series_list)
        services = sorted(series.labels.get("service_name", "?") for series in series_list)
        print(f"{name:15} {len(series_list):3} series, {points:5} points {services[:5]}")


if __name__ == "__main__":
    main()
