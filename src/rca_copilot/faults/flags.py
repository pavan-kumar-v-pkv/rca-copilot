"""
Turn the OTel Demo's built-in faults on and off by editing its flagd file.

The demo's flagd service reads `src/flagd/demo.flagd.json` (mounted into its container)
and reloads it when the file changes. Writing a new `defaultVariant`
(and, for flags with a targeting rule, the rule's variant) therefore switches that
fault on or off within a few seconds.

Command line:
    uv run python -m rca_copilot.faults.flags list
    uv run python -m rca_copilot.faults.flags set cartFailure 50%
    uv run python -m rca_copliot.faults.flags reset
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from rca_copilot.config import get_settings

# Location of the flag file inside the demo repo.
FLAG_FILE = Path("src/flagd/demo.flagd.json")
# Every demo flag has an "off" variant; selecting it disables that fault.
OFF = "off"


class FlagError(ValueError):
    """An unknown flag or variant. Raised before anything is written."""


def load_flags(path: Path) -> dict[str, Any]:
    """
    Read the whole flagd config. We keep every field and only change defaultVariant.
    """
    data: dict[str, Any] = json.loads(path.read_text())
    return data


def save_flags(path: Path, data: dict[str, Any]) -> None:
    """
    Write the config back in the demo's own layout (2-space ident sorted keys).

    Matching the layout keeps `git diff` in the demo repo down to the one line we changed.
    The file is rewritten in place rather than replaced via a temp file and rename:
    flagd watches this exact file, and swapping in a new file can break that watch.
    """
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def targeting_rule(flag: dict[str, Any]) -> list[Any] | None:
    """
    The flag's targeting rule as [condition, then_variant, else_variant], or None.

    Some demo flags only fire for certain requests.
    productCatalogFailure, for example:
        "targeting": {"if": [{"var": "product_id"}, "OLJCESPC7Z"]}, "off", "off"]}
    reads "if product_id is OLJCESPC7Z, serve `then` ("off"), else serve `else` ("off")".
    When a rule answers, flagd ignores defaultVariant, so setting defaultVariant alone
    never turns such a fault on.
    """

    rule = flag.get("targeting", {}).get("if")
    return rule if isinstance(rule, list) and len(rule) == 3 else None


def apply_variant(flag: dict[str, Any], variant: str) -> None:
    """
    Make flagd serve `variant` for this flag (one flag's dict, changed in place).
    """
    flag["defaultVariant"] = variant
    rule = targeting_rule(flag)
    if rule is not None:
        rule[1] = variant  # the 'then' slot: the matching requests (e.g. one product) fail


def is_on(flag: dict[str, Any]) -> bool:
    """
    True if this flag serves anything but "off", be default or through its rule.
    """
    rule = targeting_rule(flag)
    return flag["defaultVariant"] != OFF or (rule is not None and rule[1] != OFF)


def current_variants(path: Path) -> dict[str, str]:
    """
    Map each flag name to its active variant, e.g. {"cartFailure: "off"}.
    """
    flags = load_flags(path)["flags"]
    return {name: str(flag["defaultVariant"]) for name, flag in flags.items()}


def set_flag(path: Path, flag: str, variant: str) -> str:
    """
    Switch one flag to `variant` and return the variant it had before.
    """
    data = load_flags(path)
    flags = data["flags"]

    # Validate both names first, so a typo never leaves a half-changed file.
    if flag not in flags:
        raise FlagError(f"unknown flag {flag!r}; run the `list` command to see them")
    variants = flags[flag]["variants"]
    if variant not in variants:
        raise FlagError(f"{flag} has no variant {variant!r}; choose from {sorted(variants)}")

    previous = str(flags[flag]["defaultVariant"])
    apply_variant(flags[flag], variant)
    save_flags(path, data)
    return previous


def reset_all(path: Path) -> list[str]:
    """
    Turn every flaf off and return the names if the flags that were on.
    """
    data = load_flags(path)
    changed = [name for name, flag in data["flags"].items() if is_on(flag)]
    for name in changed:
        apply_variant(data["flags"][name], OFF)
    if changed:  # skip the write when nothing changed, so flagd doesn't reload for nothing
        save_flags(path, data)
    return changed


def main() -> None:
    """
    Small CLI: list flags, set one flag, or reset all flags to off.
    """
    parser = argparse.ArgumentParser(description="Toggle OTel Demo fault flags")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show every flag, its active variant and its options")
    set_cmd = commands.add_parser("set", help="set one flag to a variant")
    set_cmd.add_argument("flag", help="flag name, e.g. cartFailure")
    set_cmd.add_argument("variant", help="variant name, e.g. 50% or on")
    commands.add_parser("reset", help="turn every flag off")
    args = parser.parse_args()

    path = get_settings().otel_demo_dir / FLAG_FILE
    if not path.exists():
        sys.exit(f"flag file not found: {path} (check OTEL_DEMO_DIR in .env)")

    if args.command == "list":
        options = {name: sorted(f["variants"]) for name, f in load_flags(path)["flags"].items()}
        for name, active in current_variants(path).items():
            print(f"{name:32} {active:8} options: {', '.join(options[name])}")
    elif args.command == "set":
        try:
            previous = set_flag(path, args.flag, args.variant)
        except FlagError as err:
            sys.exit(str(err))
        print(f"{args.flag}: {previous} -> {args.variant}")
    else:
        # reset
        changed = reset_all(path)
        print(f"turned off: {', '.join(changed)}" if changed else "all flags were already off")


if __name__ == "__main__":
    main()
