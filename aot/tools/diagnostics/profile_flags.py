"""Emit one explicit argv entry per line for a controlled run."""
import argparse
from check import preset

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=["play", "trace"])
    mode = parser.parse_args().profile
    print("--ao2_profile=" + mode)
    for name, value in preset(mode).items():
        text = str(value).lower() if isinstance(value, bool) else str(value)
        print(f"--{name}={text}")
