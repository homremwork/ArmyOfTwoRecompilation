"""Network-free protocol, error handling and package-switch tests."""
import json
from pathlib import Path
import random
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import credentials
from datagrams import Fragments, encode, MAX_PART, MAX_SIZE, valid
import manifest
from peer import compare, endpoint, trial_labels
from play import flags
from test_package_windows import WindowsTransfer  # also discovered by this CTest entry point


class Protocol(unittest.TestCase):
    def test_pinned_trial_handoff(self):
        data = dict(pair="same", profile="trace", run="try-02", level="mission_3")
        self.assertEqual(trial_labels(data, "same", "trace"), ("try-02", "mission_3"))
        for key, value in [("pair", "older"), ("profile", "play"), ("run", ""),
                           ("run", "a" * 65), ("level", "a\nb"), ("level", "../path"), ("level", 3)]:
            with self.assertRaises(ValueError):
                trial_labels(dict(data, **{key: value}), "same", "trace")

    def test_identity_and_agreement(self):
        host = dict(protocol=1, role="host", nonce="01"*16, xuid=21,
                    name="left", trial="run1", pair="same-revision", settings="play", math="same-bits")
        other = dict(host, role="partner", name="right", xuid=22, nonce="02"*16)
        self.assertEqual(compare(host, other), compare(other, host))
        self.assertNotEqual(compare(host, other), compare(host, dict(other, nonce="03"*16)))
        for key, value in [("protocol", 2), ("role", "host"), ("pair", "old"), ("settings", "trace"),
                           ("trial", "run2"), ("math", "other"), ("name", "Left"), ("xuid", 0), ("xuid", 21+(1<<31)),
                           ("nonce", "broken")]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(host, dict(other, **{key: value}))

    def test_address_rejections(self):
        for value in ["127.0.0.1", "::ffff:192.0.2.1", "::", "ff02::1", "fe80::a", "::1%1", "localhost"]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                endpoint(value)

    def test_pins(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "new"
            credentials.create(path)
            (path / "peer.pem").write_bytes((path / "self.pem").read_bytes())
            with self.assertRaises(ValueError):
                credentials.tls(path, 1)
            with self.assertRaises(FileExistsError):
                credentials.create(path)

    def test_size_order_and_loss(self):
        rng = random.Random(5630)
        for size in (1, 120, MAX_PART, MAX_PART+1, 1232, 2048, 4608, MAX_SIZE):
            data = rng.randbytes(size)
            parts = list(encode(2, 42, data))
            rng.shuffle(parts)
            rx = Fragments()
            for chunk in parts[:-1]:
                self.assertIsNone(rx.take(chunk, 0))
                self.assertIsNone(rx.take(chunk, 0))
            self.assertEqual(rx.take(parts[-1], 0), (2, data))
            if len(parts) > 1:
                for chunk in parts[:-1]:
                    self.assertIsNone(rx.take(chunk, 0))
                self.assertIsNone(rx.take(parts[-1], 1))  # expired
        for size in (0, MAX_SIZE+1):
            with self.assertRaises(ValueError):
                list(encode(2, 0, bytes(size)))

    def test_bounded_and_malformed(self):
        fragments = Fragments()
        for seq in range(500):
            chunk = next(encode(2, seq, bytes(MAX_SIZE)))
            fragments.take(chunk, 0)
        self.assertLessEqual(len(fragments.open), 32)
        for n in range(len(chunk)):
            self.assertIsNone(fragments.take(chunk[:n], 1))
        self.assertFalse(valid(0, b"AO2L" + bytes(60)))
        self.assertFalse(valid(3, bytes(4) + b"AO2L" + bytes(12)))
        self.assertFalse(valid(4, b"payload"))
        for raw in [b"2AOL\x01\x00" + bytes([kind]) + bytes(52) for kind in (1, 2, 3, 4)]:
            self.assertNotEqual(valid(0, raw), valid(1, raw))

    def test_package_switch_and_rollback(self):
        # Only arbitrary text files and a mocked verification outcome.
        # Nothing here pretends to be a game image or executable.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "a").mkdir()
            (root / "b").mkdir()
            (root / "notes").write_text("one")
            original = manifest.inventory(root)
            (root / "notes").write_text("two")
            self.assertNotEqual(original, manifest.inventory(root))
            with patch.object(manifest, "verify", return_value="verified"):
                for version in ("a", "b", "a"):
                    manifest.select(root, version)
                    self.assertEqual((root / "active.txt").read_text().strip(), version)
                with self.assertRaises(ValueError):
                    manifest.select(root, "../other")
            with self.assertRaises(FileNotFoundError):
                manifest.select(root, "b")
            self.assertEqual((root / "active.txt").read_text().strip(), "a")

    def test_cli_profiles(self):
        args = SimpleNamespace(role="partner", profile="trace", name="partner1", state=Path("."))
        trace = flags(args, Path("inputs"))
        self.assertIn("--ao2_coop_server=false", trace)
        self.assertIn("--ao2_coop_sync_trace=true", trace)
        self.assertIn("--net_loop6_bridge=true", trace)
        self.assertIn("--resolution=1280x720", trace)
        with patch.object(manifest, "HOST", "windows"):
            args.profile = "play"
            windows = flags(args, Path("inputs"))
            self.assertIn("--resolution=1280x720", windows)
            self.assertIn("--ao2_native_gpu=on", windows)
            self.assertNotIn("--graphics_backend=vulkan", windows)
        self.assertEqual(len(trace), len({v.split("=")[0] for v in trace}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
