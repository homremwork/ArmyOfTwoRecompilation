"""Verify local packages and select one immutable pair for an offline restart.

Manifests are private operator records, not signatures. Use a trusted build
directory and exchange the printed pair IDs over a trusted channel.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile

SDK = "1406e1b7b424365d487184db734ac468b5d6d1b3"
NAMES = {"windows": ("armyoftworecomp.exe", "rexruntime.dll"),
         "linux": ("armyoftworecomp", "librexruntime.so", "librexgpu-xenos.so")}
HOST = "windows" if os.name == "nt" else "linux"
NAME = "direct6-manifest.json"


def digest(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"missing, empty or linked input {path.name}")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def key(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def inventory(folder, generated=False):
    """Include every campaign file. Compare relative names across platforms."""
    values = {}
    seen = set()
    for path in folder.rglob("*"):
        if path.is_symlink():
            raise ValueError("linked inventory entry")
        if not path.is_file():
            continue
        name = path.relative_to(folder).as_posix()
        if generated and path.suffix not in (".h", ".cpp", ".inc", ".hpp"):
            continue
        if not generated and name in ("README.md", "icon.png"):
            continue
        if name.casefold() in seen:
            raise ValueError("case-insensitive path collision")
        seen.add(name.casefold())
        if generated:
            values[name] = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        else:
            with path.open("rb") as f:
                values[name] = hashlib.file_digest(f, "sha256").hexdigest()
    if not values:
        raise ValueError("empty inventory")
    return key(values)


def source_tree(repo):
    def git(*args):
        return sp.check_output(["git", "-C", repo, *args], text=True).strip()
    if git("status", "--porcelain", "--untracked-files=no", "--", "aot", "sdk_changes"):
        raise ValueError("commit source or overlay changes before sealing")
    return git("rev-parse", "HEAD^{tree}")


def contract(repo, folder, clang):
    root = repo / "aot"
    data = root / "assets"
    generated = folder / "generated/default"
    tree = source_tree(repo)
    if (folder / "game-source-tree.txt").read_text().strip() != tree:
        raise ValueError("the checkout and game build came from different source trees")
    build = json.loads((folder / "research-build.json").read_text())
    actual = (folder / "build-clang.txt").read_text().strip().split(".")
    if len(actual) < 2 or not all(v.isdigit() for v in actual) or clang != int(actual[0]):
        raise ValueError("Clang version does not match the recorded compiler")
    flags = build["flags"]
    overlay = repo / "sdk_changes/files"
    hashes = {p.relative_to(overlay).as_posix(): digest(p) for p in overlay.rglob("*") if p.is_file()}
    if (build["sdk"] != SDK or build["overlay"] != hashes or
            flags["AO2_USA"] != "OFF" or flags["REXGLUE_LTO"] != "OFF" or
            flags["AO2_PGO_PROFILE:FILEPATH"] or flags["AO2_HEADLESS"] != "OFF" or
            flags["AO2_LEGACY_LOG2F"] != ("ON" if HOST == "linux" else "OFF") or
            flags["AO2_LINUX_VULKAN"] != ("ON" if HOST == "linux" else "OFF")):
        raise ValueError("unexpected build or SDK configuration")
    cpu = flags["AO2_CPU_ARCH"]
    if not (generated / "armyoftworecomp_init.h").is_file() or not any(generated.rglob("*.cpp")):
        raise ValueError("generate the TU2 title on this system first")
    return dict(schema=1, title="4541084C", media="7E3E9BEA", update="0.0.2.1",
                sdk=SDK, tree=tree, cpu=cpu, clang=clang,
                image=digest(data / "default.xex"), patch=digest(data / "default.xexp"),
                assets=inventory(data), emitted=inventory(generated, True),
                math="legacy-log2-dot-v1", transport="direct6-v1")


def package(root, platform):
    # Include additional native plugins/DLLs to catch stray or stale runtimes.
    names = set(NAMES[platform])
    names.update(p.name for p in root.iterdir()
                 if p.is_file() and (p.suffix.lower() in (".dll", ".so") or ".so." in p.name))
    files = {name: digest(root / name) for name in sorted(names)}
    for folder in ("settings", "localization"):
        subdir = root / folder
        if not subdir.is_dir() or subdir.is_symlink():
            raise ValueError(f"missing packaged {folder}")
        files[folder] = inventory(subdir)
    return files


def verify(path):
    doc = json.loads(path.read_text(encoding="utf-8"))
    data = doc["contract"]
    if (doc["platform"] != HOST or data["schema"] != 1 or data["sdk"] != SDK or
            data["transport"] != "direct6-v1" or data["update"] != "0.0.2.1" or
            data["title"] != "4541084C" or data["media"] != "7E3E9BEA" or
            data["cpu"] not in ("x86-64-v2", "x86-64-v3") or data["math"] != "legacy-log2-dot-v1" or
            type(data["clang"]) is not int or data["clang"] < 19 or
            not re.fullmatch("[0-9a-f]{40}", data["tree"]) or
            not all(re.fullmatch("[0-9a-f]{64}", data[k]) for k in ("image", "patch", "assets", "emitted"))):
        raise ValueError("unsupported contract")
    if doc["files"] != package(path.parent, HOST):
        raise ValueError("installed package changed")
    if doc["id"] != key(data):
        raise ValueError("bad pair ID")
    # Verify live content before admitting a pair. This has a startup cost
    # and deliberately does no further disk scans during gameplay.
    assets = Path(doc["assets"])
    if (digest(assets / "default.xex") != data["image"] or
            digest(assets / "default.xexp") != data["patch"] or inventory(assets) != data["assets"]):
        raise ValueError("installed content changed")
    return doc["id"]


def select(root, version):
    if not re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{0,62}", version):
        raise ValueError("invalid version directory")
    folder = root / version
    if folder.is_symlink() or folder.resolve().parent != root.resolve():
        raise ValueError("select a real direct child")
    pair = verify(folder / NAME)
    # Select only a verified child. Never copy or replace a player's profile.
    with tempfile.NamedTemporaryFile("w", dir=root, delete=False) as temp:
        temp.write(version + "\n")
        temp.flush()
        os.fsync(temp.fileno())
    try:
        os.replace(temp.name, root / "active.txt")
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return pair


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    seal = sub.add_parser("seal")
    seal.add_argument("folder", type=Path)
    seal.add_argument("--repo", required=True, type=Path)
    seal.add_argument("--clang", required=True, type=int)
    sub.add_parser("verify").add_argument("folder", type=Path)
    choose = sub.add_parser("select")
    choose.add_argument("folder", type=Path)
    choose.add_argument("version")
    a = p.parse_args()
    file = a.folder / NAME
    if a.action == "seal":
        if a.clang < 19:
            p.error("clang 19 or newer required")
        data = contract(a.repo, a.folder, a.clang)
        record = dict(contract=data, id=key(data), platform=HOST, files=package(a.folder, HOST),
                      assets=str((a.repo / "aot/assets").resolve()))
        with file.open("x", encoding="utf-8") as out:
            json.dump(record, out, sort_keys=True, indent=2)
    if a.action == "select":
        print(select(a.folder, a.version))
    else:
        print(verify(file))
