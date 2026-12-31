"""Compare two flat, typed effective-settings exports against a research preset."""
import argparse
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(path):
    with path.open("rb") as stream:
        return tomllib.load(stream)


def preset(mode):
    base = load(HERE / "shared.toml")
    diagnostic = load(HERE / (mode + ".toml"))
    if base.keys() & diagnostic.keys():
        raise ValueError("simulation and diagnostic keys must be disjoint")
    return base | diagnostic


def problems(values, expected):
    for name, value in expected.items():
        if name not in values:
            yield f"{name} missing"
        elif type(values[name]) is not type(value) or values[name] != value:
            yield f"{name} differs"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["play", "trace"])
    parser.add_argument("arch", type=Path)
    parser.add_argument("windows", type=Path)
    args = parser.parse_args()
    expected = preset(args.mode)
    failed = False
    for side in ("arch", "windows"):
        for problem in problems(load(getattr(args, side)), expected):
            print(side, problem)
            failed = True
    if not failed:
        print(f"Matched {len(expected)} requested settings per peer. Build and live state unchecked.")
    return int(failed)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        print(type(error).__name__, "could not read flat TOML profiles", file=sys.stderr)
        sys.exit(2)
