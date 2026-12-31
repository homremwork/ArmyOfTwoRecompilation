"""Check the real TLS and DTLS path without opening any local game services."""
import argparse
import asyncio
from contextlib import ExitStack
import math
from pathlib import Path
import shutil
import socket
import statistics
import struct
import tempfile
import time

import credentials
from datagrams import BRIDGE, Secure
from peer import bound, connect, endpoint, exchange


class Sample:
    sizes = (64, 512, 1080, 1200, 4096)
    header = struct.Struct("!4sBBH")

    def __init__(self, path, count):
        self.path, self.count = path, count
        self.sent, self.answered, self.times = {}, set(), {}

    def packet(self, origin, reply, index):
        return self.header.pack(b"AO6P", origin, reply, index).ljust(
            self.sizes[index % len(self.sizes)], b"\xa5")

    def sendto(self, data, destination):
        # This is the only receiver. Do not send anything to a game socket.
        if len(data) < self.header.size:
            return
        magic, origin, reply, i = self.header.unpack_from(data)
        if (magic != b"AO6P" or origin > 1 or reply > 1 or i >= self.count
                or data != self.packet(origin, reply, i)):
            return
        if origin == self.path.side:
            if reply and i in self.sent and i not in self.times:
                self.times[i] = (time.monotonic() - self.sent[i]) * 1000
        elif not reply and i not in self.answered:
            self.answered.add(i)
            self.path.transmit(2, self.packet(origin, 1, i))

    async def run(self):
        for i in range(self.count):
            if self.path.stopped.done():
                raise self.path.stopped.result()
            self.sent[i] = time.monotonic()
            self.path.transmit(2, self.packet(self.path.side, 0, i))
            await asyncio.sleep(1/30)

    def report(self):
        times = sorted(self.times.values())
        text = f"Replies {len(times)}/{self.count}, requests received {len(self.answered)}/{self.count}"
        if times:
            text += f", RTT ms median {statistics.median(times):.2f}, p95 {times[math.ceil(.95*len(times))-1]:.2f}"
        print(text)
        return len(times) == len(self.answered) == self.count


async def run(role, keys, local, port, remote, peer_port, count):
    side = int(role == "partner")
    context, pin = credentials.tls(keys, side)
    loop = asyncio.get_running_loop()
    path = Secure(side, keys, (remote, peer_port))
    sample = Sample(path, count)
    path.local = {port: sample for port in set(BRIDGE)}
    with ExitStack() as stack:
        async with asyncio.timeout(90):
            if side:
                while True:
                    try:
                        reader, writer = await connect(local, remote, peer_port, context)
                        break
                    except ConnectionRefusedError:
                        await asyncio.sleep(.25)
            else:
                pending = loop.create_future()

                def accept(r, w):
                    if pending.done() or w.get_extra_info("peername")[0] != remote:
                        w.close()
                    else:
                        pending.set_result((r, w))

                sock = stack.enter_context(bound(local, port))
                sock.listen(2)
                server = await asyncio.start_server(accept, sock=sock, ssl=context, ssl_handshake_timeout=6)
                stack.callback(server.close)
                print("READY for the pinned partner", flush=True)
                reader, writer = await pending
            stack.callback(writer.close)
            if writer.get_extra_info("ssl_object").getpeercert(binary_form=True) != pin:
                raise ValueError("unexpected certificate")
            preamble = struct.pack("!8sH", b"AO6TEST1", count)
            await exchange(reader, writer, preamble)
            udp = stack.enter_context(bound(local, port, socket.SOCK_DGRAM))
            transport, _ = await loop.create_datagram_endpoint(lambda: path, sock=udp)
            stack.callback(transport.close)
            await path.ready.wait()
            binding = path.conn.export_keying_material(b"EXPORTER-AO2-Check", 32, preamble)
            path.enabled = True
            await exchange(reader, writer, binding)
        async with asyncio.timeout(10 + count / 10):
            await sample.run()
            await exchange(reader, writer, b"sent")
            await asyncio.sleep(1)
            passed = sample.report() and not path.stopped.done()
            writer.write(bytes([passed]))
            await writer.drain()
            other = await reader.readexactly(1)
            return passed and other == b"\1"


async def self_test():
    with tempfile.TemporaryDirectory() as work:
        paths = [Path(work) / role for role in ("host", "partner")]
        for path in paths:
            credentials.create(path)
        for i, path in enumerate(paths):
            shutil.copyfile(paths[1-i] / "self.pem", path / "peer.pem")
        with bound("::1", 0) as a, bound("::1", 0) as b:
            x, y = a.getsockname()[1], b.getsockname()[1]
        return all(await asyncio.gather(run("host", paths[0], "::1", x, "::1", y, 15),
                                        run("partner", paths[1], "::1", y, "::1", x, 15)))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("role", choices=["host", "partner", "self-test"])
    p.add_argument("--keys", type=Path)
    p.add_argument("--local", type=endpoint)
    p.add_argument("--peer", type=endpoint)
    p.add_argument("--port", type=int, default=39470)
    p.add_argument("--count", type=int, default=300)
    args = p.parse_args()
    if args.role == "self-test":
        ok = asyncio.run(self_test())
    else:
        if (not args.keys or not 1024 <= args.port <= 65535 or not 5 <= args.count <= 60000 or
                not args.local or not args.peer or "::1" in (args.local, args.peer) or args.local == args.peer):
            p.error("specify keys, two distinct unicast addresses, a high port and 5–60000 samples")
        ok = asyncio.run(run(args.role, args.keys, args.local, args.port, args.peer, args.port, args.count))
    raise SystemExit(0 if ok else 1)
