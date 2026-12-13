"""
Turn the OTel Demo's built-in faults on and off by editing its flagd file.

The demo's flagd service reads `src/flagd/demo.flagd.json` (mounted into its container)
and reloads it when the file changes. Writing a new `defaultVariant`
for a flag therefore switched that fault on or off within a few seconds.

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

    # Validate both names first, so a type never leaves a half-changed file.
    if flag not in flags:
        raise FlagError(f"unknown flag {flag!r}; run the `list` command to see them")
    variants = flags[flag]["variants"]
    if variant not in variants:
        raise FlagError(f"{flag} has no variant {variant!r}; choose from {sorted(variants)}")

    previous = str(flags[flag]["defaultVariant"])
    flags[flag]["defaultVariant"] = variant
    save_flags(path, data)
    return previous


def reset_all(path: Path) -> list[str]:
    """
    Turn every flaf off and return the names if the flags that were on.
    """
    data = load_flags(path)
    changed = [name for name, flag in data["flags"].items() if flag["defaultVariant"] != OFF]

    for name in changed:
        data["flags"][name]["defaultVariant"] = OFF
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
