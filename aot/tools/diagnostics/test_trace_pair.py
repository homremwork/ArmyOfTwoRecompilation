"""Only synthetic trace text, with no guest or game data."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


def sample(n, rng="0000", physics="0000", key=0):
    return (f"# synthetic record {n}\n"
            f"F {n} cs {rng} {physics} rand 00000000/00000000 calls 0 draw 0 |\n"
            f"R {n}\nI {n} 0:1={key},\nS {n} seed 00000000\nP {n}\n"
            f"# offsets: synthetic example\nV {n}\n").encode()


class SyntheticPair(unittest.TestCase):
    def check(self, a, b, status, *messages, args=()):
        with tempfile.TemporaryDirectory() as folder:
            left, right = Path(folder, "a.log"), Path(folder, "b.log")
            left.write_bytes(a)
            right.write_bytes(b)
            result = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("trace_pair.py")),
                 "--run", "synthetic", str(left), str(right), *args],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.assertEqual(result.returncode, status, result.stdout)
        for text in messages:
            self.assertIn(text, result.stdout)

    def test_equal_windows_linux_line_endings(self):
        pair = sample(10) + b"D 11 synthetic\n" + sample(11)
        self.check(pair, pair.replace(b"\n", b"\r\n"), 0, "10..11 inclusive")

    def test_input_and_independent_checksum_words_through_last_frame(self):
        self.check(sample(0) + sample(1) + sample(2),
                   sample(0, key=-1) + sample(1, rng="0001") + sample(2, physics="AAAA"),
                   1, "Earliest differing record at frame 0", "First I difference at frame 0",
                   "First +44 difference at frame 1", "First +46 difference at frame 2")

    def test_initial_checksum_does_not_select_another_pair(self):
        self.check(sample(5), sample(5, rng="AAAA"), 1, "First +44 difference at frame 5")

    def test_optional_visibility_and_streaming(self):
        self.check(sample(0), sample(0) + b"K 0 synthetic\nL 0 synthetic\n",
                   1, "First K difference", "First L difference")

    def test_no_overlap_empty_shifted_or_short(self):
        self.check(sample(0), sample(5), 2, "no overlapping")
        self.check(b"", sample(0), 2, "no frames")
        self.check(sample(1), sample(0) + sample(1), 2, "unequal coverage", "1..1 inclusive")
        self.check(sample(0) + sample(1), sample(0), 2, "unequal coverage")

    def test_gap_repeat_and_session_reset_even_after_overlap(self):
        self.check(sample(0) + sample(2), sample(0), 2, "gap")
        self.check(sample(0) + sample(0), sample(0), 2, "duplicate")
        self.check(sample(0), sample(0) + sample(1) + sample(2) + sample(0), 2, "reset")

    def test_incomplete_or_corrupt(self):
        self.check(sample(0), sample(0)[:-1], 2, "incomplete line")
        self.check(sample(0), sample(0)[:-4], 2, "incomplete final frame")
        self.check(sample(0), sample(0).replace(b"I 0", b"I 1"), 2, "orphan")
        self.check(sample(0), sample(0).replace(b"F 0", b"F z"), 2, "malformed F")

    def test_dropped_marker(self):
        self.check(sample(0) + b"# DROPPED synthetic records\n", sample(0), 2, "dropped records")

    def test_byte_limits(self):
        self.check(b"# " + b"a" * 1048576, sample(0), 2, "byte limit")
        self.check(b"# synthetic\n" * 90000, sample(0), 2, "byte limit", args=("--max-mib", "1"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
