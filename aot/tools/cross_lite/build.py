"""Cross-build isolated Windows x64 host tools using an existing LLVM-MinGW installation."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile

HERE = Path(__file__).resolve().parent
AOT = HERE.parent.parent
SRC = AOT / "src"
UNITS = {
    "lobby": SRC / "lobby_server_main.cpp",
    "ea": SRC / "ea_server.cpp",
    "link": SRC / "coop_link.cpp",
    "control": SRC / "direct6.cpp",
    "math": SRC / "det_log2.cpp",
    "pair": AOT / "headless/pair6.cpp",
    "identity": SRC / "identity.cpp",
    "verify": HERE / "identity_check.cpp",
    "seh": HERE / "seh_check.cpp",
    "page": HERE / "seh_page_read.cpp",
    **{name: HERE.parent / "diagnostics" / (name + ".cpp") for name in ("check", "trial", "bench")},
}
TARGETS = {
    "ao2_lobby_server": (["lobby", "ea"], ["ws2_32", "iphlpapi"]),
    "ao2_pair6": (["pair", "ea", "link", "control", "math"], ["ws2_32", "iphlpapi"]),
    "ao2_identity_check": (["identity", "verify"], ["bcrypt"]),
    "ao2_seh_check": (["seh", "page", "math"], []),
    **{"ao2_diag_" + name: ([name], []) for name in ("check", "trial", "bench")},
}


def inspect(reader, path, libraries):
    text = sp.check_output([reader, "--file-headers", "--coff-imports", path], text=True)
    for token in ("Machine: IMAGE_FILE_MACHINE_AMD64", "Magic: 0x20B",
                  "IMAGE_SUBSYSTEM_WINDOWS_CUI", "IMAGE_DLL_CHARACTERISTICS_DYNAMIC_BASE",
                  "IMAGE_DLL_CHARACTERISTICS_NX_COMPAT"):
        if token not in text:
            raise RuntimeError(f"{path.name}: missing {token}")
    imports = {s.lower() for s in re.findall(r"^  Name: (\S+\.dll)$", text, re.I | re.M)}
    required = {lib + ".dll" for lib in libraries} | {"kernel32.dll"}
    extra = {lib for lib in imports - required if not lib.startswith("api-ms-win-crt-")}
    if not required <= imports or extra:
        raise RuntimeError(f"{path.name}: unexpected DLL dependencies {sorted(imports)}")
    symbols = {
        "ao2_pair6": ("WSAStartup", "bind", "setsockopt", "connect", "send", "recv"),
        "ao2_identity_check": ("BCryptSignHash", "BCryptVerifySignature"),
        "ao2_seh_check": ("RaiseException", "VirtualProtect", "__C_specific_handler", "log2f",
                          "VirtualAlloc", "VirtualFree", "SetErrorMode", "SetUnhandledExceptionFilter"),
    }
    for api in symbols.get(path.stem, ()):
        if f"Symbol: {api} (" not in text:
            raise RuntimeError(f"{path.name}: missing import {api}")
    digest = sha256(path.read_bytes()).hexdigest()
    print(f"{path.name}: AMD64 PE32+ ASLR NX, {len(imports)} system/UCRT imports, {digest}", flush=True)
    return digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, required=True, help="LLVM-MinGW install root")
    parser.add_argument("--out", type=Path, required=True, help="new or empty output directory")
    parser.add_argument("--seh-only", action="store_true", help="build and inspect only ao2_seh_check")
    args = parser.parse_args()
    targets = {"ao2_seh_check": TARGETS["ao2_seh_check"]} if args.seh_only else TARGETS
    needed = {unit for objects, _ in targets.values() for unit in objects}
    folder = args.toolchain.resolve() / "bin"
    compiler = folder / "x86_64-w64-mingw32-clang++"
    reader = folder / "llvm-readobj"
    if not compiler.is_file() or not reader.is_file():
        parser.error("missing x86_64-w64-mingw32-clang++ or llvm-readobj")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        parser.error("use an empty output directory")
    # Keep Linux compiler headers and libraries out of the Windows sysroot.
    env = dict(os.environ, PATH=str(folder) + os.pathsep + os.environ["PATH"])
    for key in ("CPATH", "CPLUS_INCLUDE_PATH", "C_INCLUDE_PATH", "LIBRARY_PATH",
                "COMPILER_PATH", "GCC_EXEC_PREFIX", "LD_LIBRARY_PATH"):
        env.pop(key, None)
    sp.run([compiler, "--version"], env=env, check=True)
    flags = ["-std=c++23", "-march=x86-64-v3", "-O2", "-fno-fast-math", "-ffp-contract=off",
             "-UNDEBUG", "-D_WIN32_WINNT=0x0a00", "-DNOMINMAX", "-DAO2_STANDALONE_SERVER",
             "-DAO2_HEADLESS", "-I" + str(SRC)]
    checksums = []
    with tempfile.TemporaryDirectory(dir=out) as name:
        work = Path(name)
        env["TMPDIR"] = name
        for unit, src in UNITS.items():
            if unit not in needed:
                continue
            extra = ["-fms-extensions", "-fno-builtin-log2f"] if unit == "seh" else []
            sp.run([compiler, *flags, *extra, "-c", src, "-o", work / (unit + ".o")],
                   env=env, check=True)
        for target, (objects, libraries) in targets.items():
            path = work / (target + ".exe")
            link_map = work / "seh.map"
            extra = ["-Xlinker", "-Map=" + str(link_map)] if target == "ao2_seh_check" else []
            sp.run([compiler, "-static", "-Wl,--no-insert-timestamp", "-Wl,-s", *extra, "-o", path,
                    *(work / (obj + ".o") for obj in objects), *("-l" + lib for lib in libraries)],
                   env=env, check=True)
            checksums.append(f"{inspect(reader, path, libraries)}  {path.name}\n")
            if target == "ao2_seh_check":
                from seh_scope import check_scope
                check_scope(path.read_bytes(), link_map.read_text())
        for path in work.glob("*.exe"):
            path.rename(out / path.name)
    (out / "SHA256SUMS").write_text("".join(checksums), encoding="ascii")


if __name__ == "__main__":
    main()
