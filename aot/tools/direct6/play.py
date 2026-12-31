"""Launch a verified local game package and its single native IPv6 peer."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import threading

import manifest
from peer import endpoint

HERE = Path(__file__).resolve().parent


def flags(args, assets):
    profile = sp.check_output([sys.executable, "-B", HERE.parent / "diagnostics/profile_flags.py",
                               args.profile], text=True).splitlines()
    options = [
        "--ao2_net_mode=direct6", f"--net_loop6_role={args.role}", "--net_loop6_bridge=true",
        "--net_discovery_port=36020", "--net_title_server_port=0", "--net_title_server_ip=192.0.2.1",
        "--ao2_coop_server=" + ("true" if args.role == "host" else "false"),
        "--ao2_steam=false", "--ao2_quick_play=false", "--ao2_public_game_search=true",
        "--net_gamertag=" + args.name, "--game_data_root=" + str(assets),
        "--user_data_root=" + str(args.state / "saves"), "--cache_root=" + str(args.state / "cache"),
        "--ao2_identity_file=./identity.key",
        "--fullscreen=false", "--resolution=1280x720", "--resolution_scale=1",
        "--window_width=1280", "--window_height=720",
        "--vsync=false",
    ]
    if manifest.HOST == "linux":
        options.extend(["--gpu_plugin=xenos", "--graphics_backend=vulkan"])
    else:
        options.extend(["--ao2_native_gpu=on", "--ao2_native_gpu_resolution_scale=1",
                        "--ao2_native_gpu_vsync=false", "--ao2_invites=false"])
    return profile + options


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role", choices=["host", "partner"])
    parser.add_argument("profile", choices=["play", "trace"])
    parser.add_argument("--versions", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--keys", type=Path, required=True)
    parser.add_argument("--local", type=endpoint, required=True)
    parser.add_argument("--peer", type=endpoint, required=True)
    parser.add_argument("--port", type=int, default=39470)
    parser.add_argument("--peer-port", type=int)
    parser.add_argument("--run", required=True)
    parser.add_argument("--level", required=True)
    parser.add_argument("--name", required=True)
    args = parser.parse_args()
    args.state = args.state.resolve()
    if not re.fullmatch("[A-Za-z0-9_-]{1,15}", args.name):
        parser.error("use a 1-15 character ASCII player name")
    if not all(re.fullmatch("[A-Za-z0-9_.-]{1,64}", x) for x in (args.run, args.level)):
        parser.error("use short, non-identifying ASCII run and level tags")
    root = args.versions.resolve()
    version = (root / "active.txt").read_text().strip()
    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,62}", version) or (root / version).is_symlink():
        parser.error("invalid selected version")
    package = root / version
    if args.state.is_relative_to(root) or args.keys.resolve().is_relative_to(root):
        parser.error("select an independent private state directory")
    return launch(args, package, version)


def launch(args, package, version, *, follow_host=False):
    """Launch a selected Linux package or a verified, unpacked Windows pair."""
    args.state.mkdir(exist_ok=True, parents=True, mode=0o700)
    file = package / manifest.NAME
    doc = json.loads(file.read_text(encoding="utf-8"))
    options = flags(args, Path(doc["assets"]))
    env = dict(os.environ, AO2_RUN_ID=args.run, AO2_LEVEL=args.level, AO2_TRIAL_PROFILE=args.profile)
    helper = [sys.executable, "-B", HERE / "peer.py", args.role, "--keys", args.keys.resolve(),
              "--local", args.local, "--peer", args.peer, "--port", str(args.port),
              "--peer-port", str(args.peer_port or args.port), "--manifest", file]
    if follow_host:
        helper.append("--follow-host")
        print("Checking game files and waiting for the Linux host...", flush=True)
    # peer.py verifies the binary and input digests before printing READY.
    def show_events(stream):
        for line in stream:
            print(line, end="", flush=True)

    with sp.Popen(helper, cwd=args.state, env=env, text=True, stdout=sp.PIPE) as peer:
        events = None
        try:
            if follow_host:
                trial = peer.stdout.readline().split()
                if (len(trial) != 3 or trial[0] != "TRIAL" or
                        not all(re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", v) for v in trial[1:])):
                    raise RuntimeError("Could not confirm the host. Check the message above, then retry.")
                env.update(AO2_RUN_ID=trial[1], AO2_LEVEL=trial[2])
                print("Joining trial", trial[1], "level", trial[2], flush=True)
            if peer.stdout.readline().strip() != "READY for local " + args.role:
                raise RuntimeError("local helper failed. Check manifest, credentials and ports")
            events = threading.Thread(target=show_events, args=(peer.stdout,))
            events.start()
            print("Starting", version, args.profile, "pair", doc["id"][:16], flush=True)
            with sp.Popen([package / manifest.NAMES[manifest.HOST][0], *options],
                          cwd=args.state, env=env) as game:
                while game.poll() is None:
                    try:
                        game.wait(timeout=1)
                    except sp.TimeoutExpired:
                        if peer.poll() is not None:
                            print("Peer helper stopped. Close the game and preserve diagnostics.",
                                  file=sys.stderr, flush=True)
                            game.wait()
                            return 1
                return game.returncode
        finally:
            if peer.poll() is None:
                try:
                    peer.wait(timeout=2)
                except sp.TimeoutExpired:
                    peer.terminate()
            if events:
                events.join(timeout=3)


if __name__ == "__main__":
    sys.exit(main())
