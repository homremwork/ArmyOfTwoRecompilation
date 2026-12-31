"""Loopback-only checks covering validation, pinning and bounded responses."""
from contextlib import ExitStack
from pathlib import Path
import socket
import subprocess
import sys
import unittest

import path6

PROGRAM = [sys.executable, str(Path(path6.__file__).resolve())]


class Checks(unittest.TestCase):
    def test_bad_arguments(self):
        for addr in ("::", "ff02::1", "::ffff:127.0.0.1", "fe80::1", "fe80::1%1",
                     "127.0.0.1", "example.invalid", "2001:db8::17", "::1"):
            with self.subTest(addr=addr):
                proc = subprocess.run(PROGRAM + ["host", "--local", "::1", "--peer", addr],
                                      capture_output=True, text=True, timeout=5)
                self.assertEqual(proc.returncode, 2)
                self.assertNotIn(addr, proc.stdout + proc.stderr)

    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)

    def bound(self, kind, port=0):
        s = self.stack.enter_context(socket.socket(socket.AF_INET6, kind))
        path6.bind(s, ("::1", port))
        s.settimeout(2)
        return s

    def start(self, timeout):
        self.tcp = self.bound(socket.SOCK_STREAM)
        peer_port = self.tcp.getsockname()[1]
        self.udp = self.bound(socket.SOCK_DGRAM, peer_port)
        with self.bound(socket.SOCK_STREAM) as temp:
            local_port = temp.getsockname()[1]
            with self.bound(socket.SOCK_DGRAM, local_port):
                pass
        self.host = ("::1", local_port)
        proc = self.stack.enter_context(subprocess.Popen(
            PROGRAM + ["host", "--local", "::1", "--peer", "::1",
                       "--port", str(local_port), "--peer-port", str(peer_port),
                       "--timeout", str(timeout)], stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True))
        self.stack.callback(lambda: proc.poll() is None and proc.kill())
        self.assertTrue(proc.stdout.readline().startswith("READY"))
        return proc

    def test_unpinned_tcp_and_expiry(self):
        proc = self.start(0.7)
        other = self.bound(socket.SOCK_STREAM)
        other.connect(self.host)
        self.assertEqual(other.recv(1), b"")
        self.assertIn("Timed out", proc.communicate(timeout=3)[0])
        self.assertEqual(proc.returncode, 1)

    def test_reject_udp_and_count_lost_reply(self):
        proc = self.start(8)
        self.udp.connect(self.host)
        self.tcp.connect(self.host)
        deadline = path6.now() + 6
        intro = path6.read(self.tcp, 20, deadline)
        tag = intro[4:]
        self.tcp.sendall(b"P6OK" + tag)
        for seq in range(path6.SAMPLES * len(path6.SIZES)):
            self.assertEqual(self.udp.recv(65535), path6.packet(tag, 0, seq, 0))
            if seq:  # Deliberately omit the first reply.
                self.udp.send(path6.packet(tag, 0, seq, 1))
        self.assertEqual(path6.read(self.tcp, 2, deadline), b"D\x01")
        self.tcp.sendall(b"A")
        other = self.bound(socket.SOCK_DGRAM)
        other.connect(self.host)
        valid = path6.packet(tag, 1, 0, 0)
        for s, msg in ((other, valid), (self.udp, valid[:-1]), (self.udp, valid+b"!"),
                       (self.udp, b"bad" + valid[3:])):
            s.settimeout(0.1)
            s.send(msg)
            # Connected UDP may reject a foreign source with an ICMP error.
            rejected = (socket.timeout, ConnectionRefusedError, ConnectionResetError)
            with self.assertRaises(rejected if s is other else socket.timeout):
                s.recv(65535)
        self.udp.settimeout(1)
        self.udp.send(valid)
        self.assertEqual(self.udp.recv(65535), path6.packet(tag, 1, 0, 1))
        self.udp.settimeout(0.1)
        self.udp.send(valid)
        with self.assertRaises(socket.timeout):
            self.udp.recv(65535)
        self.tcp.sendall(b"D\x00")
        self.assertEqual(path6.read(self.tcp, 1, deadline), b"A")
        self.assertIn("lost 1/24", proc.communicate(timeout=3)[0])
        self.assertEqual(proc.returncode, 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
