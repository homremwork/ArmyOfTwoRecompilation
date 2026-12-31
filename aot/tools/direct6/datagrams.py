"""Direct IPv6 DTLS lane. One local process, one admitted remote peer."""
import asyncio
import struct
import time
from collections import OrderedDict

from OpenSSL import SSL, crypto
from cryptography import x509
from cryptography.hazmat.primitives.serialization import load_pem_private_key

# XAM discovery requests, discovery replies, VDP, AO2L. These are local
# endpoints only. No packet can specify an IP address or arbitrary port.
DEST = (36020, 36110, 36100, 36120)
SOURCES = (36110, 36020, 36100, 36120)
BRIDGE = (36200, 36200, 36210, 36220)
HEADER = struct.Struct("!BBIHH")
MAX_PART = 1080
MAX_SIZE = 16384
MTU = 1200


def valid(lane, data):
    if lane in (0, 1):
        return (59 <= len(data) <= MAX_SIZE and data[:6] == b"2AOL\x01\x00" and
                data[6] in ((1, 3) if lane == 0 else (2, 4)))
    if lane == 3:
        if len(data) < 4 or data[:4] == bytes(4):
            return False
        data = data[4:]  # per-rematch generation, validated on reception
        return (len(data) in (16, 24, 40) and data[:4] == b"AO2L" and
                {0: 16, 1: 16, 2: 24, 3: 40, 4: 16}.get(int.from_bytes(data[8:12], "big")) == len(data))
    return lane == 2 and 0 < len(data) <= MAX_SIZE


def encode(lane, seq, data):
    if not valid(lane, data):
        raise ValueError("invalid datagram")
    for start in range(0, len(data), MAX_PART):
        yield HEADER.pack(1, lane, seq, len(data), start) + data[start:start + MAX_PART]


class Fragments:
    """Bound memory, tolerate reordering, discard incomplete messages."""
    def __init__(self):
        self.open = OrderedDict()

    def take(self, wire, now):
        while self.open and next(iter(self.open.values()))[0] <= now:
            self.open.popitem(last=False)
        if len(wire) <= HEADER.size:
            return
        version, lane, seq, size, offset = HEADER.unpack_from(wire)
        data = wire[HEADER.size:]
        if (version != 1 or lane >= len(DEST) or not 0 < size <= MAX_SIZE or
                offset % MAX_PART or len(data) != min(size - offset, MAX_PART)):
            return
        if size > MAX_PART:
            key = lane, seq
            if key not in self.open:
                if len(self.open) >= 32:
                    self.open.popitem(last=False)
                self.open[key] = now + 0.5, size, {}
            _, expected, parts = self.open[key]
            if size != expected or offset in parts:
                return
            parts[offset] = data
            if len(parts) != (size + MAX_PART - 1) // MAX_PART:
                return
            del self.open[key]
            data = b"".join(parts[i] for i in range(0, size, MAX_PART))
        if valid(lane, data):
            return lane, data


class Local(asyncio.DatagramProtocol):
    def __init__(self, path, port):
        self.path, self.port = path, port

    def datagram_received(self, data, addr):
        base = addr[1] - self.path.side
        if addr[0] != "::1" or base not in SOURCES:
            return
        lane = SOURCES.index(base)
        if self.port != BRIDGE[lane] or not self.path.enabled:
            return
        if not valid(lane, data):
            self.path.rejected += 1
            if len(data) > MAX_SIZE:
                self.path.fail(ValueError("guest packet exceeds 16 KiB"))
            return
        self.path.transmit(lane, data)


class Secure(asyncio.DatagramProtocol):
    """Memory BIO keeps platform socket handles inside the Python event loop."""
    def __init__(self, side, credentials, peer):
        self.peer = peer
        self.side = side
        self.enabled = False
        self.ready = asyncio.Event()
        self.stopped = asyncio.get_running_loop().create_future()
        self.local = {}
        self.fragments = Fragments()
        self.seq = self.rejected = 0
        self.peer_xuid = self.title = None
        self.sent, self.received = [0] * 4, [0] * 4
        self.timer = None
        peer = x509.load_pem_x509_certificate((credentials / "peer.pem").read_bytes())
        ctx = SSL.Context(SSL.DTLS_CLIENT_METHOD if side else SSL.DTLS_SERVER_METHOD)
        ctx.set_min_proto_version(0xFEFD)  # DTLS 1.2
        ctx.set_options(SSL.OP_NO_QUERY_MTU)
        # Open Unicode profile paths through pathlib. Only parsed credentials
        # reach pyOpenSSL, and the trust store and pin use the same peer bytes.
        ctx.use_certificate(x509.load_pem_x509_certificate((credentials / "self.pem").read_bytes()))
        ctx.use_privatekey(load_pem_private_key((credentials / "key.pem").read_bytes(), password=None))
        ctx.check_privatekey()
        ctx.get_cert_store().add_cert(crypto.X509.from_cryptography(peer))
        ctx.set_verify(SSL.VERIFY_PEER | SSL.VERIFY_FAIL_IF_NO_PEER_CERT,
                       lambda conn, cert, err, depth, ok: bool(ok and depth == 0 and
                                                               cert.to_cryptography() == peer))
        self.conn = SSL.Connection(ctx, None)
        self.conn.set_ciphertext_mtu(MTU)
        if side:
            self.conn.set_connect_state()
        else:
            self.conn.set_accept_state()

    def fail(self, exc):
        self.enabled = False
        if not self.stopped.done():
            self.stopped.set_result(exc)

    def connection_made(self, transport):
        self.transport = transport
        self.step()

    def connection_lost(self, exc):
        if self.timer:
            self.timer.cancel()
        self.fail(exc or ConnectionError("UDP closed"))

    def flush(self):
        # A memory BIO may contain several DTLS records in a handshake
        # flight. Emit one whole library-generated record per UDP payload.
        while True:
            try:
                raw = self.conn.bio_read(65536)
            except SSL.WantReadError:
                return
            while raw:
                if len(raw) < 13:
                    raise ValueError("incomplete DTLS header")
                length = 13 + int.from_bytes(raw[11:13], "big")
                if length > min(len(raw), MTU):
                    raise ValueError("DTLS record exceeds transport limit")
                # Windows Proactor's WSASendTo requires the full IPv6
                # sockaddr. Keep the two-field pin for incoming comparisons.
                self.transport.sendto(raw[:length], (*self.peer, 0, 0))
                raw = raw[length:]

    def datagram_received(self, wire, addr):
        # Explicit destination and source work with both asyncio selectors
        # and the Windows proactor's unconnected WSASendTo/WSARecvFrom.
        if addr[:2] != self.peer:
            return
        if not 13 <= len(wire) <= MTU or len(wire) != 13 + int.from_bytes(wire[11:13], "big"):
            return
        self.step(wire)

    def step(self, wire=None):
        if self.timer:
            self.timer.cancel()
        if self.stopped.done():
            return
        try:
            if wire:
                self.conn.bio_write(wire)
            elif not self.ready.is_set():
                self.conn.DTLSv1_handle_timeout()
            try:
                if not self.ready.is_set():
                    self.conn.do_handshake()
                    self.ready.set()
                while True:
                    data = self.conn.recv(16384)
                    if self.enabled:
                        message = self.fragments.take(data, time.monotonic())
                        if message is not None:
                            lane, payload = message
                            if lane in (0, 1) and (
                                    int.from_bytes(payload[51:59], "little") != self.peer_xuid or
                                    int.from_bytes(payload[7:11], "little") != self.title):
                                self.rejected += 1
                                continue
                            self.local[BRIDGE[lane]].sendto(payload, ("::1", DEST[lane] + self.side, 0, 0))
                            self.received[lane] += 1
                        elif len(data) < HEADER.size or HEADER.unpack_from(data)[3] <= MAX_PART:
                            self.rejected += 1
            except SSL.WantReadError:
                pass
            self.flush()
            delay = self.conn.DTLSv1_get_timeout()
            if delay is not None:
                self.timer = asyncio.get_running_loop().call_later(max(0.001, delay), self.step)
        except Exception as exc:
            self.fail(exc)

    def transmit(self, lane, data):
        try:
            self.seq = (self.seq + 1) & 0xFFFFFFFF
            for record in encode(lane, self.seq, data):
                if self.conn.send(record) != len(record):
                    raise ConnectionError("short DTLS write")
                self.flush()
            self.sent[lane] += 1
        except Exception as exc:
            self.fail(exc)
