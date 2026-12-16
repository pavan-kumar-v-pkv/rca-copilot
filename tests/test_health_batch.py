"""Tests for the calm check and the batch plan. No Prometheus or demo needed."""

from collections import Counter

from rca_copilot.faults.batch import plan_faults
from rca_copilot.faults.health import noisy_services, parse_vector
from rca_copilot.faults.runner import FAULTS

# The shape Prometheus returns for an instant query (trimmed to what we read).
PROM_RESPONSE = {
    "status": "success",
    "data": {
        "resultType": "vector",
        "result": [
            {"metric": {"service_name": "payment"}, "value": [1765820000.0, "0.1"]},
            {"metric": {"service_name": "load-generator"}, "value": [1765820000.0, "0.083"]},
        ],
    },
}


def test_parse_vector_reads_service_and_value() -> None:
    assert parse_vector(PROM_RESPONSE) == {"payment": 0.1, "load-generator": 0.083}


def test_load_generator_noise_is_ignored() -> None:
    # Your measured baseline: only load-generator had errors, so the system is calm.
    assert noisy_services({"load-generator": 0.083}) == {}


def test_real_fault_is_noisy() -> None:
    # Your measured fault window: payment at ~0.1 errors/second.
    assert noisy_services({"payment": 0.1, "load-generator": 0.167}) == {"payment": 0.1}


def test_plan_is_balanced_and_repeatable() -> None:
    plan = plan_faults(count=2 * len(FAULTS), seed=7)

    # Two full rounds: every fault exactly twice.
    assert set(Counter(spec.flag for spec in plan).values()) == {2}
    # Same seed, same order; that is what makes a dataset reproducible.
    assert plan == plan_faults(count=2 * len(FAULTS), seed=7)
