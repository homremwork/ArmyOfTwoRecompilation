"""Private Windows x64 runtime transfer. No extraction, code generation or network access.

Before running a transferred copy, compare its SHA-256 with the build host's
installer digest over a trusted channel. Run Python 3.11+ with -I -B.
"""
import argparse
from contextlib import contextmanager
import hashlib
import importlib.util
import json
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile

RECEIPT = "windows-transfer.json"
INSTALLER = "tools/direct6/package_windows.py"
HELPERS = {
    "tools/direct6/" + item for item in
    ("package_windows.py", "manifest.py", "play.py", "peer.py", "datagrams.py", "credentials.py",
     "check_peer.py", "path6.py", "requirements.txt")
} | {
    "tools/diagnostics/" + item for item in
    ("check.py", "profile_flags.py", "play.toml", "trace.toml", "shared.toml", "flight_pair.py",
     "trace_pair.py")
}
RESOURCE = re.compile(
    r"settings/(?:hardware\.toml|mapping\.toml|online\.toml|gamecontrollerdb\.txt|README\.md)"
    r"|localization/(?:fonts/(?:Tektur\.ttf|OFL-Tektur\.txt)|(?:rus|ptb)/(?:dlc/)?[A-Za-z0-9_]+\.int)"
)


def regular(path):
    if path.is_symlink() or getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"linked entry {path.name}")
    return path


def sha(path):
    if not regular(path).is_file() or not path.stat().st_size:
        raise ValueError(f"missing or empty file {path.name}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pe64(path):
    """Check EXE/DLL kind, AMD64 machine, PE32+ and bounds, without loading the binary."""
    with regular(path).open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError(f"expected a PE image in {path.name}")
        stream.seek(60)
        offset, = struct.unpack("<I", stream.read(4))
        if not 64 <= offset <= path.stat().st_size - 26:
            raise ValueError("invalid PE offset")
        stream.seek(offset)
        sig, cpu, size, flags, magic = struct.unpack("<4sH14xHHH", stream.read(26))
        if ((sig, cpu, magic) != (b"PE\0\0", 0x8664, 0x20b) or not flags & 2 or size < 2 or
                offset + 24 + size > path.stat().st_size or
                bool(flags & 0x2000) != (path.suffix.lower() == ".dll")):
            raise ValueError(f"unexpected Windows x64 image {path.name}")


def included(name):
    """Constrain the transfer even if the build folder holds private files."""
    if name in HELPERS or name in ("LICENSE", "armyoftworecomp.exe") or RESOURCE.fullmatch(name):
        return True
    return (re.fullmatch(r"[A-Za-z0-9_+.-]+\.dll", name, re.IGNORECASE | re.ASCII) is not None
            and not PureWindowsPath(name).is_reserved())


def inventory(root, installed=False):
    regular(root)
    values = {}
    seen = set()
    for path in root.rglob("*"):
        regular(path)
        name = path.relative_to(root).as_posix()
        if name.casefold() in seen:
            raise ValueError("case-insensitive path collision")
        seen.add(name.casefold())
        if path.is_dir() or name == RECEIPT or (installed and name == "direct6-manifest.json"):
            continue
        if not included(name):
            raise ValueError(f"unexpected transfer entry {name}")
        values[name] = sha(path)
        if path.suffix.lower() in (".exe", ".dll"):
            pe64(path)
    if not HELPERS.issubset(values):
        raise ValueError("missing helper")
    return values


def load_manifest(path):
    # Called on the build host or *after* verifying every transferred helper.
    spec = importlib.util.spec_from_file_location("manifest", regular(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def staging(destination, *inputs):
    if destination.exists() or destination.is_symlink():
        raise ValueError("choose a new destination")
    if any(destination.resolve().is_relative_to(root.resolve()) for root in inputs):
        raise ValueError("destination must be separate from input folders")
    destination.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / "runtime"
        stage.mkdir()
        yield stage
        if destination.exists() or destination.is_symlink():
            raise ValueError("destination appeared during staging")
        stage.rename(destination)


def copy(src, dest, name):
    if not included(name):
        raise ValueError(f"unapproved resource {name}")
    path = dest / name
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(regular(src), path)


def export(build, destination, repo, pair):
    m = load_manifest(repo / "aot/tools/direct6/manifest.py")
    path = build / m.NAME
    doc = json.loads(path.read_text(encoding="utf-8"))
    data = m.contract(repo, build, doc["contract"]["clang"], "windows")
    if (doc["contract"] != data or doc["id"] != pair or m.key(data) != pair or
            Path(doc["assets"]) != (repo / "aot/assets").resolve()):
        raise ValueError("Windows build and expected pair differ")
    # Reconstruct the public portion from validated fields. Exclude all host paths.
    files = m.package(build, "windows")
    if files != doc["files"] or doc["platform"] != "windows":
        raise ValueError("sealed Windows runtime changed")
    tracked = subprocess.check_output(
        ["git", "-C", repo / "aot", "ls-files", "-z", "--", "settings", "localization", "tools"]
    ).decode("utf-8").split("\0")
    with staging(destination, build, repo) as stage:
        for name in files.keys() - {"settings", "localization"}:
            copy(build / name, stage, name)
        for name in tracked:
            if name in HELPERS:
                copy(repo / "aot" / name, stage, name)
            elif name.startswith(("settings/", "localization/")):
                if sha(build / name) != sha(repo / "aot" / name):
                    raise ValueError(f"non-default resource {name}")
                copy(build / name, stage, name)
        copy(repo / "LICENSE", stage, "LICENSE")
        if m.package(stage, "windows") != files:
            raise ValueError("staged runtime differs from sealed build")
        receipt = dict(format=1, id=pair, contract=data, files=files, payload=inventory(stage))
        (stage / RECEIPT).write_text(json.dumps(receipt, sort_keys=True, indent=2), encoding="utf-8")
        fingerprint = sha(stage / RECEIPT)
        installer = sha(stage / INSTALLER)
    return fingerprint, installer


def checked(folder, pair, fingerprint, installed=False):
    receipt = folder / RECEIPT
    if sha(receipt) != fingerprint:
        raise ValueError("transfer receipt SHA-256 mismatch")
    doc = json.loads(receipt.read_text(encoding="utf-8"))
    if doc["format"] != 1 or doc["id"] != pair:
        raise ValueError("wrong release or pair")
    if inventory(folder, installed) != doc["payload"]:
        raise ValueError("transfer file SHA-256 mismatch")
    return doc


def install(source, destination, assets, pair, fingerprint):
    doc = checked(source, pair, fingerprint)
    # The receipt omits the original asset path. Bind a separate recipient
    # disc tree only if its image, patch and complete content inventory match.
    with staging(destination, source, assets) as stage:
        for name in doc["payload"]:
            copy(source / name, stage, name)
        shutil.copyfile(source / RECEIPT, stage / RECEIPT)
        checked(stage, pair, fingerprint)
        m = load_manifest(stage / "tools/direct6/manifest.py")
        record = dict(platform="windows", id=pair, contract=doc["contract"], files=doc["files"],
                      assets=str(regular(assets).resolve(strict=True)), tools=m.inventory(stage / "tools"))
        manifest = stage / m.NAME
        manifest.write_text(json.dumps(record, sort_keys=True, indent=2), encoding="utf-8")
        if m.verify(manifest, "windows") != pair:
            raise ValueError("installed pair changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("export", "install", "verify"):
        command = sub.add_parser(action)
        command.add_argument("source", type=Path)
        if action != "verify":
            command.add_argument("destination", type=Path)
        command.add_argument("--pair-id", required=True, type=str.lower)
        if action == "export":
            command.add_argument("--repo", type=Path, required=True)
        else:
            command.add_argument("--receipt-sha256", required=True, type=str.lower)
        if action == "install":
            command.add_argument("--assets", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "export":
        receipt, installer = export(args.source, args.destination, args.repo, args.pair_id)
        print("Receipt SHA256", receipt)
        print("Installer SHA256", installer)
    elif args.action == "install":
        install(args.source, args.destination, args.assets, args.pair_id, args.receipt_sha256)
    else:
        doc = checked(args.source, args.pair_id, args.receipt_sha256, installed=True)
        m = load_manifest(args.source / "tools/direct6/manifest.py")
        if m.verify(args.source / m.NAME, "windows") != doc["id"]:
            raise ValueError("unexpected installed pair")
    print("Pair", args.pair_id)


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    try:
        main()
    except (OSError, KeyError, TypeError, ValueError, struct.error, subprocess.CalledProcessError) as exc:
        sys.exit(f"Windows package failed: {exc}")
