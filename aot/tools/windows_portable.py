"""Make a private, self-contained Windows x64 ZIP on Linux using an offline cache."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import zipfile

from direct6 import package_windows as pack
import portable_player
import portable_runtime
import windows_checks

HERE = Path(__file__).resolve().parent
GAME = {"PLAY": "play", "DEBUG TRACE": "trace", "SOLO": "solo", "SETUP": "setup",
        "CHECK CONNECTION": "connection", "OPEN LOGS": "logs"}
CHECKS = {"RUN CHECKS": "checks"}
CHECK_GUIDE = """Windows 10 x64 checks

Extract the entire ZIP into a new local folder and double-click RUN CHECKS.cmd.
You need a PC with x86-64-v3 support. No installations, game files or GPU are needed.
Keep IPv6 enabled. These tests run only on this computer and use loopback ports
39470 and 39471. Close other test or game windows first.

Two isolated tests intentionally read a protected memory page. If a test fails,
record the first error and exit code. Keep logs private. These checks do not
prove that the game or a two-computer session will work.
"""
PLAYER_GUIDE = """Windows 10 x64 campaign partner

Use Extract All into a NEW local folder for each version, for example C:\\AO2\\r01.
Keep your own matching EU game files in C:\\AO2\\GameFiles so updates reuse them.
The folder must contain default.xex, default.xexp, AO2Game and the remaining disc files.
You can also paste your existing folder path when prompted.

Double-click SOLO.cmd to check local startup with separate saves. No pairing is needed.
For first-time co-op, double-click SETUP.cmd. It asks for your player name and
the host's IPv6 address. Send only the public self.pem to the Linux player.
Place the public certificate they send you here as peer.pem. Confirm fingerprints
on a trusted call before accepting. Tell the host your current IPv6 address.
Your private key stays in your Windows profile.

Once paired, double-click PLAY.cmd after the Linux player starts the matching build and mode.
Wait for ADMITTED before searching for the campaign. Leave the console open.
DEBUG TRACE.cmd starts a short diagnostic run with the same simulation settings.
Both players must choose TRACE. Close both games before switching modes or versions.
Use OPEN LOGS.cmd for local diagnostics. Share only reviewed logs privately.

SETUP.cmd changes the saved settings or pairing. CHECK CONNECTION.cmd tests
the actual route while the Linux player runs the matching connection check.
Windows Firewall may need a rule restricted to the host IPv6 address on UDP 39470.
If a port is still busy after exiting, close the previous session and wait before retrying.

Your saves, identity and keys stay under %LOCALAPPDATA%\\AO2-Coop.
Never send that folder. Keep backups. To roll back, close the game and start
the matching older folder on both PCs with compatible saves.
"""


def launcher(mode):
    # No interpolation of game paths, addresses or player input into cmd.exe.
    pause = "pause" if mode in ("checks", "connection", "setup") else "if not \"%result%\"==\"0\" pause"
    return f"""@echo off
setlocal DisableDelayedExpansion
pushd "%~dp0" || (pause & exit /b 1)
"runtime\\python.exe" -I -B -X utf8 "tools\\portable_player.py" {mode}
set "result=%errorlevel%"
if not "%result%"=="0" echo Stopped with code %result%. See the first message above.
{pause}
popd
exit /b %result%
""".replace("\n", "\r\n").encode("ascii")


def copy_file(source, dest):
    if not pack.regular(source).is_file():
        raise ValueError(f"missing regular file {source.name}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)


def notices(root, sdk, tc):
    dest = root / "notices"
    copy_file(tc / "LICENSE.TXT", dest / "LLVM-MinGW-LICENSE.TXT")
    copy_file(sdk / "LICENSE", dest / "rexglue/LICENSE")
    third = sdk / "thirdparty"
    for folder in [*third.iterdir(), third / "libmspack/libmspack"]:
        if not folder.is_dir() or folder.is_symlink():
            continue
        for path in folder.iterdir():
            if path.is_file() and path.name.lower().split(".")[0] in (
                    "license", "licence", "copyright", "notice", "copying"):
                copy_file(path, dest / "rexglue" / path.relative_to(sdk))


def bundle(root, cache, sdk, tc, release):
    portable_runtime.stage(cache, root / "runtime")
    copy_file(HERE / "portable_player.py", root / "tools/portable_player.py")
    notices(root, sdk, tc)
    game = release["kind"] == "game"
    for name, mode in (GAME if game else CHECKS).items():
        (root / f"{name}.cmd").write_bytes(launcher(mode))
    guide = PLAYER_GUIDE if game else CHECK_GUIDE
    (root / "START HERE.txt").write_bytes(guide.replace("\n", "\r\n").encode("ascii"))
    doc = dict(release, format=1, helpers=portable_player.inventory(root))
    (root / "release.json").write_text(json.dumps(doc, sort_keys=True, indent=2), encoding="utf-8")


def archive(out, prepare):
    out = out.absolute()
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() or out.is_symlink() or out.suffix.lower() != ".zip":
        raise ValueError("use a new private ZIP path")
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        root = Path(temp) / "kit"
        root.mkdir()
        prepare(root)
        file = Path(temp) / "stage.zip"
        names = set()
        with zipfile.ZipFile(file, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=5) as z:
            for path in sorted(root.rglob("*")):
                if pack.regular(path).is_dir():
                    continue
                name = path.relative_to(root).as_posix()
                if name.casefold() in names or "\\" in name or ":" in name:
                    raise ValueError(f"unsafe or duplicate entry {name}")
                names.add(name.casefold())
                z.write(path, name)
        with zipfile.ZipFile(file) as z:
            if len(names) != len(z.infolist()) or z.testzip():
                raise ValueError("ZIP verification failed")
        os.link(file, out)  # Atomic, no clobber, same filesystem as output.
    digest = pack.sha(out)
    print(f"Windows ZIP {out}\nSHA-256 {digest}")
    return digest


def checks(smoke, probes, cache, sdk, tc, out):
    def prepare(root):
        for name, path in windows_checks.files(smoke, probes).items():
            copy_file(path, root / "tools" / name)
        bundle(root, cache, sdk, tc, dict(kind="checks"))
    return archive(out, prepare)


def game(transfer, pair, receipt, version, cache, sdk, tc, out):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}", version) or version.endswith("."):
        raise ValueError("invalid version")
    if not re.fullmatch("[0-9a-f]{64}", pair):
        raise ValueError("invalid pair ID")

    def prepare(root):
        doc = pack.checked(transfer, pair, receipt)
        if any(pack.sha(HERE.parent / name) != doc["payload"][name] for name in pack.HELPERS):
            raise ValueError("use this transfer's original helper revision for the ZIP")
        payload = root / "payload"
        for name in (*doc["payload"], pack.RECEIPT):
            copy_file(transfer / name, payload / name)
        pack.checked(payload, pair, receipt)
        copy_file(HERE / "direct6/player_setup.py", root / "tools/direct6/player_setup.py")
        bundle(root, cache, sdk, tc, dict(kind="game", version=version, pair=pair, receipt=receipt))
    return archive(out, prepare)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--toolchain", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    probe = sub.add_parser("checks")
    probe.add_argument("--smoke", type=Path, required=True)
    probe.add_argument("--probes", type=Path, required=True)
    player = sub.add_parser("game")
    player.add_argument("--transfer", type=Path, required=True)
    player.add_argument("--version", required=True)
    player.add_argument("--pair-id", required=True)
    player.add_argument("--receipt-sha256", required=True)
    a = parser.parse_args()
    os.umask(0o077)
    common = (a.cache, a.sdk, a.toolchain, a.out)
    if a.action == "checks":
        checks(a.smoke, a.probes, *common)
    else:
        game(a.transfer, a.pair_id, a.receipt_sha256, a.version, *common)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(f"Portable packaging failed. {exc}")
