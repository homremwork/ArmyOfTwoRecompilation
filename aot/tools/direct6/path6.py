"""One fixed IPv6 peer, one TCP connection and two short UDP echo bursts."""
import argparse
import ipaddress
import math
import os
import select
import socket
import statistics
import struct
import sys
import time

SIZES = (64, 512, 1200, 1232)
SAMPLES = 3
HEADER = struct.Struct("!4s16sBBB")
now = time.monotonic


class QuietParser(argparse.ArgumentParser):
    def error(self, message):
        # argparse errors normally repeat arguments, including addresses.
        self.print_usage(sys.stderr)
        self.exit(2, "Invalid arguments or endpoint pair. See --help.\n")


def endpoint(value):
    addr = ipaddress.IPv6Address(value)
    if ("%" in value or addr.is_multicast or addr.is_unspecified or
            addr.is_link_local or addr.ipv4_mapped is not None):
        raise ValueError
    return addr


def options():
    p = QuietParser(description=__doc__)
    p.add_argument("role", choices=("host", "join"))
    for name in ("local", "peer"):
        p.add_argument("--" + name, type=endpoint, required=True,
                       help="numeric IPv6 unicast, no zone ID or link-local")
    p.add_argument("--port", type=int, default=39470,
                   help="local TCP and UDP port (default 39470)")
    p.add_argument("--peer-port", type=int, help="remote port (defaults to --port)")
    p.add_argument("--timeout", type=float, default=15,
                   help="seconds for TCP setup, then for all probes (default 15)")
    args = p.parse_args()
    if args.peer_port is None:
        args.peer_port = args.port
    if (not all(1 <= n <= 65535 for n in (args.port, args.peer_port))
            or not math.isfinite(args.timeout) or not 0 < args.timeout <= 120
            or args.local.is_loopback != args.peer.is_loopback
            or (args.local == args.peer and
                (not args.local.is_loopback or args.port == args.peer_port))):
        p.error("endpoint pair")
    return args


def left(deadline):
    remaining = deadline - now()
    if remaining <= 0:
        raise TimeoutError
    return remaining


def bind(sock, local):
    sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    sock.bind(local)


def send(sock, data, deadline):
    sock.settimeout(left(deadline))
    sock.sendall(data)


def read(sock, count, deadline):
    buf = bytearray()
    while len(buf) < count:
        sock.settimeout(left(deadline))
        part = sock.recv(count - len(buf))
        if not part:
            raise ConnectionError
        buf.extend(part)
    return bytes(buf)


def packet(tag, origin, seq, reply):
    n = SIZES[seq % len(SIZES)]
    return HEADER.pack(b"P6U1", tag, origin, seq, reply) + bytes([seq]) * (n - HEADER.size)


def burst(udp, tag, origin, deadline):
    times = {size: [] for size in SIZES}
    for seq in range(SAMPLES * len(SIZES)):
        request = packet(tag, origin, seq, 0)
        expected = packet(tag, origin, seq, 1)
        udp.settimeout(left(deadline))
        start = now()
        if udp.send(request) != len(request):
            raise OSError
        until = min(deadline, start + 0.300)
        while now() < until:
            try:
                udp.settimeout(left(until))
                if udp.recv(65535) == expected:
                    times[len(request)].append(1000 * (now() - start))
                    break
            except socket.timeout:
                break
    lost = 0
    for size, rtts in times.items():
        lost += SAMPLES - len(rtts)
        median = f"{statistics.median(rtts):.3f} ms" if rtts else "n/a"
        print(f"UDP {size:4d} B  replies {len(rtts)}/{SAMPLES}  "
              f"lost {SAMPLES-len(rtts)}  median RTT {median}", flush=True)
    return lost


def respond(tcp, udp, tag, origin, deadline):
    # A connected socket filters the source. Reply only once per exact test
    # request. Responses are generated locally and never larger than requests.
    allowed = {packet(tag, origin, seq, 0): packet(tag, origin, seq, 1)
               for seq in range(SAMPLES * len(SIZES))}
    while True:
        ready, _, _ = select.select([tcp, udp], [], [], left(deadline))
        if tcp in ready:
            msg = read(tcp, 2, deadline)
            if msg[0:1] != b"D" or msg[1] > SAMPLES * len(SIZES):
                raise ValueError
            send(tcp, b"A", deadline)
            return msg[1]
        if udp in ready:
            udp.settimeout(left(deadline))
            reply = allowed.pop(udp.recv(65535), None)
            if reply is not None and udp.send(reply) != len(reply):
                raise OSError


def test(tcp, udp, args):
    deadline = now() + args.timeout
    host = args.role == "host"
    # Session tag for accidental traffic separation, not authentication.
    if host:
        tag = os.urandom(16)
        send(tcp, b"P6T1" + tag, deadline)
        if read(tcp, 20, deadline) != b"P6OK" + tag:
            raise ValueError
    else:
        intro = read(tcp, 20, deadline)
        if intro[:4] != b"P6T1":
            raise ValueError
        tag = intro[4:]
        send(tcp, b"P6OK" + tag, deadline)
    print("TCP handshake passed", flush=True)
    total_lost = 0
    for origin in (0, 1):
        if (origin == 0) == host:
            lost = burst(udp, tag, origin, deadline)
            send(tcp, bytes([ord("D"), lost]), deadline)
            if read(tcp, 1, deadline) != b"A":
                raise ValueError
        else:
            lost = respond(tcp, udp, tag, origin, deadline)
        total_lost += lost
    print(f"Both directions combined, lost {total_lost}/{2*SAMPLES*len(SIZES)} UDP replies")
    return int(total_lost != 0)


def main(args):
    local = str(args.local), args.port
    peer = str(args.peer), args.peer_port
    with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as udp, \
            socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as tcp:
        bind(udp, local)
        udp.connect(peer)
        bind(tcp, local)
        deadline = now() + args.timeout
        if args.role == "join":
            tcp.settimeout(left(deadline))
            tcp.connect(peer)
            return test(tcp, udp, args)
        tcp.listen(1)
        print("READY for the configured peer", flush=True)
        while True:
            tcp.settimeout(left(deadline))
            conn, remote = tcp.accept()
            with conn:
                if (ipaddress.IPv6Address(remote[0]), remote[1]) == (args.peer, args.peer_port):
                    return test(conn, udp, args)


if __name__ == "__main__":
    try:
        sys.exit(main(options()))
    except (TimeoutError, socket.timeout):
        sys.exit("Timed out during setup or exchange")
    except OSError as exc:
        sys.exit(f"Socket failure (OS error {getattr(exc, 'winerror', exc.errno)})")
    except ValueError:
        sys.exit("Invalid control packet")
