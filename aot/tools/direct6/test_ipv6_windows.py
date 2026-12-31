"""Check Windows Proactor address shapes on the live TLS + DTLS loopback path."""
import asyncio
import unittest
from unittest.mock import patch

import check_peer
from datagrams import Secure


class IPv6AddressTests(unittest.IsolatedAsyncioTestCase):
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
