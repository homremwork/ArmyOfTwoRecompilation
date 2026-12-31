"""Exercise the actual DTLS memory BIO and IPv6 transport with controlled faults."""
import asyncio
from contextlib import ExitStack
from pathlib import Path
import random
import shutil
import socket
import tempfile
import unittest

from OpenSSL import SSL

import credentials
from datagrams import BRIDGE, MAX_SIZE, MTU, Secure
from peer import bound


class Faults:
    def __init__(self, udp):
        self.udp = udp
        self.drop = False
        self.chaos = False
        self.rng = random.Random(5600)
        self.drops = self.maximum = 0

    def sendto(self, record, target):
        self.maximum = max(self.maximum, len(record))
        if self.drop:
            self.drop = False
            self.drops += 1
        elif self.chaos:
            # One-way delay, reordering and duplication below the DTLS layer.
            loop = asyncio.get_running_loop()
            loop.call_later(self.rng.uniform(.015, .065), self.udp.sendto, record, target)
            loop.call_later(.080, self.udp.sendto, record, target)
        else:
            self.udp.sendto(record, target)


class Probe(Secure):
    def connection_made(self, udp):
        self.link = Faults(udp)
        self.link.drop = self.side == 1
        super().connection_made(self.link)


class Sink:
    def __init__(self):
        self.messages = asyncio.Queue()

    def sendto(self, data, target):
        self.messages.put_nowait((data, target))


class Wire(unittest.IsolatedAsyncioTestCase):
    async def create(self, wrong_peer=False):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        keys = [root / "left", root / "right"]
        for directory in keys:
            credentials.create(directory)
        for i in range(2):
            shutil.copyfile(keys[1-i] / "self.pem", keys[i] / "peer.pem")
        if wrong_peer:
            credentials.create(root / "third")
            shutil.copyfile(root / "third/self.pem", keys[1] / "peer.pem")
        socks = [stack.enter_context(bound("::1", 0, socket.SOCK_DGRAM)) for _ in keys]
        peers = [Probe(i, keys[i], socks[1-i].getsockname()[:2]) for i in range(2)]
        for p, sock in zip(peers, socks):
            p.local[BRIDGE[2]] = Sink()
            udp, _ = await asyncio.get_running_loop().create_datagram_endpoint(lambda: p, sock=sock)
            stack.callback(udp.close)
        return peers

    async def test_untrusted_certificate(self):
        left, right = await self.create(True)
        error = await asyncio.wait_for(right.stopped, timeout=6)
        self.assertIsInstance(error, SSL.Error)
        self.assertFalse(left.ready.is_set() or right.ready.is_set())

    async def test_loss_reordering_and_recovery(self):
        peers = await self.create()
        async with asyncio.timeout(7):
            for p in peers:
                await p.ready.wait()
                p.enabled = p.link.chaos = True
        self.assertEqual(peers[1].link.drops, 1)
        for a, b in [peers, peers[::-1]]:
            sink = b.local[BRIDGE[2]].messages
            # One lost fragment must not reach the guest or block a new datagram.
            a.link.drop = True
            a.transmit(2, bytes(3000))
            big = random.Random(7600).randbytes(MAX_SIZE)
            a.transmit(2, big)
            self.assertEqual(await asyncio.wait_for(sink.get(), 2), (big, ("::1", 36100+b.side, 0, 0)))
            await asyncio.sleep(.60)
            a.transmit(2, b"after silence")
            self.assertEqual(await asyncio.wait_for(sink.get(), 2), (b"after silence", ("::1", 36100+b.side, 0, 0)))
            await asyncio.sleep(.1)
            self.assertTrue(sink.empty())
            self.assertFalse(b.fragments.open)
            self.assertLessEqual(a.link.maximum, MTU)
            self.assertEqual(b.received, [0, 0, 2, 0])
            self.assertFalse(a.stopped.done() or b.stopped.done())


if __name__ == "__main__":
    unittest.main(verbosity=2)
