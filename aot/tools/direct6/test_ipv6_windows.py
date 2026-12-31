"""Check Windows Proactor address shapes on the live TLS + DTLS loopback path."""
import asyncio
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from OpenSSL import SSL

import check_peer
import credentials
from datagrams import Secure
from peer import bound


class IPv6AddressTests(unittest.IsolatedAsyncioTestCase):
    async def test_unicode_private_directories(self):
        with tempfile.TemporaryDirectory() as root:
            left, right = Path(root) / "Иван Игры", Path(root) / "Zoë 玩家"
            for path in (left, right):
                credentials.create(path)
            shutil.copyfile(right / "self.pem", left / "peer.pem")
            shutil.copyfile(left / "self.pem", right / "peer.pem")
            with bound("::1", 0) as a, bound("::1", 0) as b:
                x, y = a.getsockname()[1], b.getsockname()[1]
            results = await asyncio.gather(
                check_peer.run("host", left, "::1", x, "::1", y, 5),
                check_peer.run("partner", right, "::1", y, "::1", x, 5))
            self.assertEqual(results, [True, True])
            # A different valid key must still fail before opening the DTLS lane.
            shutil.copyfile(right / "key.pem", left / "key.pem")
            with self.assertRaises(SSL.Error):
                Secure(0, left, ("::1", y))

    async def test_full_socket_addresses(self):
        # Selector loops accept two-element IPv6 destinations, whereas
        # CPython _overlapped treats those as IPv4. Observe all three
        # call sites without replacing any real TCP or UDP operations.
        loop = asyncio.get_running_loop()
        connect = loop.sock_connect
        made = Secure.connection_made
        deliver = check_peer.Sample.sendto
        tcp, udp, local = [], [], []

        async def record_connect(sock, address):
            tcp.append(address)
            return await connect(sock, address)

        def record_transport(protocol, transport):
            sendto = transport.sendto

            def record_send(data, address):
                udp.append(address)
                return sendto(data, address)

            transport.sendto = record_send
            made(protocol, transport)

        def record_delivery(sample, data, address):
            local.append(address)
            return deliver(sample, data, address)

        with patch.object(loop, "sock_connect", record_connect), \
                patch.object(Secure, "connection_made", record_transport), \
                patch.object(check_peer.Sample, "sendto", record_delivery):
            self.assertTrue(await check_peer.self_test())
        for lane in (tcp, udp, local):
            self.assertTrue(lane)
            for address in lane:
                self.assertEqual(address, ("::1", address[1], 0, 0))


if __name__ == "__main__":
    unittest.main()
