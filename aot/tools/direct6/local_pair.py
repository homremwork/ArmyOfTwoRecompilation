"""Run two copies on ::1 only, using distinct temporary TCP and UDP ports."""
from contextlib import ExitStack
from pathlib import Path
import socket
import subprocess
import sys

with ExitStack() as stack:
    ports = []
    for i in range(2):
        for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
            s = stack.enter_context(socket.socket(socket.AF_INET6, kind))
            s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            s.bind(("::1", 0 if kind == socket.SOCK_STREAM else ports[i]))
            if kind == socket.SOCK_STREAM:
                ports.append(s.getsockname()[1])

cmd = [sys.executable, str(Path(__file__).with_name("path6.py")),
       "--local", "::1", "--peer", "::1", "--timeout", "12"]
host_port, join_port = map(str, ports)
with subprocess.Popen(cmd + ["host", "--port", host_port, "--peer-port", join_port],
                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as host:
    try:
        line = host.stdout.readline()
        if not line.startswith("READY"):
            sys.exit("Host startup failed: " + line)
        print("Join", flush=True)
        join = subprocess.run(cmd + ["join", "--port", join_port, "--peer-port", host_port],
                              timeout=15)
        print("Host")
        print(host.communicate(timeout=15)[0], end="")
        if host.returncode or join.returncode:
            sys.exit("Pair failed")
    finally:
        if host.poll() is None:
            host.kill()
