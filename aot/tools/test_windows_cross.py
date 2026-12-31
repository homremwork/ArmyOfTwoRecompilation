"""Regression tests for the one-host controller, using ordinary text inputs."""
import contextlib
import io
import json
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch

import build_pair
from direct6 import manifest
import windows_cross


class BuildPair(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.args = ["build_pair.py", "game", "--out", str(self.root), "--version", "r02",
                     "--toolchain", str(self.root / "compiler"),
                     "--linux-sdk", str(self.root / "sdk1"), "--windows-sdk", str(self.root / "sdk2")]
        self.linux, self.windows, self.transfer = build_pair.layout(self.root, "r02", [])
        self.commands = []

    def drive(self, pairs):
        def fake_build(argv, **kwargs):
            self.commands.append(argv)
            out = argv[argv.index("--out") + 1]
            out.mkdir(parents=True)
            (out / "build-clang.txt").write_text("23.1.8")

        with (patch.object(sys, "argv", self.args),
              patch.object(sp, "check_output", side_effect=["x86_64-unknown-linux-gnu", "23.1.8", "23.1.8"]),
              patch.object(sp, "run", side_effect=fake_build),
              patch.object(build_pair, "pair_id", side_effect=pairs),
              patch.object(build_pair, "check_cache"),
              patch.object(build_pair, "pack_player") as player,
              patch.object(build_pair.package_windows, "export", return_value=("receipt", "installer")) as export,
              contextlib.redirect_stdout(io.StringIO())):
            self.export = export
            self.player = player
            build_pair.main()

    def test_build_order(self):
        self.drive(["same", "same"])
        a, b = self.commands
        self.assertNotIn("--llvm-mingw", a)
        self.assertEqual(a[a.index("--out") + 1], self.linux)
        self.assertEqual(b[b.index("--linux-build") + 1], self.linux)
        self.assertEqual(b[b.index("--llvm-mingw") + 1], self.root / "compiler")
        self.export.assert_called_once_with(self.windows, self.transfer, build_pair.REPO, "same")
        self.assertEqual(self.player.call_args.args[:3], (self.transfer, "same", "receipt"))
        self.assertFalse((self.linux.parent / "active.txt").exists())

    def test_differing_pair_blocks_export(self):
        with self.assertRaisesRegex(ValueError, "pair mismatch"):
            self.drive(["one", "two"])
        self.export.assert_not_called()
        self.player.assert_not_called()

    def test_debug_host_policy_on_both_targets(self):
        self.args.append("--debug-host")
        self.drive(["debug", "debug"])
        self.assertEqual(len(self.commands), 2)
        for cmd in self.commands:
            self.assertIn("--debug-host", cmd)

    def test_refuse_shared_sdk(self):
        self.args[-1] = self.args[-3]
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.drive([])
        self.assertEqual(self.commands, [])

    def test_isolation(self):
        for version in ("../abc", ".", "/private", "r02.", ""):
            with self.assertRaises(ValueError):
                build_pair.layout(self.root, version, [])
        with self.assertRaises(ValueError):
            build_pair.layout(self.root, "r02", [self.windows])
        self.windows.parent.symlink_to(self.linux.parent)
        with self.assertRaises(ValueError):
            build_pair.layout(self.root, "r02", [])

    def test_exact_patch(self):
        name = "include/rex/chrono/chrono.h"
        old, new = windows_cross.EDITS[name][0]
        src = self.root / "fixture"
        with patch.object(windows_cross, "EDITS", {name: [(old, new)]}):
            src.write_text(old)
            self.assertEqual(windows_cross.patched_files(self.root, {name: src}), {name: new.encode()})
            for text in (old * 2, new, "different"):
                src.write_text(text)
                with self.assertRaises(ValueError):
                    windows_cross.patched_files(self.root, {name: src})


class Snapshot(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.linux = self.root / "elf"
        self.windows = self.root / "pe"
        self.source = self.linux / "generated/default"
        self.target = self.windows / "generated/default"
        self.source.mkdir(parents=True)
        self.windows.mkdir()
        (self.windows / "build-clang.txt").write_text("23.1.8")
        (self.source / "sources.cmake").write_text("# ordinary test comment\n")
        (self.source / "note.cpp").write_text("// SEH_TRY selection test only\n")
        (self.source / "ignore.txt").write_text("excluded")
        (self.linux / "codegen.log").write_text("ordinary text")
        self.expected = dict(cpu="x86-64-v3", emitted=manifest.inventory(self.source, True))
        (self.linux / manifest.NAME).write_text(json.dumps({
            "contract": self.expected, "assets": str(self.root / "aot/assets")}))
        for name, options in (("contract", dict(return_value=self.expected)),
                              ("verify", dict(return_value="local-pair")),
                              ("generated_hash", dict(side_effect=lambda path: manifest.inventory(path, True)))):
            mock = patch.object(manifest, name, **options)
            mock.start()
            self.addCleanup(mock.stop)

    def copy(self, arch="x86-64-v3"):
        return windows_cross.snapshot(self.linux, self.windows, self.root, arch)

    def test_copy_and_no_reuse(self):
        self.assertEqual(self.copy(), self.expected["emitted"])
        self.assertEqual(sorted(f.name for f in self.target.iterdir()), ["note.cpp", "sources.cmake"])
        self.assertEqual((self.windows / "async-seh.txt").read_text(), "note.cpp\n")
        self.assertEqual((self.windows / "native-pair-id.txt").read_text(), "local-pair\n")
        with self.assertRaisesRegex(ValueError, "previous generated"):
            self.copy()

    def test_reject_modified_cmake(self):
        (self.source / "sources.cmake").write_text("# changed")
        with self.assertRaisesRegex(ValueError, "inventory differs"):
            self.copy()

    def test_reject_changed_cpu(self):
        with self.assertRaisesRegex(ValueError, "baseline changed"):
            self.copy("x86-64-v2")
        self.assertFalse(self.target.exists())

    def test_refuse_link(self):
        (self.source / "link").symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, "linked generated"):
            self.copy()


if __name__ == "__main__":
    unittest.main(verbosity=2)
