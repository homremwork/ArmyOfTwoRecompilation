"""Private temporary folders, synthetic text, real local test certificates, no traffic."""
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import shutil
import socket
import tempfile
import unittest
from unittest.mock import patch

import credentials
import player_setup as setup


LOCAL = "2001:db8::2"
HOST = "2001:db8::1"


def sample_files(folder):
    # Exercise the actual directory and size checks under ordinary text names.
    folder.mkdir(parents=True, exist_ok=True)
    for name in setup.INPUT_NAMES:
        (folder / name).write_text("synthetic text only")
    (folder / "AO2Game").mkdir()
    (folder / "AO2Game/note.txt").write_text("private fixture")
    return folder


class PlayerSetup(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.root, self.home = self.work / "Game r01", self.work / "Local" / "AO2-Coop"
        names = patch.object(setup, "INPUT_NAMES", ("first.txt", "second.txt"))
        names.start()
        self.addCleanup(names.stop)
        self.assets = sample_files(self.root / "GameFiles")
        self.host = self.work / "host"
        self.host_pin = credentials.create(self.host)
        self.out = io.StringIO()

    def launch(self, *answers, edit=False, route=LOCAL):
        with patch("builtins.input", side_effect=answers) as prompts, redirect_stdout(self.out), \
                patch.object(setup, "_route", return_value=route):
            result = setup.setup(self.root, self.home, edit=edit)
            self.assertEqual(prompts.call_count, len(answers))
            return result

    def first(self):
        shutil.copyfile(self.host / "self.pem", self.root / "peer.pem")
        return self.launch("Player_2", HOST, "", "", "MATCH")

    def test_solo_precedence_and_no_network(self):
        sibling = sample_files(self.root.parent / "GameFiles")
        with patch("builtins.input", side_effect=AssertionError), patch.object(socket, "socket", side_effect=AssertionError):
            self.assertEqual(setup.find_assets(self.root, self.home), self.assets)
            (self.assets / "first.txt").write_bytes(b"")
            self.assertEqual(setup.find_assets(self.root, self.home), sibling)
        self.assertEqual([p.name for p in self.home.iterdir()], ["game-folder.json"])

    def test_solo_prompt_and_persistence(self):
        (self.assets / "AO2Game/note.txt").write_bytes(b"")
        external = sample_files(self.work / "Sample game files")
        with patch("builtins.input", side_effect=[str(self.assets), f'"{external}"']), redirect_stdout(self.out):
            self.assertEqual(setup.find_assets(self.root, self.home), external)
        with patch("builtins.input", side_effect=AssertionError):
            self.assertEqual(setup.find_assets(self.root, self.home), external)

    def test_route_sends_no_data(self):
        with patch.object(socket, "socket") as create:
            sock = create.return_value.__enter__.return_value
            sock.getsockname.return_value = (LOCAL, 0, 0, 0)
            self.assertEqual(setup._route(HOST), LOCAL)
            create.assert_called_once_with(socket.AF_INET6, socket.SOCK_DGRAM)
            sock.setsockopt.assert_called_once_with(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            sock.connect.assert_called_once_with((HOST, 39470))
            sock.send.assert_not_called()
            sock.sendto.assert_not_called()
            sock.connect.side_effect = OSError("no route")
            self.assertIsNone(setup._route(HOST))

    def test_first_then_update(self):
        result = self.first()
        self.assertEqual(result, dict(assets=self.assets, keys=self.home / "keys", state=self.home / "state",
                                      name="Player_2", peer=HOST, local=LOCAL))
        keys = result["keys"]
        private = (keys / "key.pem").read_bytes()
        public = (keys / "self.pem").read_bytes()
        (result["state"] / "note.txt").write_text("preserved")
        self.assertEqual(public, (self.root / "self.pem").read_bytes())
        self.assertNotIn("PRIVATE KEY", self.out.getvalue())
        self.assertIn(setup._fingerprint(self.host_pin), self.out.getvalue())
        self.assertNotIn(b"PRIVATE KEY", public)
        self.assertFalse((self.root / "key.pem").exists())
        self.root = self.work / "Game r02"
        self.root.mkdir()
        with patch.object(credentials, "create", side_effect=AssertionError):
            self.assertEqual(self.launch(), result)
        self.assertEqual(public, (self.root / "self.pem").read_bytes())
        self.assertEqual(private, (keys / "key.pem").read_bytes())
        self.assertEqual((result["state"] / "note.txt").read_text(), "preserved")

    def test_reject_invalid_addresses_and_fallback(self):
        result = self.launch("name with spaces", "Partner", "192.0.2.1", "::1", "fe80::abcd%2",
                             "::ffff:192.0.2.1", "ff02::1", HOST, HOST, LOCAL,
                             str(self.host / "self.pem"), "MATCH", route=None)
        self.assertEqual((result["peer"], result["local"]), (HOST, LOCAL))
        self.assertEqual(self.launch(route=None), result)

    def test_cancel_first_pairing_and_retry(self):
        with self.assertRaisesRegex(ValueError, "cancelled"):
            self.launch("Player", HOST, "", str(self.host / "self.pem"), "")
        self.assertFalse((self.home / "keys/peer.pem").exists())
        self.assertFalse((self.home / "player.json").exists())
        own = (self.home / "keys/key.pem").read_bytes()
        self.first()
        self.assertEqual((self.home / "keys/key.pem").read_bytes(), own)

    def test_self_or_private_bundle_rejected(self):
        with self.assertRaisesRegex(ValueError, "your own"):
            self.launch("Player", HOST, "", str(self.root / "self.pem"))
        bundle = self.host / "bundle.pem"
        bundle.write_bytes((self.host / "self.pem").read_bytes() + (self.host / "key.pem").read_bytes())
        with self.assertRaises(ValueError):
            self.launch("Player", HOST, "", str(bundle))
        self.assertFalse((self.home / "keys/peer.pem").exists())

    def test_host_change_requires_verified_pairing(self):
        old = self.first()
        other = self.work / "other"
        credentials.create(other)
        pending = ("", "NewName", "2001:db8::88", "", "CHANGE", str(other / "self.pem"))
        with self.assertRaisesRegex(ValueError, "cancelled"):
            self.launch(*pending, "NO", edit=True)
        self.assertEqual(self.launch(), old)
        new = self.launch(*pending, "MATCH", edit=True)
        self.assertEqual(new["name"], "NewName")
        self.assertEqual(new["peer"], "2001:db8::88")
        self.assertEqual(self.launch(), new)
        self.assertEqual((new["keys"] / "peer.pem").read_bytes(), (other / "self.pem").read_bytes())

    def test_edit_manual_folder_and_address(self):
        self.first()
        other = sample_files(self.work / "other")
        new = self.launch(str(other), "", "", "fd00::4", "", edit=True)
        self.assertEqual(new["local"], "fd00::4")
        self.assertEqual(new["assets"], other)
        self.assertEqual(self.launch(), new)

    def test_reject_stale_public_export_and_keep_private_identity(self):
        old = self.first()
        previous = (old["keys"] / "key.pem").read_bytes()
        shutil.copyfile(self.host / "self.pem", self.root / "self.pem")
        with self.assertRaisesRegex(ValueError, "different self.pem"):
            self.launch()
        self.assertEqual((self.root / "self.pem").read_bytes(), (self.host / "self.pem").read_bytes())
        self.assertEqual((old["keys"] / "key.pem").read_bytes(), previous)

    def test_reject_expired_and_mismatched_private_key(self):
        old = self.first()
        with patch.object(setup, "datetime") as clock:
            clock.now.return_value = datetime.now(timezone.utc) + timedelta(days=100)
            with self.assertRaisesRegex(ValueError, "valid dates"):
                self.launch()
        shutil.copyfile(self.host / "key.pem", old["keys"] / "key.pem")
        with self.assertRaisesRegex(ValueError, "key is missing or does not match"):
            self.launch()

    def test_enrollment_matches_actual_tls_pin(self):
        with patch.object(credentials, "tls", return_value=(None, b"different certificate")):
            with self.assertRaisesRegex(ValueError, "changed during setup"):
                self.first()
        self.assertFalse((self.home / "keys/peer.pem").exists())
        self.assertFalse((self.home / "player.json").exists())

    def test_lost_or_changed_pins(self):
        keys = self.first()["keys"]
        shutil.copyfile(keys / "self.pem", keys / "peer.pem")
        with self.assertRaisesRegex(ValueError, "saved host"):
            self.launch()
        shutil.copyfile(self.host / "self.pem", keys / "peer.pem")
        shutil.copyfile(self.host / "self.pem", keys / "self.pem")
        with self.assertRaisesRegex(ValueError, "certificate changed"):
            self.launch()
        shutil.rmtree(keys)
        with self.assertRaisesRegex(ValueError, "keys are missing"):
            self.launch()
        self.assertFalse(keys.exists())

    def test_failed_edit_preserves_peer(self):
        original = self.first()
        other = self.work / "other"
        credentials.create(other)
        with patch.object(credentials, "tls", side_effect=OSError("test failure")), self.assertRaises(OSError):
            self.launch("", "", "", "", "CHANGE", str(other / "self.pem"), "MATCH", edit=True)
        self.assertEqual(original, self.launch())

    def test_malformed_profile_never_resets(self):
        self.first()
        profile = self.home / "player.json"
        current = json.loads(profile.read_text())
        del current["self_sha256"]
        profile.write_text(json.dumps(current))
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            self.launch()
        self.assertEqual(json.loads(profile.read_text()), current)


if __name__ == "__main__":
    unittest.main(verbosity=2)
