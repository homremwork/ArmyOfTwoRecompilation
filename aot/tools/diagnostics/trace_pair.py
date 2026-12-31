"""Compare one archived B lockstep session per file, including the last complete frame.

Assign the run ID when collecting the two files. No session identifier exists
in the trace itself. Exit 0 for equal inspected fields, 1 for differences,
2 for unusable or unequal coverage. Trace equality cannot certify gameplay.
"""
import argparse
import os
import re
import sys

# B/aot/src/coop_sync_trace.cpp, record builder. As in B/tools/sync_diff.py
# the first checksum word is +44, the second is +46. Keep both separate.
HEADER = re.compile(
    rb"F (\d{1,10}) cs ([0-9A-F]{4}) ([0-9A-F]{4}) rand "
    rb"([0-9A-F]{8}/[0-9A-F]{8}) calls (\d+) draw (\d+) \|(.*)"
)
FIELDS = ("+44", "+46", "rand", "calls", "draw", "players")
REQUIRED = ("R", "I", "S", "P", "V")
LINE_LIMIT = 1024 * 1024


def frames(stream, limit):
    frame = None
    seen = []
    total = 0
    for lineno, raw in enumerate(iter(lambda: stream.readline(LINE_LIMIT + 1), b""), 1):
        where = f"{stream.name} line {lineno}"
        total += len(raw)
        if total > limit or len(raw) > LINE_LIMIT:
            raise ValueError(f"{where} exceeds byte limit")
        if not raw.endswith(b"\n"):
            raise ValueError(f"{where} incomplete line")
        line = raw.rstrip(b"\r\n")
        if line.startswith(b"# DROPPED"):
            raise ValueError(f"{where} dropped records")
        if line.startswith((b"# ", b"D ")):  # metadata and asynchronous destruction events
            continue
        if line.startswith(b"F "):
            header = HEADER.fullmatch(line)
            if not header:
                raise ValueError(f"{where} malformed F")
            number = int(header[1])
            if frame is not None:
                if len(seen) < len(REQUIRED):
                    raise ValueError(f"{where} incomplete frame {frame}")
                if number <= frame:
                    raise ValueError(f"{where} reset or duplicate, isolate one session")
                if number != frame + 1:
                    raise ValueError(f"{where} gap from {frame} to {number}")
                yield frame, data
            frame, seen = number, []
            data = dict(zip(FIELDS, header.groups()[1:]))
            continue
        row = re.fullmatch(rb"([RISPVKL]) (\d{1,10})(?: (.*))?", line)
        if not row or int(row[2]) != frame:
            raise ValueError(f"{where} malformed or orphan record")
        key = row[1].decode("ascii")
        if len(seen) < len(REQUIRED):
            if key != REQUIRED[len(seen)]:
                raise ValueError(f"{where} incomplete or misordered frame {frame}")
        elif key not in ("K", "L") or key in seen or "L" in seen:
            raise ValueError(f"{where} repeated or misordered {key}")
        value = row[3] or b""
        if key == "S" and not re.fullmatch(rb"seed [0-9A-F]{8}(?: .*)?", value):
            raise ValueError(f"{where} malformed S")
        data[key] = value
        seen.append(key)
    if frame is None:
        raise ValueError(f"{stream.name} no frames")
    if len(seen) < len(REQUIRED):
        raise ValueError(f"{stream.name} incomplete final frame {frame}")
    yield frame, data


def snippet(a, b):
    # Display a short escaped excerpt around the first byte difference.
    offset = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    span = slice(max(0, offset - 24), offset + 40)
    return f"byte {offset}  A {a[span]!r}  B {b[span]!r}"


def compare(left, right, limit):
    a, b = frames(left, limit), frames(right, limit)
    x, y = next(a), next(b)
    starts = x[0], y[0]
    first = {}
    count = 0
    while x and y:
        if x[0] < y[0]:
            x = next(a, None)
        elif y[0] < x[0]:
            y = next(b, None)
        else:
            count += 1
            last = x[0]
            for key in FIELDS + REQUIRED + ("K", "L"):
                u, v = x[1].get(key), y[1].get(key)
                if key not in first and u != v:
                    first[key] = last, snippet(u or b"", v or b"")
            x, y = next(a, None), next(b, None)
    for remaining in (a, b):  # also validate any unmatched tail
        for _ in remaining:
            pass
    if not count:
        raise ValueError("no overlapping frames")
    print(f"Compared {count} complete common frames {max(starts)}..{last} inclusive")
    if first:
        print("Earliest differing record at frame", min(n for n, _ in first.values()))
        for key, (n, excerpt) in first.items():
            print(f"First {key} difference at frame {n}  {excerpt}")
    else:
        print("No differences in inspected common records")
    if x or y or starts[0] != starts[1]:
        raise ValueError("unequal coverage, observations apply only to the common interval")
    return int(bool(first))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--run", required=True, help="operator-confirmed shared capture label")
    parser.add_argument("--max-mib", type=int, default=256, help="per file, default 256 MiB, 1 MiB per line")
    args = parser.parse_args()
    if args.max_mib <= 0 or not args.run.strip():
        parser.error("use a positive limit and a non-empty run label")
    try:
        if os.path.samefile(args.a, args.b):
            raise ValueError("same file supplied twice")
        print(f"Operator-paired run {ascii(args.run)}. Differences can be local or cosmetic.")
        with open(args.a, "rb") as a, open(args.b, "rb") as b:
            return compare(a, b, args.max_mib * 1024 * 1024)
    except (OSError, ValueError) as error:
        print(f"Inconclusive: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
