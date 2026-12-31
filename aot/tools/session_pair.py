"""Run two SDK tool-mode processes on distinct Linux loopback aliases."""
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

exe = Path(sys.argv[1]).resolve()
with tempfile.TemporaryDirectory(prefix="ao2-session-") as directory:
    with socket.socket(type=socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = str(probe.getsockname()[1])
    peers = []
    try:
        for role in ("host", "partner"):
            (Path(directory) / role).mkdir()
            peers.append(subprocess.Popen([exe, role, directory, port], cwd=directory))
        status = [p.wait(timeout=25) for p in peers]
        if any(status):
            sys.exit(f"session process exit codes {status}")
    finally:
        for process in peers:
            if process.poll() is None:
                process.kill()
                process.wait()
