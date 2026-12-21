"""
Decide whether the demo is "calm" (healthy) using Prometheus error rates.

We only inject a fault into a calm systemo. Otherwise an incident could have a
second, hidden cause (like the laptop-load timeouts) and its ladbel would lie.
"""

import time
from typing import Any

import httpx

# Prometheus receives a new value of each span metric only once every 60 seconds:
# the collector's span_metrics connector flushes every 60 s by default
# (Prometheus's scrape_internal in the demo is 60 s too, to match)
SAMPLE_INTERVAL_S = 60
# rate() needs at least 2 values inside its [window], or it returns no result at all.
# A [1m] window usually holds only 1 value (that is why our snapshots came back empty).
# [3m] = 3 sample intervals, so it always holds 2-3 values, even if a flush is late.
RATE_WINDOW = "3m"
# Errors per second for each service, averaged over the last RATE_WINDOW.
# The metric comes from the collector turning every span into a counter.
ERROR_RATE_QUERY = (
    "sum by (service_name) "
    '(rate(traces_span_metrics_calls_total{status_code="STATUS_CODE_ERROR"}[' + RATE_WINDOW + "]))"
)
# the load generator reports some errors even when nothing is injected (baseline was ~0.08/s),
# so it is background noise, not a sign of a fault.
IGNORED_SERVICES = frozenset({"load-generator"})
# Below this many errors/second a service counts as calm. A 50% payment fault gave
# ~0.1/s, so 0.02 is well under a real fault but above rounding noise.
CALM_THRESHOLD = 0.02


def parse_vector(response_json: dict[str, Any]) -> dict[str, float]:
    """Turn a Prometheus instant-query response into {service_name: value}."""
    results = response_json["data"]["result"]
    return {
        str(item["metric"].get("service_name", "")): float(item["value"][1]) for item in results
    }


def error_rates(prometheus_url: str) -> dict[str, float]:
    """Ask Prometheus for the current error rate of every service that has errors."""
    response = httpx.get(
        f"{prometheus_url}/api/v1/query", params={"query": ERROR_RATE_QUERY}, timeout=10
    )
    response.raise_for_status()
    return parse_vector(response.json())


def noisy_services(rates: dict[str, float]) -> dict[str, float]:
    """Services whose error rate is above the calm threshold (ignoring known noise)."""
    return {
        name: rate
        for name, rate in rates.items()
        if name not in IGNORED_SERVICES and rate > CALM_THRESHOLD
    }


def wait_until_calm(prometheus_url: str, timeout_s: float, poll_s: float = 30) -> bool:
    """
    Poll until no service is noisy. Returns False if still noisy after `timeout_s`
    Requires two calm readings in a row, so one lucky quiet moment isn't enough.
    """

    deadline = time.monotonic() + timeout_s
    calm_in_a_row = 0
    while time.monotonic() < deadline:
        noisy = noisy_services(error_rates(prometheus_url))
        calm_in_a_row = 0 if noisy else calm_in_a_row + 1
        if calm_in_a_row >= 2:
            return True
        if noisy:
            print(f"    not calm yet: {noisy}")
        time.sleep(poll_s)
    return False
