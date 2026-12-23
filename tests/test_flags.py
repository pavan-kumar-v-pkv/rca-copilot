"""
Tests for rca_copilot.faults.flags, run against a small copy of the flag file.
"""

import json
from pathlib import Path

import pytest

from rca_copilot.faults.flags import FlagError, current_variants, reset_all, set_flag

# A cut-down flag in the same shape as the demo's demo.flagd.json.
SAMPLE = {
    "$schema": "https://flagd.dev/schema/v0/flags.json",
    "flags": {
        "adHighCpu": {
            "defaultVariant": "off",
            "description": "Triggers high cpu load in the ad service",
            "state": "ENABLED",
            "variants": {"off": False, "on": True},
        },
        "cartFailure": {
            "defaultVariant": "off",
            "description": "Fail cart service n% of the time",
            "state": "ENABLED",
            "variants": {"10%": 0.1, "50%": 0.5, "off": 0},
        },
        "productCatalogFailure": {
            "defaultVariant": "off",
            "description": "Fail product catalog service on a specific product",
            "state": "ENABLED",
            "targeting": {"if": [{"==": [{"var": "product_id"}, "OLJCESPC7Z"]}, "off", "off"]},
            "variants": {"off": False, "on": True},
        },
    },
}


@pytest.fixture
def flag_file(tmp_path: Path) -> Path:
    """
    Write SAMPLE to a temporary file; pytest deletes tmp_dath after each test.
    """
    path = tmp_path / "demo.flagd.json"
    path.write_text(json.dumps(SAMPLE, indent=2, sort_keys=True) + "\n")
    return path


def test_set_flag_changes_only_that_file(flag_file: Path) -> None:
    previous = set_flag(flag_file, "cartFailure", "50%")

    assert previous == "off"
    assert current_variants(flag_file) == {
        "adHighCpu": "off",
        "cartFailure": "50%",
        "productCatalogFailure": "off",
    }


def test_set_flag_keeps_other_fiels(flag_file: Path) -> None:
    set_flag(flag_file, "adHighCpu", "on")
    flag = json.loads(flag_file.read_text())["flags"]["adHighCpu"]

    # Only defaultVariant may change; flagd needs the rest exactly as it was.
    assert flag["variants"] == {"off": False, "on": True}
    assert flag["state"] == "ENABLED"


@pytest.mark.parametrize(("flag", "variant"), [("noSuchFlag", "on"), ("cartFailure", "99%")])
def test_bad_names_raise_and_leave_file_untouched(flag_file: Path, flag: str, variant: str) -> None:
    before = flag_file.read_text()

    with pytest.raises(FlagError):
        set_flag(flag_file, flag, variant)

    assert flag_file.read_text() == before


def test_reset_all_turns_everything_off(flag_file: Path) -> None:
    set_flag(flag_file, "adHighCpu", "on")
    set_flag(flag_file, "cartFailure", "10%")

    assert reset_all(flag_file) == ["adHighCpu", "cartFailure"]
    assert set(current_variants(flag_file).values()) == {"off"}
    # A second reset has nothing to do.
    assert reset_all(flag_file) == []


def test_flag_with_targeting_rule_turns_on_and_off(flag_file: Path) -> None:
    """flagd obeys the targeting rule over defaultVariant, so set_flag must change the rule.

    The rule's shape is {"if": [condition, then_variant, else_variant]}.
    """
    set_flag(flag_file, "productCatalogFailure", "on")
    rule = json.loads(flag_file.read_text())["flags"]["productCatalogFailure"]["targeting"]["if"]
    assert rule[1:] == ["on", "off"]  # the one product fails; every other product works

    assert reset_all(flag_file) == ["productCatalogFailure"]
    rule = json.loads(flag_file.read_text())["flags"]["productCatalogFailure"]["targeting"]["if"]
    assert rule[1:] == ["off", "off"]  # back to exactly how the demo ships it
