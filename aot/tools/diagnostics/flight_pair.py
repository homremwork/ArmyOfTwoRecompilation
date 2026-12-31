"""Compare two complete, labeled managed captures on common lockstep frames."""
import argparse
import csv
import math
import sys
from pathlib import Path
import check


def load(path):
    meta = check.load(path / "capture-v1.toml")
    status = check.load(path / "status.toml")
    if meta["mode"] not in ("play", "trace") or not meta["run"] or not meta["level"]:
        raise ValueError("specify matching AO2_RUN_ID and AO2_LEVEL when capturing")
    if list(check.problems(check.load(path / "effective.toml"), check.preset(meta["mode"]))):
        raise ValueError("unexpected settings")
    source = path / "flight.csv"
    if source.stat().st_size >= 2 * 1024 * 1024:
        raise ValueError("oversized CSV")
    samples = {}
    previous = None
    with source.open(newline="", encoding="ascii") as stream:
        for record in csv.DictReader(stream, strict=True):
            row = {key: int(value) for key, value in record.items()}
            n = row["frame"]
            if row["discontinuity"] or (previous is not None and n != previous + 1):
                raise ValueError("gap, duplicate or level reset")
            samples[n] = row
            previous = n
            if len(samples) > 4096:
                raise ValueError("too many samples")
    if not samples or len(samples) != status["samples"]:
        raise ValueError("missing or incomplete samples")
    ticks = sorted(s["sim_us"] for s in samples.values() if s["sim_us"] != 0xffffffff)
    p95 = ticks[math.ceil(0.95 * len(ticks)) - 1] if ticks else "unknown"
    print(f'{path}  end={status["end"]}  flags={status["first_flags"]}  '
          f'engine p95 us={p95}  frames={min(samples)}..{max(samples)}')
    return meta, samples


def compare(left, right):
    if left.samefile(right):
        raise ValueError("same capture")
    a, x = load(left)
    b, y = load(right)
    if a != b:
        raise ValueError("capture labels or modes differ")
    common = sorted(x.keys() & y.keys())
    if not common:
        raise ValueError("no overlapping frames")
    print(f"Compared {len(common)} common frames {common[0]}..{common[-1]}")
    first = {}
    for frame in common:
        for key in ("plus44", "plus46", "shared_rng", "input_count"):
            if key not in first and x[frame][key] != y[frame][key]:
                first[key] = frame
    for key, n in first.items():
        print(f"First observed {key} difference at frame {n}")
    if not first:
        print("No differences in the four inspected fields on common frames")
    if x.keys() != y.keys():
        raise ValueError("partial overlap only")
    return int(bool(first))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("left", type=Path)
    parser.add_argument("right", type=Path)
    args = parser.parse_args()
    try:
        sys.exit(compare(args.left, args.right))
    except (OSError, ValueError, TypeError, KeyError, csv.Error) as error:
        print(f"Inconclusive: {error}", file=sys.stderr)
        sys.exit(2)
