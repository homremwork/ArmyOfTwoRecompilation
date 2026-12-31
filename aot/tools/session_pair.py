"""Run two SDK tool-mode processes on distinct Linux loopback aliases."""
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

if len(sys.argv) not in (2, 3):
    sys.exit("usage: session_pair.py HOST [PARTNER] (two binaries limit the test to sessions)")
exes = [Path(arg).resolve() for arg in sys.argv[1:]]
args = ["--session-only"] if len(exes) == 2 else []
if len(exes) == 1:
    exes.append(exes[0])
with tempfile.TemporaryDirectory(prefix="ao2-session-") as directory:
    with socket.socket(type=socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = str(probe.getsockname()[1])
    peers = []
    try:
        for role, exe in zip(("host", "partner"), exes):
            (Path(directory) / role).mkdir()
            peers.append(subprocess.Popen([exe, role, directory, port, *args], cwd=directory))
        status = [p.wait(timeout=25) for p in peers]
        if any(status):
            sys.exit(f"session process exit codes {status}")
    finally:
        for process in peers:
            if process.poll() is None:
                process.kill()
                process.wait()
