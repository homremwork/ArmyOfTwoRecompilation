"""Run two Linux SDK tool processes over native IPv6 loopback.

Use --bridge only with local helpers already running. --ea additionally
requires the matching EA service listeners. --tcp-echo runs without EA.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
import socket
import subprocess
import tempfile


def echo(listener, service):
    listener.settimeout(12)
    conn, peer = listener.accept()
    with conn:
        conn.settimeout(4)
        value = conn.recv(2, socket.MSG_WAITALL)
        if peer[0] != "::1" or int.from_bytes(value, "big") != service:
            raise RuntimeError(f"bad service endpoint for {service}")
        conn.sendall(value)


def run_pair(probe, *, bridge=False, tcp_echo=False, ea=False):
    mode = "--bridge" if bridge else "--loop6"
    extra = ["--tcp-echo"] if tcp_echo else (["--ea"] if ea else [])
    with ExitStack() as stack:
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=6))
        services = []
        if tcp_echo:
            for offset in (0, 100):
                for port in (18480, 18485, 13505):
                    listener = stack.enter_context(socket.socket(socket.AF_INET6, socket.SOCK_STREAM))
                    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    listener.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                    listener.bind(("::1", port + offset))
                    listener.listen(1)
                    services.append(pool.submit(echo, listener, port))
        # The processes have unrelated working directories and share no
        # marker files. The socketpair carries test phases and identity only.
        pair = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        for endpoint in pair:
            stack.enter_context(endpoint)
        peers = []
        try:
            for role, endpoint in zip(("host", "partner"), pair):
                private = stack.enter_context(tempfile.TemporaryDirectory(prefix=f"ao2-{role}-"))
                (Path(private) / role).mkdir()
                fd = endpoint.fileno()
                peers.append(subprocess.Popen(
                    [probe, role, private, "36020", mode, str(fd), *extra],
                    cwd=private, pass_fds=(fd,)))
                endpoint.close()
            statuses = [peer.wait(timeout=35) for peer in peers]
            if any(statuses):
                raise RuntimeError(f"SDK session probe exit statuses {statuses}")
            for check in services:
                check.result()
        finally:
            for peer in peers:
                if peer.poll() is None:
                    peer.kill()
                    peer.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("probe", type=Path)
    parser.add_argument("--bridge", action="store_true", help="use running local IPv6 helpers")
    parser.add_argument("--repeat", type=int, default=1)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--tcp-echo", action="store_true", help="self-contained TCP mapping check")
    group.add_argument("--ea", action="store_true", help="exercise running EA service via XSocket")
    opts = parser.parse_args()
    if opts.repeat < 1:
        parser.error("--repeat must be positive")
    for run in range(opts.repeat):
        run_pair(opts.probe.resolve(), bridge=opts.bridge, tcp_echo=opts.tcp_echo, ea=opts.ea)
        print(f"PASS SDK IPv6 pair {run + 1}/{opts.repeat}", flush=True)
