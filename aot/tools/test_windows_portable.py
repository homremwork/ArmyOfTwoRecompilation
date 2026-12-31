"""Exercise the unpacked-player workflow with ordinary fixtures, never a game or Windows process."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import zipfile

import portable_player as player
import windows_portable as builder

# Match the import names used by the bundled interpreter and reuse the
# generic PE and non-title inventory adapters in the transfer suite.
sys.path.insert(0, str(Path(__file__).parent / "direct6"))
import manifest
import play
import player_setup
import test_package_windows as fixture


class Portable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.WindowsTransfer.setUpClass()
        cls.addClassCleanup(fixture.WindowsTransfer.doClassCleanups)

    def setUp(self):
        f = self.case = fixture.WindowsTransfer()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.receipt, _ = f.export()
        self.output = f.work / "private.zip"
        self.root = f.work / "Windows setup (test) & new"
        self.home = f.work / "private state"
        self.cache = Path(os.environ.get("AO2_PORTABLE_CACHE", ""))
        self.sdk = f.work / "sdk"
        self.tc = f.work / "toolchain"
        (self.sdk / "thirdparty").mkdir(parents=True)
        fixture.text(self.sdk / "LICENSE")
        fixture.text(self.tc / "LICENSE.TXT")

    def build(self):
        f = self.case
        return builder.game(f.transfer, f.pair, self.receipt, "r01",
                            self.cache, self.sdk, self.tc, self.output)

    def unpack(self):
        def text_runtime(cache, dest):
            fixture.text(dest / "readme.txt")

        with patch.object(builder.portable_runtime, "stage", text_runtime):
            self.build()
        with zipfile.ZipFile(self.output) as z:
            self.assertIsNone(z.testzip())
            z.extractall(self.root)
        release = json.loads((self.root / "release.json").read_bytes())
        self.assertEqual(release["helpers"], player.inventory(self.root))
        return release

    def test_solo_no_pairing(self):
        doc = self.unpack()
        with patch.object(player_setup, "find_assets", return_value=self.case.assets), \
                patch.object(player_setup, "setup", side_effect=AssertionError), \
                patch.object(player, "solo", return_value=0) as run:
            self.assertEqual(player.game(self.root, self.home, doc, "solo"), 0)
            run.assert_called_once_with(self.root / "payload", self.case.assets, self.home)
            fixture.text(self.case.assets / "level/note.txt", "a different local asset")
            with self.assertRaisesRegex(ValueError, "content changed"):
                player.game(self.root, self.home, doc, "solo")
            self.assertEqual(run.call_count, 1)

    def test_profiles_share_state_but_do_not_overwrite_saves(self):
        doc = self.unpack()
        state = self.home / "state"
        save = state / "saves/note.txt"
        fixture.text(save, "previous run")
        for mode in ("play", "trace"):
            config = dict(assets=self.case.assets, state=state, keys=self.home / "keys",
                          local="2001:db8::2", peer="2001:db8::1", name="Player2")
            with patch.object(player_setup, "setup", return_value=config), \
                    patch.object(play, "launch", return_value=0) as run:
                self.assertEqual(player.game(self.root, self.home, doc, mode), 0)
                args, payload, version = run.call_args.args
                self.assertTrue(run.call_args.kwargs["follow_host"])
                self.assertEqual((args.profile, args.role, args.state), (mode, "partner", state))
                self.assertEqual(version, "r01")
                self.assertEqual(manifest.verify(payload / manifest.NAME, "windows"), self.case.pair)
        self.assertEqual(save.read_text(), "previous run")

    def test_modified_helper_or_payload(self):
        doc = self.unpack()
        fixture.text(self.root / "tools/portable_player.py", "changed")
        self.assertNotEqual(doc["helpers"], player.inventory(self.root))
        fixture.text(self.root / "payload/tools/direct6/play.py", "changed")
        with self.assertRaisesRegex(ValueError, "transfer file"):
            player.game(self.root, self.home, doc, "play")

    def test_no_overwrite_or_unexpected_files(self):
        fixture.text(self.case.transfer / "key.pem", "private marker")
        with self.assertRaisesRegex(ValueError, "unexpected transfer"):
            self.build()
        self.assertFalse(self.output.exists())
        fixture.text(self.output, "keep me")
        with self.assertRaisesRegex(ValueError, "new private ZIP"):
            self.build()
        self.assertEqual(self.output.read_text(), "keep me")

    def test_debug_and_release_cannot_match(self):
        f = self.case
        file = f.build / "research-build.json"
        config = json.loads(file.read_text())
        config["flags"]["AO2_DEBUG_HOST"] = "ON"
        file.write_text(json.dumps(config))
        debug = manifest.contract(f.repo, f.build, 19, "windows")
        self.assertTrue(debug["debug_host"])
        self.assertNotEqual(f.pair, manifest.key(debug))

    @unittest.skipUnless(os.environ.get("AO2_PORTABLE_CACHE"), "requires verified Windows cache")
    def test_real_embedded_runtime_and_launchers_with_generic_pe(self):
        self.assertEqual(self.build(), manifest.digest(self.output))
        with zipfile.ZipFile(self.output) as z:
            self.assertIsNone(z.testzip())
            z.extractall(self.root)
            names = set(z.namelist())
            self.assertIn("runtime/python.exe", names)
            self.assertIn("tools/direct6/player_setup.py", names)
            for name in builder.GAME:
                launch = z.read(name + ".cmd")
                self.assertIn(b'"runtime\\python.exe"', launch)
                self.assertNotIn(b"pip ", launch)
                self.assertNotIn(b"powershell", launch.lower())
            self.assertFalse(any(name.endswith((".xex", ".xexp", ".pem", ".key", ".pdb")) for name in names))
            self.assertFalse(any(name.startswith(("GameFiles/", "state/", "generated/")) for name in names))
        # Search only the isolated ._pth locations to catch a missing script directory.
        paths = (self.root / "runtime/python314._pth").read_text().splitlines()
        for module in ("player_setup", "play", "peer", "credentials", "datagrams", "check", "manifest",
                       "check_peer", "package_windows", "profile_flags", "portable_player"):
            locations = [self.root / "runtime" / entry / (module + ".py") for entry in paths]
            self.assertEqual(sum(p.is_file() for p in locations), 1, module)


if __name__ == "__main__":
    unittest.main(verbosity=2)
