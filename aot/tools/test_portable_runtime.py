"""Offline checks. Set AO2_PORTABLE_CACHE to exercise the actual Windows archives.

Put llvm-readobj on PATH to additionally check the wheels' CPython symbol imports.
No Windows code is executed on Linux.
"""
from base64 import urlsafe_b64encode
import csv
from hashlib import sha256
from importlib.machinery import PathFinder
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import portable_runtime as runtime

CACHE = os.environ.get("AO2_PORTABLE_CACHE")


class Runtime(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)
        self.dest = self.temp / "runtime"

    def test_lock(self):
        items = dict(runtime.artifacts())
        self.assertEqual(len(items), 5)
        for name, item in items.items():
            self.assertRegex(item["sha256"], "^[0-9a-f]{64}$")
            self.assertTrue(item["licenses"])
            self.assertTrue(name.endswith(("-embed-amd64.zip", "-win_amd64.whl", "-none-any.whl")))
        with patch.object(runtime.sys, "platform", "win32"), self.assertRaises(RuntimeError):
            runtime.fetch(self.temp / "cache")

    def test_fails_closed(self):
        cache = self.temp / "cache"
        cache.mkdir()
        name, item = next(runtime.artifacts())
        with patch.object(runtime, "build_opener", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                runtime.stage(cache, self.dest)
            with (cache / name).open("wb") as file:
                file.truncate(item["size"])
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                runtime.stage(cache, self.dest)
        self.assertFalse(self.dest.exists())
        self.dest.mkdir()
        with self.assertRaisesRegex(ValueError, "new destination"):
            runtime.stage(cache, self.dest)

    def test_reject_unsafe_paths(self):
        for name in ("../escape", "/absolute", "a\\b", "setup.pth", "pkg.data/scripts/install"):
            data = BytesIO()
            with ZipFile(data, "w") as archive:
                archive.writestr(name, b"example")
            with ZipFile(data) as archive, self.assertRaises(ValueError):
                runtime.extract(archive, self.dest, {"licenses": []})

    @unittest.skipUnless(CACHE, "set AO2_PORTABLE_CACHE to test the locked payload")
    def test_offline_stage(self):
        with patch.object(runtime, "build_opener", side_effect=AssertionError):
            runtime.stage(Path(CACHE), self.dest)
        root = self.dest
        self.assertEqual((root / runtime.LOCK.name).read_bytes(), runtime.LOCK.read_bytes())
        names = [str(p.relative_to(root.parent)) for p in root.rglob("*") if p.is_file()]
        self.assertEqual(len(names), len({name.casefold() for name in names}))
        self.assertLess(max(map(len, names)), 90)
        for name, item in runtime.artifacts():
            folder = root if name.endswith(".zip") else root / "wheels"
            with ZipFile(Path(CACHE) / name) as archive:
                for license in item["licenses"]:
                    self.assertEqual((folder / license).read_bytes(), archive.read(license))
        for record in (root / "wheels").glob("*.dist-info/RECORD"):
            with record.open(newline="", encoding="utf-8") as file:
                for name, digest, size in csv.reader(file):
                    path = root / "wheels" / name
                    if path == record:
                        continue
                    data = path.read_bytes()
                    expected = urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
                    self.assertEqual((digest, size), ("sha256=" + expected, str(len(data))))
        paths = (root / "python314._pth").read_text().splitlines()
        self.assertEqual(paths[:3], ["python314.zip", ".", "wheels"])
        self.assertEqual(paths[3:], ["../tools/direct6", "../tools/diagnostics", "../tools/cross_lite",
                                    "../tools", "../payload/tools/direct6", "../payload/tools/diagnostics"])
        # Exercise path lookup without importing Windows bytecode or extension modules.
        for kit in ("tools", "payload/tools"):
            with tempfile.TemporaryDirectory(dir=self.temp) as tmp:
                for module, folder in (("credentials", "direct6"), ("check", "diagnostics")):
                    path = Path(tmp) / kit / folder / (module + ".py")
                    path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(runtime.LOCK.parent / folder / path.name, path)
                search = [str(root / p) for p in paths[:3]]
                search.extend(str((Path(tmp) / "runtime" / p).resolve()) for p in paths[3:])
                for module in ("OpenSSL", "cryptography", "cffi", "pycparser", "credentials", "check"):
                    self.assertIsNotNone(PathFinder.find_spec(module, search), module)
                self.assertIsNone(PathFinder.find_spec("pip", search))
        lock = json.loads(runtime.LOCK.read_bytes())
        lock["wheels"][0]["version"] = "0"
        with self.assertRaisesRegex(ValueError, "incompatible wheel"):
            runtime.check_dependencies(root, lock)
        (root / "python3.dll").unlink()
        with self.assertRaisesRegex(ValueError, "unresolved Windows dependency"):
            runtime.check_runtime(root)

    @unittest.skipUnless(CACHE and shutil.which("llvm-readobj"), "needs cache and llvm-readobj")
    def test_native_extensions(self):
        runtime.stage(Path(CACHE), self.dest)

        def read(option, path):
            return subprocess.check_output(["llvm-readobj", option, path], text=True)

        forwards = dict(re.findall(r"  Name: (\w+)\n  ForwardedTo: python314\.(\w+)",
                                    read("--coff-exports", self.dest / "python3.dll")))
        exports = set(re.findall(r"  Name: (\w+)", read("--coff-exports", self.dest / "python314.dll")))
        for binary in (self.dest / "wheels").rglob("*.pyd"):
            imports = read("--coff-imports", binary).split("Import {")
            [block] = [chunk for chunk in imports if "Name: python3" in chunk]
            names = set(re.findall(r"  Symbol: (\w+) ", block))
            self.assertTrue(names)
            if "Name: python3.dll" in block:
                names = {forwards[n] for n in names}
            self.assertFalse(names - exports, binary.name)


if __name__ == "__main__":
    unittest.main()
