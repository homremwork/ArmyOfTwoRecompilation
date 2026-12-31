"""One direct IPv6 peer. Local game services are reachable only via ::1."""
import argparse
import asyncio
from contextlib import ExitStack
from hashlib import sha256
import ipaddress
import json
import os
import re
from pathlib import Path
import socket
import sys

import credentials
from datagrams import BRIDGE, Local, Secure

SERVICES = (18480, 18485, 13505)
LOOP = "::1"
TRIAL_LANE = 4


def trial_labels(doc, pair, profile):
    """Only import two bounded diagnostic labels from the pinned host."""
    if not isinstance(doc, dict) or doc.get("pair") != pair:
        raise ValueError("the host has a different build or game files")
    if profile not in ("play", "trace") or doc.get("profile") != profile:
        raise ValueError("both players must choose the same PLAY or TRACE mode")
    fields = (doc.get("run"), doc.get("level"))
    if not all(isinstance(s, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", s) for s in fields):
        raise ValueError("invalid run or level from host")
    return fields


def endpoint(text):
    addr = ipaddress.IPv6Address(text)
    if ("%" in text or addr.is_multicast or addr.is_link_local or
            addr.is_unspecified or addr.ipv4_mapped):
        raise ValueError("expected numeric unicast IPv6")
    return str(addr)


def bound(ip, port, kind=socket.SOCK_STREAM):
    sock = socket.socket(socket.AF_INET6, kind)
    try:
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        if os.name == "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        elif kind == socket.SOCK_STREAM and port:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setblocking(False)
        sock.bind((ip, port))
        return sock
    except BaseException:
        sock.close()
        raise


async def connect(ip, peer, port, context=None):
    sock = bound(ip, 0)
    try:
        # Windows Proactor passes the address to ConnectEx. CPython's
        # _overlapped selects AF_INET6 by tuple length, even on a v6 socket.
        await asyncio.get_running_loop().sock_connect(sock, (peer, port, 0, 0))
        if context:
            return await asyncio.open_connection(sock=sock, ssl=context, server_hostname="",
                                                 ssl_handshake_timeout=6)
        return await asyncio.open_connection(sock=sock)
    except BaseException:
        sock.close()
        raise


async def pipe(left, right):
    async def pump(reader, writer):
        while data := await reader.read(16384):
            writer.write(data)
            await writer.drain()

    tasks = (asyncio.create_task(pump(left[0], right[1])),
             asyncio.create_task(pump(right[0], left[1])))
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def hello(reader, role, pair):
    header = (await reader.readuntil(b"\n")).split()
    if len(header) != 6 or header[:2] != [b"AO26", role.encode()]:
        raise ValueError("unexpected local role or wire version")
    xuid, n, s, m = map(int, header[2:])
    if not (0 < n <= 64 and 0 < s <= 4096 and 0 < m <= 8192):
        raise ValueError("invalid hello lengths")
    name = (await reader.readexactly(n)).decode().strip().casefold()
    labels = [os.getenv(key, "") for key in ("AO2_RUN_ID", "AO2_LEVEL")]
    return dict(protocol=1, role=role, pair=pair, xuid=xuid, name=name,
                trial=sha256(json.dumps(labels).encode()).hexdigest(),
                settings=sha256(await reader.readexactly(s)).hexdigest(),
                math=sha256(await reader.readexactly(m)).hexdigest(),
                nonce=os.urandom(16).hex())


def compare(me, peer):
    if set(me) != set(peer):
        raise ValueError("incomplete admission")
    for key in ("protocol", "pair", "trial", "settings", "math"):
        if peer[key] != me[key]:
            raise ValueError("incompatible " + key)
    if {me["role"], peer["role"]} != {"host", "partner"}:
        raise ValueError("role conflict")
    for entry in (me, peer):
        xuid = entry["xuid"]
        if (type(xuid) is not int or not 0 < xuid < (1 << 64) or not xuid & 0x7fffffff or
                not isinstance(entry["name"], str) or not entry["name"].strip() or
                not re.fullmatch("[a-z0-9_-]{1,15}", entry["name"].casefold()) or len(bytes.fromhex(entry["nonce"])) != 16):
            raise ValueError("bad identity or nonce")
    if not (me["xuid"] ^ peer["xuid"]) & 0x7fffffff or me["name"] == peer["name"].strip().casefold():
        raise ValueError("duplicate EA identity or player name")
    ordered = [me, peer] if me["role"] == "host" else [peer, me]
    return sha256(json.dumps(ordered, sort_keys=True).encode()).digest()


async def exchange(reader, writer, block):
    writer.write(block)
    await writer.drain()
    if await reader.readexactly(len(block)) != block:
        raise ValueError("session binding mismatch")


class Pair:
    def __init__(self, args, pair):
        self.args = args
        self.pair = pair
        self.side = int(args.role == "partner")
        self.ctx, self.pin = credentials.tls(args.keys, self.side)
        self.path = Secure(self.side, args.keys, (args.peer, args.peer_port))
        loop = asyncio.get_running_loop()
        self.game = loop.create_future()
        self.control = loop.create_future()
        self.epoch = None
        self.busy = 0

    def pinned(self, writer):
        actual = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
        return actual == self.pin and writer.get_extra_info("peername")[0] == self.args.peer

    def local(self, reader, writer):
        if self.game.done():
            writer.close()
        else:
            self.game.set_result((reader, writer))

    async def incoming(self, reader, writer):
        target = None
        self.busy += 1
        try:
            if self.busy > 16 or not self.pinned(writer):
                return
            lane = (await asyncio.wait_for(reader.readexactly(1), 5))[0]
            if lane == TRIAL_LANE and not self.control.done():
                # This lane is only reached after mutual TLS and exact pin/IP
                # checks. It cannot open a service or admit the game.
                offer = dict(pair=self.pair, profile=os.getenv("AO2_TRIAL_PROFILE"),
                             run=os.getenv("AO2_RUN_ID"), level=os.getenv("AO2_LEVEL"))
                writer.write(json.dumps(offer).encode() + b"\n")
                await writer.drain()
                return
            if lane == 0 and not self.control.done():
                self.control.set_result((reader, writer))
                writer = None
                return
            if lane not in (1, 2, 3) or self.epoch is None:
                return
            if await asyncio.wait_for(reader.readexactly(32), 5) != self.epoch:
                return
            target = await connect(LOOP, LOOP, SERVICES[lane - 1] + 200)
            await pipe((reader, writer), target)
        except (OSError, EOFError, TimeoutError):
            pass
        finally:
            self.busy -= 1
            if target:
                target[1].close()
            if writer:
                writer.close()

    async def outgoing(self, lane, reader, writer):
        remote = None
        self.busy += 1
        try:
            if self.busy > 16 or self.epoch is None:
                return
            remote = await asyncio.wait_for(self.connect_remote(), 8)
            remote[1].write(bytes([lane]) + self.epoch)
            await pipe((reader, writer), remote)
        except (OSError, EOFError, TimeoutError):
            pass
        finally:
            self.busy -= 1
            writer.close()
            if remote:
                remote[1].close()

    async def connect_remote(self):
        pair = await connect(self.args.local, self.args.peer, self.args.peer_port, self.ctx)
        if not self.pinned(pair[1]):
            pair[1].close()
            raise ValueError("unexpected peer certificate")
        return pair

    async def follow_host(self):
        while True:
            try:
                reader, writer = await self.connect_remote()
                break
            except ConnectionRefusedError:
                await asyncio.sleep(.5)
        try:
            writer.write(bytes([TRIAL_LANE]))
            await writer.drain()
            raw = await asyncio.wait_for(reader.readuntil(b"\n"), 5)
            if len(raw) > 512:
                raise ValueError("invalid host offer")
            run, level = trial_labels(json.loads(raw), self.pair, os.getenv("AO2_TRIAL_PROFILE"))
            os.environ.update(AO2_RUN_ID=run, AO2_LEVEL=level)
            print("TRIAL", run, level, flush=True)
        finally:
            writer.close()

    async def run(self, stack):
        args = self.args
        loop = asyncio.get_running_loop()

        async def listen(ip, port, callback, **options):
            # Keep exclusive binding on Windows. The previous session's
            # accepted sockets can hold the address during a quick restart.
            for attempt in range(25):
                try:
                    sock = stack.enter_context(bound(ip, port))
                    break
                except OSError as error:
                    if os.name != "nt" or getattr(error, "winerror", None) not in (10048, 10013) or attempt == 24:
                        raise
                    if not attempt:
                        print(f"Waiting for TCP port {port} to become available...", file=sys.stderr)
                    await asyncio.sleep(.5)
            sock.listen(8)
            server = await asyncio.start_server(callback, sock=sock, limit=8192, **options)
            stack.callback(server.close)

        async def datagram(ip, port, handler):
            sock = stack.enter_context(bound(ip, port, socket.SOCK_DGRAM))
            transport, _ = await loop.create_datagram_endpoint(lambda: handler, sock=sock)
            stack.callback(transport.close)
            return transport

        if args.follow_host:
            async with asyncio.timeout(args.timeout):
                await self.follow_host()
        await listen(LOOP, 36300 + self.side, self.local)
        if not self.side:
            await listen(args.local, args.port, self.incoming, ssl=self.ctx, ssl_handshake_timeout=5)
        for port in set(BRIDGE):
            self.path.local[port] = await datagram(LOOP, port + self.side, Local(self.path, port))
        print("READY for local " + args.role, flush=True)
        async with asyncio.timeout(args.timeout):
            local_in, local_out = await self.game
            stack.callback(local_out.close)
            own = await hello(local_in, args.role, self.pair)
            if self.side:
                while True:
                    try:
                        remote = await self.connect_remote()
                        break
                    except ConnectionRefusedError:
                        await asyncio.sleep(0.25)
                self.control.set_result(remote)
                remote[1].write(b"\0")
            reader, writer = await self.control
            stack.callback(writer.close)
            writer.write(json.dumps(own).encode() + b"\n")
            await writer.drain()
            peer = json.loads(await reader.readuntil(b"\n"))
            epoch = compare(own, peer)
            self.path.peer_xuid = peer["xuid"]
            self.path.title = 0 if args.fixture else 0x4541084C
            await exchange(reader, writer, epoch)
            await datagram(args.local, args.port, self.path)
            await self.path.ready.wait()
            # Bind the mutually authenticated DTLS session to this TLS run.
            binding = self.path.conn.export_keying_material(b"EXPORTER-AO2-Direct6", 32, epoch)
            await exchange(reader, writer, binding)
            local_out.write(f"{peer['xuid']:016x}".encode())
            if await local_in.readexactly(1) != b"R":
                raise ValueError("game was not ready")
            self.epoch = epoch
            if self.side:
                for lane, port in enumerate(SERVICES, 1):
                    async def accept(r, w, kind=lane):
                        await self.outgoing(kind, r, w)
                    await listen(LOOP, port + 100, accept)
            self.path.enabled = True
            await exchange(reader, writer, b"READY" + epoch)
            local_out.write(b"G")
            await local_out.drain()
        print("ADMITTED TLS 1.3 + DTLS", self.path.conn.get_protocol_version_name(),
              "session", epoch.hex()[:12], flush=True)

        async def heartbeat():
            while True:
                await asyncio.wait_for(exchange(reader, writer, b"."), 20)
                await asyncio.sleep(5)

        jobs = (asyncio.create_task(local_in.read(1)), asyncio.create_task(heartbeat()))
        try:
            done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in jobs:
                task.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)


async def serve(args, pair):
    machine = Pair(args, pair)
    with ExitStack() as stack:
        task = asyncio.create_task(machine.run(stack))
        try:
            done, _ = await asyncio.wait([task, machine.path.stopped], return_when=asyncio.FIRST_COMPLETED)
            if task in done:
                task.result()
            else:
                raise machine.path.stopped.result()
        finally:
            machine.path.enabled = False
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            print("datagrams sent", machine.path.sent, "received", machine.path.received,
                  "rejected", machine.path.rejected, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["host", "partner"])
    parser.add_argument("--local", type=endpoint, required=True)
    parser.add_argument("--peer", type=endpoint, required=True)
    parser.add_argument("--port", type=int, default=39470)
    parser.add_argument("--peer-port", type=int)
    parser.add_argument("--keys", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=110)
    parser.add_argument("--follow-host", action="store_true", help="get trial labels over pinned TLS")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--fixture", action="store_true", help="synthetic loopback only")
    mode.add_argument("--manifest", type=Path)
    args = parser.parse_args()
    if args.follow_host and args.role != "partner":
        parser.error("--follow-host requires partner mode")
    if args.peer_port is None:
        args.peer_port = args.port
    if (not 1 <= args.timeout <= 120 or not 1024 <= min(args.port, args.peer_port) or
            max(args.port, args.peer_port) > 65535 or (args.local == LOOP) != (args.peer == LOOP) or
            args.local == args.peer and (args.local != LOOP or args.port == args.peer_port)):
        parser.error("invalid direct6 endpoint pair or timeout")
    if args.fixture:
        if args.local != LOOP:
            parser.error("fixtures require ::1")
        pair = "loopback-fixture"
    else:
        from manifest import verify
        pair = verify(args.manifest)
    asyncio.run(serve(args, pair))


if __name__ == "__main__":
    try:
        main()
    except (OSError, EOFError, ValueError, TimeoutError) as exc:
        # Socket errors can include the peer address.
        reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        sys.exit(f"direct6 stopped: {reason}")
