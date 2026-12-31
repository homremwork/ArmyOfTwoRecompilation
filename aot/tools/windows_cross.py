"""Linux build-host utilities for the pinned Windows x64 LLVM-MinGW route."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess as sp

from direct6 import manifest
from direct6.package_windows import pe64

# Keep these transformations independent of the shared 39-file overlay.
# Match exactly one hunk against the pinned source before writing anything.
EDITS = {
    # MinGW uses __uuidof as a macro, while _uuidof is a Clang extension.
    "src/ui/d3d12/d3d12_provider.cpp": [
        ("_uuidof(ID3D12Device), nullptr", "__uuidof(ID3D12Device), nullptr"),
        ("_uuidof(ID3D12Device),\n", "__uuidof(ID3D12Device),\n"),
    ],
    "src/input/xinput/xinput_input_driver.cpp": [
        (f"_ = {fn};", f"_ = reinterpret_cast<void*>({fn});")
        for fn in ("xigc", "xigs", "xigsEx", "xigk", "xiss", "xie")
    ],
    "include/rex/chrono/chrono.h": [
        ("#ifdef __APPLE__\n// Apple libc++ does not expose clock_time_conversion or clock_cast.",
         "#if defined(__APPLE__) || (defined(__MINGW32__) && defined(_LIBCPP_VERSION))\n"
         "// Apple and MinGW libc++ do not expose clock_time_conversion or clock_cast."),
    ],
}


def patched_files(root, overlay):
    result = {}
    for name, changes in EDITS.items():
        data = (overlay[name].read_bytes() if name in overlay else
                sp.check_output(["git", "-C", root, "show", "HEAD:" + name]))
        for old, new in changes:
            if data.count(old.encode()) != 1:
                raise ValueError(f"unexpected SDK source for MinGW transformation: {name}")
            data = data.replace(old.encode(), new.encode())
        result[name] = data
    return result


def setup(root):
    """Keep autoconfiguration, includes and archives inside the target ABI."""
    for name in ("CPATH", "CPLUS_INCLUDE_PATH", "C_INCLUDE_PATH", "LIBRARY_PATH",
                 "COMPILER_PATH", "GCC_EXEC_PREFIX", "CMAKE_PREFIX_PATH", "PKG_CONFIG_PATH",
                 "CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS", "RC", "AR", "RANLIB",
                 "CC", "CXX", "CMAKE_TOOLCHAIN_FILE", "CMAKE_CROSSCOMPILING_EMULATOR"):
        os.environ.pop(name, None)
    os.environ["PKG_CONFIG_LIBDIR"] = str(root / "x86_64-w64-mingw32/lib/pkgconfig")
    os.environ["PATH"] = str(root / "bin") + os.pathsep + os.environ["PATH"]
    for tool in ("x86_64-w64-mingw32-clang", "x86_64-w64-mingw32-clang++",
                 "x86_64-w64-mingw32-windres", "llvm-ar", "llvm-ranlib", "llvm-readobj"):
        if not (root / "bin" / tool).is_file():
            raise ValueError(f"incomplete LLVM-MinGW toolchain, missing {tool}")
    compiler = root / "bin/x86_64-w64-mingw32-clang++"
    if not sp.check_output([compiler, "-dumpmachine"], text=True).strip().startswith("x86_64-w64-windows-gnu"):
        raise ValueError("use the x86-64 LLVM-MinGW compiler wrapper")
    sp.run([compiler, "-x", "c++", "-std=c++23", "-fsyntax-only", "-"], text=True, check=True,
           input="#include <_mingw.h>\n#ifndef _UCRT\n#error UCRT required\n#endif\n")


def snapshot(linux, out, repo, arch):
    """Reuse the exact emitted C++ from a local, sealed native build.

    CMake sources.cmake uses CMAKE_CURRENT_LIST_DIR. Never run a Windows
    generator, synthesize guest objects, or copy a native object or cache.
    """
    record = linux / manifest.NAME
    pair = manifest.verify(record, "linux")
    doc = json.loads(record.read_text(encoding="utf-8"))
    major = int((out / "build-clang.txt").read_text().split(".")[0])
    expected = manifest.contract(repo, linux, major, "linux")
    if (expected != doc["contract"] or expected["cpu"] != arch or
            Path(doc["assets"]).resolve() != (repo / "aot/assets").resolve()):
        raise ValueError("native build, current checkout, assets or CPU baseline changed")
    source = linux / "generated/default"
    target = out / "generated/default"
    if not (source / "sources.cmake").is_file() or source.is_symlink():
        raise ValueError("missing native generation manifest")
    if target.exists():
        raise ValueError("select an output without previous generated files")
    # Retain exactly the generated source inputs and CMake fragments.
    # A relative tree may contain subdirectories.
    seh = []
    for file in source.rglob("*"):
        if file.is_symlink():
            raise ValueError("linked generated input")
        if file.is_file() and file.suffix in (".h", ".hpp", ".inc", ".cpp", ".cmake", ".inl"):
            copy = target / file.relative_to(source)
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, copy)
            if file.suffix == ".cpp" and re.search(rb"\b(SEH_TRY|__try)\b", copy.read_bytes()):
                name = file.relative_to(source).as_posix()
                if not re.fullmatch(r"[a-zA-Z0-9_./-]+", name):
                    raise ValueError(f"unsupported SEH source name {name}")
                seh.append(name)
    if manifest.generated_hash(target) != expected["emitted"]:
        raise ValueError("copied Windows source inventory differs")
    (out / "async-seh.txt").write_text("".join(name + "\n" for name in sorted(seh)))
    print(f"Found {len(seh)} Windows translation units requiring asynchronous SEH")
    shutil.copyfile(linux / "codegen.log", out / "native-codegen.log")
    (out / "native-pair-id.txt").write_text(pair + "\n")
    return expected["emitted"]


def stage_pe(root, folder, executables):
    """Check AMD64 images and the import/export closure of private DLLs."""
    queue = [folder / name for name in (*executables, "rexruntime.dll")]
    seen = set()
    toolbin = root / "x86_64-w64-mingw32/bin"
    libraries = {p.name.lower(): p for p in toolbin.glob("*.dll")}
    needed = {}
    reader = root / "bin/llvm-readobj"
    while queue:
        file = queue.pop()
        if file.name.lower() in seen:
            continue
        seen.add(file.name.lower())
        pe64(file)
        text = sp.check_output([reader, "--coff-imports", file], text=True)
        imports = {}
        for block in re.findall(r"^Import \{\n(.*?)^\}", text, re.S | re.M):
            name = re.search(r"^  Name: (\S+\.dll)$", block, re.I | re.M)
            if not name:
                raise ValueError(f"unrecognized import in {file.name}")
            imports[name[1].lower()] = set(re.findall(r"^  Symbol: (\S+) \(", block, re.M))
        if not imports:
            raise ValueError(f"no import table for {file.name}")
        if file.suffix == ".exe" and file.name != "ao2_lobby_server.exe" and "rexruntime.dll" not in imports:
            raise ValueError(f"{file.name} does not import the private rexruntime.dll")
        if file.name == "armyoftworecomp.exe" and not any("log2f" in syms for syms in imports.values()):
            raise ValueError("the Windows game is missing the deterministic log2f hook import")
        if file.name == "ao2_sdk_seh_probe.exe" and not any(
                "seh_filter" in s for s in imports["rexruntime.dll"]):
            raise ValueError("the SDK probe lost its exception handler")
        for name, symbols in imports.items():
            lib = libraries.get(name)
            if lib:
                dst = folder / lib.name
                if not dst.exists() and not dst.is_symlink():
                    shutil.copyfile(lib, dst)
                if dst.is_symlink() or sha256(dst.read_bytes()).digest() != sha256(lib.read_bytes()).digest():
                    raise ValueError(f"mismatched LLVM-MinGW dependency {dst.name}")
                queue.append(dst)
            elif name == "rexruntime.dll":
                dst = folder / name
            elif name.startswith(("lib", "rex")):
                raise ValueError(f"missing private dependency {name}")
            else:
                continue  # System DLLs require validation on the Windows machine.
            needed.setdefault(dst, set()).update(symbols)
        print(f"Windows AMD64 {file.name} imports {', '.join(sorted(imports))}")
    for dll, symbols in needed.items():
        text = sp.check_output([reader, "--coff-exports", dll], text=True)
        exports = set(re.findall(r"^  Name: (\S+)$", text, re.M))
        if not symbols or not symbols <= exports:
            raise ValueError(f"unresolved imports from {dll.name}: {sorted(symbols - exports)[:3]}")
        print(f"Resolved {len(symbols)} private imports from {dll.name}")
