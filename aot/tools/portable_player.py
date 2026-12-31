"""Windows partner entry point. The trusted ZIP contains the interpreter and helper dependencies."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess as sp
import sys
import tempfile
from types import SimpleNamespace


def inventory(root):
    # The receipt is for accidental damage and mixed versions. A malicious
    # replacement of the entire archive requires an independent ZIP digest.
    files = {}
    folders = ["tools", "runtime"]
    if (root / "payload").exists():
        folders.append("payload/tools")
    for folder in folders:
        start = root / folder
        if not start.is_dir():
            raise ValueError(f"Missing {folder}. Extract the whole ZIP to a new folder.")
        for path in (start, *start.rglob("*")):
            if (path.is_symlink() or
                    getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError("Unexpected link in the unpacked files.")
            if path.is_file():
                with path.open("rb") as f:
                    files[path.relative_to(root).as_posix()] = hashlib.file_digest(f, "sha256").hexdigest()
    return files


@contextmanager
def player_lock(home):
    # Use an OS lock rather than a marker that a crash can leave stuck.
    import msvcrt
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (home / "running.lock").open("a+b") as f:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("Close the other game or setup window before starting again.") from exc
        yield


def bind(payload, transfer, assets):
    """Bind the unmodified transfer receipt to this player's local disc directory."""
    import manifest
    record = dict(platform="windows", id=transfer["id"], contract=transfer["contract"],
                  files=transfer["files"], assets=str(assets.resolve(strict=True)),
                  tools=manifest.inventory(payload / "tools"))
    path = payload / manifest.NAME
    with tempfile.NamedTemporaryFile("w", dir=payload, delete=False, encoding="utf-8") as f:
        temp = Path(f.name)
        json.dump(record, f, sort_keys=True)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return path


def solo(payload, assets, home):
    # Separate solo saves so a hardware smoke test cannot change the campaign.
    work = home / "solo"
    work.mkdir(parents=True, exist_ok=True)
    options = [
        f"--game_data_root={assets}", f"--user_data_root={work / 'saves'}", f"--cache_root={work / 'cache'}",
        "--ao2_identity_file=./identity.key", "--ao2_net_mode=lan", "--ao2_coop_server=false",
        "--ao2_steam=false", "--ao2_quick_play=false", "--net_bind_ip=127.1.0.1",
        "--net_lan_discovery=false", "--ao2_native_gpu=on", "--ao2_native_gpu_resolution_scale=1",
        "--ao2_native_gpu_vsync=false", "--ao2_invites=false", "--resolution=1280x720",
        "--window_width=1280", "--window_height=720", "--fullscreen=false", "--resolution_scale=1",
        "--vsync=false", "--ao2_fps_unlock=true", "--ao2_fps_unlock_mode=2", "--ao2_fps_target=30",
        "--ao2_decouple=true", "--ao2_sim_hz=30", "--log_to_files=false",
    ]
    return sp.run([payload / "armyoftworecomp.exe", *options], cwd=work).returncode


def game(root, home, release, mode):
    import package_windows

    payload = root / "payload"
    print("Checking Windows build", release["version"], "pair", release["pair"][:16], flush=True)
    transfer = package_windows.checked(payload, release["pair"], release["receipt"], installed=True)
    import manifest
    import player_setup
    import play
    if mode == "solo":
        assets = player_setup.find_assets(root, home)
        manifest.verify(bind(payload, transfer, assets), "windows")
        return solo(payload, assets, home)
    if mode not in ("setup", "connection", "play", "trace"):
        raise ValueError("Choose PLAY, TRACE, SOLO, SETUP or CHECK CONNECTION.")
    user = player_setup.setup(root, home, edit=mode == "setup")
    print("Tell the host this PC's current IPv6 address", user["local"], flush=True)
    if mode == "connection":
        return sp.run([sys.executable, "-B", payload / "tools/direct6/check_peer.py",
                       "partner", "--local", user["local"], "--peer", user["peer"],
                       "--keys", user["keys"]], cwd=user["state"]).returncode
    path = bind(payload, transfer, user.pop("assets"))
    if mode == "setup":
        print("Checking your local game files. This can take a minute.", flush=True)
        manifest.verify(path, "windows")
        print("Setup complete. Start the same mode as the Linux player.")
        return 0
    args = SimpleNamespace(**user, role="partner", profile=mode, port=39470,
                           peer_port=None, run="", level="")
    # peer.py verifies the entire bound manifest before contacting the host
    # or allowing play.launch to start the game. Do not scan the disc twice.
    return play.launch(args, payload, release["version"], follow_host=True)


def main():
    if os.name != "nt" or len(sys.argv) != 2 or sys.flags.optimize:
        raise ValueError("Use the included Windows launcher.")
    root = Path(__file__).resolve().parents[1]
    mode = sys.argv[1]
    release = json.loads((root / "release.json").read_bytes())
    if release["format"] != 1 or release["helpers"] != inventory(root):
        raise ValueError("Incomplete or changed files. Extract the complete ZIP to an empty folder.")
    if release["kind"] == "checks" and mode == "checks":
        import windows_checks
        windows_checks.run()
        return 0
    if release["kind"] != "game":
        raise ValueError("Wrong launch folder.")
    home = Path(os.environ["LOCALAPPDATA"]) / "AO2-Coop"
    if mode == "logs":
        logs = home / "state/diagnostics"
        if not logs.is_dir():
            raise ValueError("There are no campaign diagnostics for this Windows account yet.")
        os.startfile(logs)
        return 0
    with player_lock(home):
        return game(root, home, release, mode)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Cancelled.")
    except (OSError, EOFError, ValueError, RuntimeError, KeyError, ImportError, sp.SubprocessError) as error:
        sys.exit(f"Could not finish. {error}")
