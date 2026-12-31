"""Two independent peer helpers + two C++ hosts + optional live SDK pair."""
import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import signal
import subprocess as sp
import sys
import tempfile

import credentials

HERE = Path(__file__).resolve().parent
ROLES = ("host", "partner")


def run(exe, partner, sdk, repeat, reject, ea, profile, follow_host=False):
    def spawn(*args, env=None):
        process = sp.Popen(args, stdin=sp.PIPE, stdout=sp.PIPE, text=True, cwd=work, env=env)

        def stop():
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdout.close()
            process.stdin.close()
        stack.callback(stop)
        return process

    with ExitStack() as stack:
        work = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for role in ROLES:
            credentials.create(work / role)
        helpers = []
        for i, role in enumerate(ROLES):
            path = work / role
            shutil.copyfile(work / ROLES[1-i] / "self.pem", path / "peer.pem")
            automatic = follow_host and i == 1
            env = dict(os.environ, AO2_TRIAL_PROFILE=profile,
                       AO2_RUN_ID="" if automatic else "r01-07", AO2_LEVEL="" if automatic else "test")
            helper = spawn(sys.executable, "-B", HERE / "peer.py", role, "--keys", path, "--fixture",
                           "--local", "::1", "--peer", "::1", "--port", str(39470+i),
                           "--peer-port", str(39471-i), "--timeout", "15",
                           *(["--follow-host"] if automatic else []), env=env)
            if automatic and helper.stdout.readline().strip() != "TRIAL r01-07 test":
                raise RuntimeError("pinned host trial handoff failed")
            if not helper.stdout.readline().startswith("READY "):
                raise RuntimeError("helper did not start")
            helpers.append(helper)
        peers = [spawn(partner if i else exe, role, "trace" if i and reject else profile)
                 for i, role in enumerate(ROLES)]
        if reject:
            if not all(p.wait(timeout=20) == 1 for p in peers):
                raise RuntimeError("accepted inconsistent settings")
            if not all(p.wait(timeout=3) != 0 for p in helpers):
                raise RuntimeError("helpers failed to reject")
            print("PASS conflicting PLAY/TRACE settings refused before local services opened")
            return

        def expect(p, word):
            got = p.stdout.readline().strip()
            if got != word:
                raise RuntimeError(f"expected {word}, received {got!r}")

        def call(i, action):
            p = peers[i]
            p.stdin.write(action + "\n")
            p.stdin.flush()
            expect(p, action)

        for p in peers:
            expect(p, "ready")
        for p in helpers:
            msg = p.stdout.readline().strip()
            if not msg.startswith("ADMITTED "):
                raise RuntimeError("missing ready barrier")
            print(msg, flush=True)
        for turn in range(repeat):
            if any(p.poll() is not None for p in helpers):
                raise RuntimeError("helper exited while the pair was active")
            for i in (0, 1):
                call(i, "begin")
            for i in (0, 1):
                call(i, "settings")
            first = turn % 2
            call(first, "skip")
            call(1-first, "skipped")
            if sdk:
                sp.run([sys.executable, "-B", HERE.parent / "session_loop6.py", sdk, "--bridge",
                        *(["--ea"] if ea else [])], check=True, timeout=45, cwd=work)
            call(first, "end")
            call(1-first, "bye")
            call(1-first, "end")
            print("PASS protected pair, settings, skip, bye, lifecycle", turn+1, flush=True)
        for p in peers:
            p.stdin.close()
        for p in peers:
            if p.wait(timeout=5):
                raise RuntimeError("C++ fixture failed during shutdown")
        for p in helpers:
            p.wait(timeout=5)
        if all(p.returncode for p in helpers):
            raise RuntimeError("both helpers failed during shutdown")
        for p in helpers:
            print(p.stdout.read().strip())


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("fixture", type=Path)
    ap.add_argument("--partner-fixture", type=Path, help="optionally compare another compiler or build")
    ap.add_argument("--sdk", type=Path)
    ap.add_argument("--ea", action="store_true", help="use SDK TCP route for the EA join")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--reject", action="store_true")
    ap.add_argument("--follow-host", action="store_true")
    ap.add_argument("--profile", choices=["play", "trace"], default="play")
    args = ap.parse_args()
    if args.repeat < 1 or (args.ea and not args.sdk) or (args.reject and args.profile != "play"):
        ap.error("invalid test options")
    if hasattr(signal, "alarm"):
        signal.alarm(35 + args.repeat * 55)
    run(args.fixture.resolve(), (args.partner_fixture or args.fixture).resolve(),
        args.sdk and args.sdk.resolve(), args.repeat, args.reject, args.ea, args.profile, args.follow_host)
