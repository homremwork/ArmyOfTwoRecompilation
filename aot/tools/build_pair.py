"""Build Linux ELF and Windows PE targets sequentially on one Linux x86-64 host."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys

from direct6 import manifest, package_windows

TOOLS = Path(__file__).resolve().parent
REPO = TOOLS.parents[1]


def layout(out, version, roots):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,62}", version) or version.endswith("."):
        raise ValueError("use a short version like r01")
    paths = [out / sub / version for sub in ("versions", "windows-out", "transfer")]
    for path in paths:
        if path.resolve() != path or any(path.is_relative_to(r) or r.is_relative_to(path) for r in roots):
            raise ValueError(f"use separate private directories without symlinks: {path}")
    return paths


def pair_id(folder, target, arch, clang, debug_host):
    record = folder / manifest.NAME
    if not record.exists():
        return manifest.seal(REPO, folder, clang, target)
    doc = json.loads(record.read_text())
    contract = manifest.contract(REPO, folder, clang, target)
    if (contract != doc["contract"] or contract["cpu"] != arch or contract["debug_host"] != debug_host or
            Path(doc["assets"]) != (REPO / "aot/assets").resolve()):
        raise ValueError(f"stale {target} seal, choose a new version")
    return manifest.verify(record, target)


def check_cache(a):
    from portable_runtime import artifacts, cached
    for name, item in artifacts():
        cached(a.runtime_cache / name, item)


def pack_player(transfer, pair, receipt, a):
    import windows_portable
    windows_portable.game(transfer, pair, receipt, a.version, a.runtime_cache, a.windows_sdk,
                          a.toolchain, a.out / "windows-zips" / (a.version + ".zip"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("smoke", "configure", "probes", "game"))
    parser.add_argument("--toolchain", type=Path, required=True, help="LLVM-MinGW UCRT archive root")
    parser.add_argument("--linux-sdk", type=Path)
    parser.add_argument("--windows-sdk", type=Path)
    parser.add_argument("--out", type=Path, required=True, help="private build root outside the checkouts")
    parser.add_argument("--version", required=True, help="new pair name, e.g. r01")
    parser.add_argument("--arch", choices=("x86-64-v2", "x86-64-v3"), default="x86-64-v3")
    parser.add_argument("--debug-host", action="store_true", help="use -Og -g on the port's host C++ on both PCs")
    parser.add_argument("--runtime-cache", type=Path, help="offline Windows runtime cache for game packaging")
    parser.add_argument("--prepare", action="store_true", help="configure two pristine SDK clones once")
    parser.add_argument("--direct6-python", type=Path, help="venv Python for smoke CTests")
    parser.add_argument("-j", "--jobs", type=int, default=2)
    a = parser.parse_args()
    smoke = a.action == "smoke"
    if sys.platform != "linux" or a.jobs < 1:
        parser.error("use Linux and a positive job count")
    if smoke:
        if a.prepare or a.linux_sdk or a.windows_sdk or a.debug_host or a.runtime_cache or a.arch != "x86-64-v3":
            parser.error("smoke builds standalone tools with fixed flags, omit SDK and architecture options")
    elif not (a.linux_sdk and a.windows_sdk) or a.direct6_python or (a.prepare and a.action != "configure"):
        parser.error("provide both SDKs, use --prepare only with configure and --direct6-python only with smoke")
    os.umask(0o077)
    tc = a.toolchain.resolve()
    roots = [REPO, tc]
    if not smoke:
        roots += [a.linux_sdk.resolve(), a.windows_sdk.resolve()]
        if any(x.is_relative_to(y) or y.is_relative_to(x)
               for i, x in enumerate(roots) for y in roots[:i]):
            parser.error("use independent project, toolchain and SDK directories")
    linux, windows, transfer = layout(a.out.resolve(), a.version, roots)
    if a.action == "game" and transfer.exists():
        parser.error("transfer already exists, choose another version")
    if a.action == "game":
        a.runtime_cache = a.runtime_cache or (a.out / "windows-runtime-cache")
        if (a.out / "windows-zips" / (a.version + ".zip")).exists():
            parser.error("ZIP already exists, choose another version")
        try:
            check_cache(a)
        except ValueError as exc:
            parser.error(f"{exc}. Run portable_runtime.py fetch --cache {a.runtime_cache} on Linux.")
    env = dict(os.environ, CC=str(tc / "bin/clang"), CXX=str(tc / "bin/clang++"))
    triple = sp.check_output([env["CXX"], "-dumpmachine"], text=True).strip()
    if not re.fullmatch(r"x86_64-.*linux-gnu", triple):
        parser.error(f"unexpected native target {triple}")
    cross = tc / "bin/x86_64-w64-mingw32-clang++"
    versions = [sp.check_output([tool, "-dumpversion"], text=True).strip()
                for tool in (env["CXX"], cross)]
    if versions[0] != versions[1] or int(versions[0].split(".")[0]) < 19:
        parser.error(f"use the same Clang 19+ distribution for both targets: {versions}")
    print(f"Native {triple} and Windows x64, Clang {versions[0]}", flush=True)

    def run(script, *args):
        sp.run([sys.executable, "-B", TOOLS / script, *args], env=env, check=True)

    if smoke:
        if any(p.exists() and any(p.iterdir()) for p in (linux, windows)):
            parser.error("use fresh outputs for smoke")
        optional = ["--direct6-python", a.direct6_python] if a.direct6_python else []
        run("test_windows_cross.py")
        run("research_build.py", "headless", "--out", linux, "-j", str(a.jobs), *optional)
        run("cross_lite/build.py", "--toolchain", tc, "--out", windows)
        return
    action = "probes" if a.action == "configure" else a.action
    extra = ["--configure-only"] if a.action == "configure" else []
    if a.debug_host:
        extra.append("--debug-host")
    if a.prepare:
        extra.append("--prepare")
    pairs = []
    for target, sdk, folder in (("linux", a.linux_sdk, linux), ("windows", a.windows_sdk, windows)):
        cross_args = ["--llvm-mingw", tc] if target == "windows" else []
        if cross_args and action == "game":
            cross_args += ["--linux-build", linux]
        if action != "game" or not (folder / manifest.NAME).exists():
            run("research_build.py", action, "--sdk", sdk, "--out", folder, "--arch", a.arch,
                "-j", str(a.jobs), *extra, *cross_args)
        if (folder / "build-clang.txt").read_text().strip() != versions[0]:
            raise ValueError(f"{target} compiler changed, choose a fresh output")
        if action == "game":
            pairs.append(pair_id(folder, target, a.arch, int(versions[0].split(".")[0]), a.debug_host))
        print(f"{target} {a.action} passed in {folder}", flush=True)
    if action == "game":
        if pairs[0] != pairs[1]:
            raise ValueError("pair mismatch, transfer cancelled")
        receipt, installer = package_windows.export(windows, transfer, REPO, pairs[0])
        print(f"Private transfer {transfer}\nPair ID {pairs[0]}\nReceipt SHA-256 {receipt}\n"
              f"Installer SHA-256 {installer}")
        pack_player(transfer, pairs[0], receipt, a)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, sp.CalledProcessError) as error:
        sys.exit(str(error))
