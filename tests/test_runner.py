"""Tests for rca_copilot.faults.runner, using a fake flag file and no real waiting."""

import json
from pathlib import Path

import pytest

from rca_copilot.config import get_settings
from rca_copilot.faults.flags import FLAG_FILE, current_variants, load_flags
from rca_copilot.faults.runner import FAULTS, IncidentLabel, run_fault

# Every flag in the catalog, all off, in the demo's file shape.
SAMPLE = {
    "flags": {
        spec.flag: {
            "defaultVariant": "off",
            "state": "ENABLED",
            "variants": {"off": False, spec.variant: True},
        }
        for spec in FAULTS.values()
    }
}


@pytest.fixture
def flag_file(tmp_path: Path) -> Path:
    """Write SAMPLE to a temporary file; pytest deletes tmp_path after each test."""
    path = tmp_path / "demo.flagd.json"
    path.write_text(json.dumps(SAMPLE))
    return path


def test_run_records_label_and_heals(flag_file: Path, tmp_path: Path) -> None:
    labels = tmp_path / "labels.jsonl"

    label = run_fault(FAULTS["cartFailure"], flag_file, labels, seconds=0)

    # The system is healthy again afterwards.
    assert set(current_variants(flag_file).values()) == {"off"}
    # The label on disk matches what was returned, and has the right answer.
    saved = IncidentLabel.model_validate_json(labels.read_text().splitlines()[0])
    assert saved == label
    assert (saved.incident_id, saved.root_cause_service) == ("syn-0001", "cart")
    assert saved.start <= saved.end


def test_ids_increase(flag_file: Path, tmp_path: Path) -> None:
    labels = tmp_path / "labels.jsonl"
    run_fault(FAULTS["adHighCpu"], flag_file, labels, seconds=0)

    second = run_fault(FAULTS["adFailure"], flag_file, labels, seconds=0)

    assert second.incident_id == "syn-0002"


def test_heals_even_when_interrupted(
    flag_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    labels = tmp_path / "labels.jsonl"

    # Pretend the user pressed Ctrl-C while the fault was active.
    def fake_sleep(_seconds: float) -> None:
        raise KeyboardInterrupt

    # Patch time.sleep only for this test; monkeypatch restores it afterwards.
    monkeypatch.setattr("time.sleep", fake_sleep)

    with pytest.raises(KeyboardInterrupt):
        run_fault(FAULTS["paymentFailure"], flag_file, labels, seconds=60)
    # The fault was switched off, and no label was written for the aborted run.
    assert set(current_variants(flag_file).values()) == {"off"}
    assert not labels.exists()


def test_catalog_matches_real_demo_flags() -> None:
    """Every fault in FAULTS must name a real flag and variant in the demo's flag file.

    Catches typos in the catalog. Skipped where the demo isn't cloned (e.g. in CI).
    """
    flag_file = get_settings().otel_demo_dir / FLAG_FILE
    if not flag_file.exists():
        pytest.skip(f"demo flag file not found at {flag_file}")
    real = load_flags(flag_file)["flags"]

    for spec in FAULTS.values():
        assert spec.flag in real, f"{spec.flag} is not a flag in the demo"
        assert spec.variant in real[spec.flag]["variants"], f"{spec.flag} has no {spec.variant}"
