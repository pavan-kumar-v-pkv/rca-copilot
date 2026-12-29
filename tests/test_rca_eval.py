"""Tests for converting RCAEval cases into the recorded format."""

from pathlib import Path

import pandas as pd

from rca_copilot.faults.runner import FaultType
from rca_copilot.ingest.rcaeval import CaseInfo, case_to_record, convert_cases, wide_to_long
from rca_copilot.ingest.record import Source, load_record
from rca_copilot.ingest.synthetic import COLUMNS

# A tiny wide table in RCAEval's shape: 2 seconds, 2 metric columns.
WIDE = pd.DataFrame(
    {
        "time": [1705353846, 1705353847],
        "checkoutservice_cpu": [19.0, 20.0],
        "frontend-external_latency-50": [120.0, 130.0],
    }
)


def make_info(case: str, fault: str = "cpu") -> CaseInfo:
    """One cases.parquet row, with times from the real re2ob_checkoutservice_cpu_1."""
    return CaseInfo(
        case=case,
        dataset="RE2-OB",
        system_name="Online Boutique",
        root_cause_service="checkoutservice",
        fault=fault,
        inject_time=1705354566,
        time_start=1705353846,
        time_end=1705355286,
    )


def test_wide_to_long_splits_service_and_metric_at_the_first_underscore() -> None:
    frame = wide_to_long(WIDE)

    assert list(frame.columns) == COLUMNS
    assert len(frame) == 4  # 2 seconds x 2 metric columns
    # set of (service, metric) pairs found in the table
    pairs = set(zip(frame["service"], frame["metric"], strict=True))
    assert pairs == {("checkoutservice", "cpu"), ("frontend-external", "latency-50")}
    assert frame["timestamp"].iloc[0] == pd.Timestamp(1705353846, unit="s", tz="UTC")


def test_case_to_record_maps_the_answer() -> None:
    record = case_to_record(make_info("re2ob_checkoutservice_mem_1", fault="mem"), "re2-ob-0004")

    assert record.source == Source.RCAEVAL
    assert record.system == "online-boutique"
    assert record.root_cause.fault_type == FaultType.MEMORY_LEAK
    assert record.root_cause.raw_fault == "mem"
    assert record.fault_end is None
    assert record.fault_start == pd.Timestamp(1705354566, unit="s", tz="UTC")


def test_ids_follow_index_order_even_if_only_some_cases_are_downloaded(tmp_path: Path) -> None:
    rcaeval_dir = tmp_path / "rcaeval"
    rcaeval_dir.mkdir()
    # An index with 2 cases; only the second one is "downloaded".
    names = ["re2ob_checkoutservice_cpu_1", "re2ob_checkoutservice_cpu_2"]
    index = pd.DataFrame([make_info(name).model_dump() for name in names])
    index.to_parquet(rcaeval_dir / "cases.parquet")
    (rcaeval_dir / names[1]).mkdir()
    WIDE.to_parquet(rcaeval_dir / names[1] / "metrics.parquet")

    recorded = tmp_path / "recorded"
    assert convert_cases(rcaeval_dir, recorded) == ["re2-ob-0002"]  # 2nd in the index
    assert load_record(recorded, "re2-ob-0002").note == "rcaeval case re2ob_checkoutservice_cpu_2"
    assert len(pd.read_parquet(recorded / "re2-ob-0002" / "metrics.parquet")) == 4
