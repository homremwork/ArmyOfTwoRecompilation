"""Private packaging tests. Only generic PE probes and labeled text fixtures.

The tests substitute the three unavailable input types at the manifest reader
boundary. They never create a guest image, patch or generated game code.
"""
import json
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import unittest
from unittest.mock import patch

import manifest
import package_windows as pack


def binary(name):
    for suffix in ("", "-19", "-22", "-21", "-20", "-18"):
        found = shutil.which(name + suffix)
        if found:
            return found


def text(file, value="synthetic text only"):
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(value, encoding="utf-8")


def content(folder):
    return dict(image=manifest.digest(folder / "first.txt"), patch=manifest.digest(folder / "second.txt"),
                assets=manifest.inventory(folder))


def emitted(folder):
    return manifest.digest(folder / "generic-inventory.txt")


class WindowsTransfer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc, ld = binary("clang"), binary("lld-link")
        if not (cc and ld):
            raise unittest.SkipTest("optional generic PE fixtures require clang and lld-link")
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        text(cls.root / "probe.c", "__declspec(dllexport) int fixture(void) { return 7; }\n"
                                  "int entry(void) { return fixture(); }\n")
        sp.run([cc, "--target=x86_64-pc-windows-msvc", "-c", "probe.c", "-o", "probe.obj"],
               cwd=cls.root, check=True)
        for args in (["/entry:entry", "/subsystem:console", "/out:probe.exe"],
                     ["/dll", "/noentry", "/out:probe.dll"]):
            sp.run([ld, "/machine:x64", "/nodefaultlib", "probe.obj", *args], cwd=cls.root, check=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.repo = self.work / "source"
        self.build = self.work / "windows"
        self.transfer = self.work / "portable"
        self.destination = self.work / "versions" / "r01"
        self.assets = self.work / "recipient content"
        aot = self.repo / "aot"
        original = Path(__file__).resolve().parents[2]
        for name in pack.HELPERS:
            (aot / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original / name, aot / name)
        text(self.repo / "LICENSE")
        text(self.repo / "sdk_changes/files/sample.txt")
        text(aot / "settings/hardware.toml", "# synthetic defaults")
        text(aot / "localization/fonts/OFL-Tektur.txt")
        for file in ("first.txt", "second.txt", "level/note.txt"):
            text(aot / "assets" / file, "synthetic input " + file)
        shutil.copytree(aot / "assets", self.assets)
        for args in (["init", "-q"], ["add", "."],
                     ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                      "commit", "-qm", "Synthetic packaging inputs"]):
            sp.run(["git", "-C", self.repo, *args], check=True)

        # The real SDK flags, Git tree checks, inventories, transfer hashes and
        # installer are exercised. Only the absent title input readers differ.
        original_loader = pack.load_manifest

        def load(path):
            module = original_loader(path)
            module.asset_hashes = content
            module.generated_hash = emitted
            return module

        for obj, attr, fn in ((manifest, "asset_hashes", content), (manifest, "generated_hash", emitted),
                              (pack, "load_manifest", load)):
            stub = patch.object(obj, attr, fn)
            stub.start()
            self.addCleanup(stub.stop)
        self.pair = self.build_for("windows", self.build)

    def build_for(self, platform, folder):
        enabled = "ON" if platform == "linux" else "OFF"
        flags = {"AO2_CPU_ARCH": "x86-64-v3", "AO2_HEADLESS": "OFF", "AO2_USA": "OFF",
                 "AO2_PGO_PROFILE:FILEPATH": "", "REXGLUE_LTO": "OFF", "AO2_LEGACY_LOG2F": enabled,
                 "AO2_LINUX_VULKAN": enabled}
        overlay = {"sample.txt": manifest.digest(self.repo / "sdk_changes/files/sample.txt")}
        text(folder / "research-build.json", json.dumps(dict(sdk=manifest.SDK, overlay=overlay, flags=flags)))
        text(folder / "build-clang.txt", "19.1.7")
        text(folder / "game-source-tree.txt", manifest.source_tree(self.repo))
        text(folder / "generated/default/generic-inventory.txt")
        for area in ("settings", "localization"):
            shutil.copytree(self.repo / "aot" / area, folder / area)
        if platform == "windows":
            for name in (*manifest.NAMES[platform], "extra-runtime.dll"):
                shutil.copyfile(self.root / ("probe" + Path(name).suffix), folder / name)
        else:
            for name in manifest.NAMES[platform]:
                text(folder / name, "synthetic platform-specific bytes")
        return manifest.seal(self.repo, folder, 19, platform)

    def export(self):
        return pack.export(self.build, self.transfer, self.repo, self.pair)

    def install(self, fingerprint):
        pack.install(self.transfer, self.destination, self.assets, self.pair, fingerprint)

    def test_platform_checks_and_cross_pair(self):
        linux = self.work / "linux"
        self.assertEqual(self.pair, self.build_for("linux", linux))
        self.assertEqual(self.pair, manifest.verify(self.build / manifest.NAME, "windows"))
        with self.assertRaises(ValueError):
            manifest.verify(self.build / manifest.NAME, "linux")
        with self.assertRaises(ValueError):
            manifest.contract(self.repo, self.build, 19, "linux")
        with self.assertRaises(ValueError):
            manifest.contract(self.repo, self.build, 20, "windows")
        with self.assertRaises(FileExistsError):
            manifest.seal(self.repo, self.build, 19, "windows")

    def test_private_transfer_and_rebind(self):
        for name in ("identity.key", "state/save", "keys/key.pem", "debug.log", "assets/note.txt", "game.pdb"):
            text(self.build / name, "private fixture")
        receipt, installer = self.export()
        self.assertEqual(pack.sha(self.transfer / pack.INSTALLER), installer)
        self.assertNotIn(str(self.work), (self.transfer / pack.RECEIPT).read_text())
        self.assertFalse((self.transfer / manifest.NAME).exists())
        self.assertTrue((self.transfer / "extra-runtime.dll").is_file())
        for file in self.transfer.rglob("*"):
            if file.is_file():
                self.assertNotIn(b"private fixture", file.read_bytes())
        self.assertFalse((self.transfer / "generated").exists())
        self.install(receipt)
        record = self.destination / manifest.NAME
        self.assertEqual(Path(json.loads(record.read_text())["assets"]), self.assets)
        self.assertEqual(manifest.verify(record, "windows"), self.pair)
        self.assertFalse((self.destination.parent / "active.txt").exists())
        with self.assertRaises(ValueError):
            self.install(receipt)
        text(self.destination / "tools/direct6/peer.py", "changed helper")
        with self.assertRaisesRegex(ValueError, "helpers changed"):
            manifest.verify(record, "windows")

    def test_reject_before_loading_helpers(self):
        receipt, _ = self.export()
        with patch.object(pack, "load_manifest", side_effect=AssertionError("premature helper load")):
            with self.assertRaises(ValueError):
                self.install("0" * 64)
            with self.assertRaises(ValueError):
                pack.install(self.transfer, self.destination, self.assets, "0" * 64, receipt)
            text(self.transfer / "tools/direct6/manifest.py", "tampered")
            with self.assertRaises(ValueError):
                self.install(receipt)
        self.assertFalse(self.destination.exists())

    def test_isolated_bootstrap_rejects_missing_title(self):
        # Exercise the actual isolated installer with no substituted readers.
        # The temporary recipient has text notes only, so it must refuse.
        receipt, _ = self.export()
        args = [sys.executable, "-I", "-B", self.transfer / pack.INSTALLER, "install",
                self.transfer, self.destination, "--assets", self.assets, "--pair-id", self.pair,
                "--receipt-sha256", receipt]
        result = sp.run(args, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("default.xex", result.stderr)
        self.assertFalse(self.destination.exists())

    def test_wrong_local_content_and_tamper(self):
        receipt, _ = self.export()
        for file in ("first.txt", "second.txt", "level/note.txt"):
            target = self.assets / file
            before = target.read_bytes()
            text(target, "different")
            with self.assertRaisesRegex(ValueError, "content changed"):
                self.install(receipt)
            target.write_bytes(before)
            self.assertFalse(self.destination.exists())
        text(self.transfer / "extra-runtime.dll", "truncated")
        with self.assertRaises(ValueError):
            self.install(receipt)
        self.assertFalse(self.destination.exists())

    def test_reject_stale_resources_and_unsafe_layout(self):
        with self.assertRaises(ValueError):
            pack.export(self.build, self.build / "destination", self.repo, self.pair)
        text(self.build / "settings/identity.key")
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.transfer.exists())

    def test_refuse_unexpected_transfer_files(self):
        receipt, _ = self.export()
        text(self.transfer / "tools/direct6/ssl.py")
        with self.assertRaises(ValueError):
            self.install(receipt)
        self.assertFalse(self.destination.exists())

    def test_pe_kind_and_hash(self):
        wrong = self.work / "swapped.dll"
        shutil.copyfile(self.root / "probe.exe", wrong)
        with self.assertRaises(ValueError):
            pack.pe64(wrong)
        receipt, _ = self.export()
        with (self.transfer / "extra-runtime.dll").open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.install(receipt)


if __name__ == "__main__":
    unittest.main(verbosity=2)
