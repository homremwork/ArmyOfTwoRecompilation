"""Offline build driver for an existing variant-b checkout and local SDK sources."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess as sp
import sys

AOT = Path(__file__).resolve().parents[1]
OVERLAY = AOT.parent / "sdk_changes/files"
PIN = "1406e1b7b424365d487184db734ac468b5d6d1b3"
WINDOWS = sys.platform == "win32"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def git(root, *args):
    return sp.check_output(["git", "-C", root, *args], env=dict(
        os.environ, GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")).decode("utf-8")


def source_tree():
    root = AOT.parent
    require(not git(root, "status", "--porcelain", "--untracked-files=normal"),
            "Use a clean project checkout for a game build.")
    return git(root, "rev-parse", "HEAD^{tree}").strip()


def verify_tree(root, expected, allowed=()):
    require(root.is_dir() and (root / ".git").exists(), f"Missing checkout at {root}")
    require(Path(git(root, "rev-parse", "--show-toplevel").strip()).resolve() == root
            and git(root, "rev-parse", "HEAD").strip() == expected,
            f"Wrong revision in {root}, expected {expected}")
    require(not git(root, "diff", "--cached", "--name-only", "-z", "HEAD"),
            f"Staged changes in {root}")
    changed = git(root, "diff", "--name-only", "--ignore-submodules=none", "-z", "HEAD")
    extra = git(root, "ls-files", "--others", "--exclude-standard", "-z")
    unexpected = set((changed + extra).split("\0")) - {""} - set(allowed)
    require(not unexpected, f"Unexpected changes in {root}: {sorted(unexpected)[:5]}")
    for record in git(root, "ls-tree", "-r", "-z", "HEAD").split("\0"):
        if record.startswith("160000 commit "):
            meta, name = record.split("\t", 1)
            # ReXGlue builds SIMDe headers only. A missing test fixture is fine.
            if (root.name == "simde" and name == "test/munit"
                    and meta.split()[2] == "da8f73412998e4f1adf1100dc187533a51af77fd"
                    and (not (root / name).exists() or not any((root / name).iterdir()))):
                continue
            verify_tree(root / name, meta.split()[2])


def check_sdk(root, prepare, mingw=False):
    files = {p.relative_to(OVERLAY).as_posix(): p for p in OVERLAY.rglob("*") if p.is_file()}
    tracked = set(git(OVERLAY, "ls-files", "-z", "--", ".").split("\0")) - {""}
    require(set(files) == tracked and "src/codegen/builders/context.cpp" in files
            and "src/loop6.h" in files and not git(OVERLAY, "diff", "--name-only", "HEAD", "--", "."),
            "Use the complete committed SDK overlay without additional files")
    extra = {}
    if mingw:
        from windows_cross import patched_files
        extra = patched_files(root, files)
    verify_tree(root, PIN, () if prepare else set(files) | set(extra))
    for name in set(files) | set(extra):
        dest = root / name
        require(not (name in files and files[name].is_symlink()) and dest.resolve() == dest,
                f"Refusing a symlink in the overlay path {name}")
    if prepare:
        require(not git(root, "ls-files", "--others", "--ignored", "--exclude-standard", "-z"),
                "Prepare a pristine SDK without ignored build products")
        for name, src in files.items():
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
        for name, data in extra.items():
            (root / name).write_bytes(data)
    for name, data in extra.items():
        require((root / name).read_bytes() == data, f"Windows cross-build patch mismatch at {name}")
    hashes = {}
    for name, src in sorted(files.items()):
        dest = root / name
        data = src.read_bytes()
        require(dest.is_file() and dest.read_bytes() == extra.get(name, data), f"Overlay mismatch at {name}")
        hashes[name] = hashlib.sha256(data).hexdigest()
    print(f"Verified SDK {PIN}, recursive gitlinks and {len(files)} overlay files", flush=True)
    return hashes


def write_if_changed(path, text):
    data = text.encode("utf-8")
    if not path.exists() or path.read_bytes() != data:
        path.write_bytes(data)


def stage_resources(out):
    # An out-of-tree executable cannot find the repository's settings.
    # Only use known tracked resources. Never sweep up local profiles.
    for folder in ("settings", "localization"):
        require(not (out / folder).exists(), f"Unexpected resource folder {out / folder}")
    files = git(AOT, "ls-files", "-z", "--", "settings", "localization").split("\0")
    require("settings/mapping.toml" in files, "Missing keyboard defaults")
    for name in filter(None, files):
        require(not (AOT / name).is_symlink(), f"Unexpected resource link {name}")
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(AOT / name, out / name)


def manifest(out):
    # Mirror the USA build's isolation, retaining the original EU manifest.
    target = out / "armyoftworecomp_manifest.toml"
    src = (AOT / target.name).read_text(encoding="utf-8")
    for item in ["assets", "assets/default.xex", "default_functions.toml", "midasm_hooks.toml"]:
        key = f'"{item}"'
        require(src.count(key) == 1, f"Unexpected manifest format for {item}")
        src = src.replace(key, json.dumps((AOT / item).as_posix(), ensure_ascii=False))
    write_if_changed(target, src)


def audit(args, after_codegen):
    """Audit the CMake output as well as requested flags."""
    compilers = list(args.out.glob("CMakeFiles/*/CMakeCXXCompiler.cmake"))
    require(len(compilers) == 1, "Ambiguous CMake compiler version. Choose a fresh --out.")
    meta = compilers[0].read_text(encoding="utf-8")
    version = re.search(r'set\(CMAKE_CXX_COMPILER_VERSION "([\d.]+)"\)', meta)
    require('set(CMAKE_CXX_COMPILER_ID "Clang")' in meta and version
            and int(version[1].split(".")[0]) >= 19, "Use Clang 19+ for this build pair")
    counts = {"host": 0, "sdk": 0, "generated": 0}
    sources = {"host": AOT / "src", "sdk": args.sdk / "src",
               "generated": args.out / "generated/default"}
    for row in json.loads((args.out / "compile_commands.json").read_text(encoding="utf-8")):
        path = Path(row["file"])
        if path.suffix not in (".cpp", ".cc", ".cxx"):
            continue
        group = next((name for name, folder in sources.items() if path.is_relative_to(folder)), None)
        if not group:
            continue
        counts[group] += 1
        options = row["command"].split()
        require(not any(s.startswith(("-march=native", "-flto", "-fprofile", "-Ofast",
                                      "-ffast-math", "-ffp-contract=fast", "/fp:fast"))
                        for s in options), f"Unsafe build flags in {path}")
        expected = {"-ffp-contract=off", "-fno-fast-math"}
        if args.debug_host and group == "host" and "CMakeFiles/armyoftworecomp.dir/" in row["command"]:
            expected.update(("-Og", "-g"))
        if group != "sdk":
            expected.add("-march=" + args.arch)
        require(expected.issubset(options), f"Missing {expected.difference(options)} in {path}")
    require(counts["host"] and counts["sdk"] and (counts["generated"] or not after_codegen),
            f"Missing expected compile commands {counts}")
    print(f"Clang {version[1]} checked compile options {counts}", flush=True)
    write_if_changed(args.out / "build-clang.txt", version[1] + "\n")


def configure(args, overlay, after_codegen=False):
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    flags = "-O2 -DNDEBUG -gline-tables-only -fno-fast-math -ffp-contract=off"
    if WINDOWS or args.llvm_mingw:
        flags += " -gcodeview"
    config = {
        "CMAKE_BUILD_TYPE": "Release",
        "CMAKE_CXX_COMPILER": os.environ.get("CXX", "clang++"),
        "CMAKE_CXX_FLAGS_RELEASE": flags,
        "CMAKE_INTERPROCEDURAL_OPTIMIZATION": "OFF",
        "CMAKE_EXPORT_COMPILE_COMMANDS": "ON",
        "AO2_HEADLESS": "ON" if args.action == "headless" else "OFF",
    }
    if args.direct6_python:
        # Do not resolve the symlink to the venv interpreter's base Python.
        config["AO2_DIRECT6_PYTHON:FILEPATH"] = args.direct6_python.absolute().as_posix()
    if overlay:
        config.update({
            "CMAKE_C_COMPILER": os.environ.get("CC", "clang"),
            "CMAKE_C_FLAGS_RELEASE": flags,
            "FETCHCONTENT_FULLY_DISCONNECTED": "ON",
            "REXSDK_DIR": args.sdk.as_posix(), "REXGLUE_BUILD_TESTS": "OFF",
            "REXGLUE_LTO": "OFF", "REXGLUE_ENABLE_TRACY": "OFF",
            "REXGLUE_ENABLE_FIDELITYFX": "OFF", "REXGLUE_RECOMP_DEBUG_INFO": "line-tables-only",
            "AO2_CPU_ARCH": args.arch, "AO2_PGO_PROFILE:FILEPATH": "", "AO2_USA": "OFF",
            "AO2_LINUX_VULKAN": "OFF" if WINDOWS else "ON",
            "AO2_LEGACY_LOG2F": "OFF" if WINDOWS else "ON",
            "AO2_CODEGEN_DIR": (out / "generated/default").as_posix(),
            "AO2_CODEGEN_MANIFEST": (out / "armyoftworecomp_manifest.toml").as_posix(),
        })
        if args.debug_host:
            config["AO2_DEBUG_HOST"] = "ON"
        if args.llvm_mingw:
            config.pop("CMAKE_C_COMPILER")
            config.pop("CMAKE_CXX_COMPILER")
            config.update(CMAKE_TOOLCHAIN_FILE=(AOT / "cmake/llvm-mingw.cmake").as_posix(),
                          AO2_LLVM_MINGW=args.llvm_mingw.as_posix(),
                          AO2_LEGACY_LOG2F="OFF", AO2_LINUX_VULKAN="OFF",
                          AO2_STEAMWORKS_SDK=(out / "no-steam").as_posix())
        elif WINDOWS:
            config.update(CMAKE_EXE_LINKER_FLAGS_RELEASE="-Wl,/debug:full,/opt:ref,/opt:icf",
                          CMAKE_SHARED_LINKER_FLAGS_RELEASE="-Wl,/debug:full,/opt:ref,/opt:icf",
                          AO2_STEAMWORKS_SDK=(out / "no-steam").as_posix())
        else:
            config["SDL_X11_XTEST"] = "OFF"
    receipt = out / "research-build.json"
    record = dict(sdk=PIN if overlay else None, flags=config, overlay=overlay)
    if args.llvm_mingw:
        from windows_cross import EDITS
        record["mingw"] = {name: hashlib.sha256((args.sdk / name).read_bytes()).hexdigest()
                           for name in EDITS}
    text = json.dumps(record, sort_keys=True, indent=2) + "\n"
    if (out / "CMakeCache.txt").exists():
        require(receipt.is_file() and receipt.read_text(encoding="utf-8") == text,
                "Build configuration changed. Choose a fresh --out.")
    if overlay and not after_codegen and not args.llvm_mingw:
        manifest(out)
    write_if_changed(receipt, text)
    sp.run(["cmake", "-G", "Ninja", "-S", AOT, "-B", out,
            *(f"-D{k}={v}" for k, v in config.items())], check=True)
    if overlay:
        audit(args, after_codegen)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["headless", "sdk", "probes", "game"])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sdk", type=Path)
    parser.add_argument("--llvm-mingw", type=Path, help="Linux-hosted LLVM-MinGW UCRT root for Windows x64")
    parser.add_argument("--linux-build", type=Path, help="sealed native Linux package with private generated sources")
    parser.add_argument("--prepare", action="store_true", help="apply the overlay once on a clean SDK")
    parser.add_argument("--configure-only", action="store_true")
    parser.add_argument("--arch", choices=["x86-64-v2", "x86-64-v3"], default="x86-64-v3")
    parser.add_argument("--debug-host", action="store_true", help="use -Og -g on application host units")
    parser.add_argument("--direct6-python", type=Path,
                        help="include optional direct6 CTests with this Python environment")
    parser.add_argument("-j", "--jobs", type=int, default=2)
    args = parser.parse_args()
    require(sys.platform in ("linux", "win32") and platform.machine().lower() in ("amd64", "x86_64"),
            "Requires native Linux or Windows x86-64")
    require(args.jobs > 0, "Use a positive job count")
    require(not args.debug_host or args.action != "headless", "Host debugging requires the SDK")
    cross = args.llvm_mingw is not None
    require(bool(args.linux_build) == (cross and args.action == "game"),
            "--linux-build is required only when cross-building the Windows game")
    if cross:
        require(sys.platform == "linux" and args.action != "headless",
                "Use --llvm-mingw on Linux with sdk, probes or game")
        import windows_cross
        args.llvm_mingw = args.llvm_mingw.resolve()
        windows_cross.setup(args.llvm_mingw)
    if args.direct6_python:
        require(args.action == "headless" and args.direct6_python.is_file(),
                "Provide the Python executable for headless mode only.")
    require(not WINDOWS or args.action in ("sdk", "game"), "Headless and probes target Linux")
    out = args.out = args.out.resolve()
    require(not out.exists() or out.is_dir() and (
        not any(out.iterdir()) or (out / "research-build.json").is_file()),
        "Use an empty --out or a previous research build directory.")
    require(not out.is_relative_to(AOT / "assets") and not out.is_relative_to(OVERLAY),
            "Keep build products separate from game data and overlay files.")
    generated = out / "generated/default"
    if args.action != "headless":
        require(not generated.exists() or not any(generated.iterdir()),
                "Existing generated tree. Choose a fresh --out for this build.")
    if args.action == "game":
        for name in ("default.xex", "default.xexp"):
            image = AOT / "assets" / name
            require(image.is_file() and image.stat().st_size, f"Missing EU TU2 input {image}")
        content = AOT / "assets/AO2Game"
        require(content.is_dir() and any(content.iterdir()), "Missing EU game content")
        require(not out.is_relative_to(AOT.parent), "Keep game builds outside the project.")
        tree = source_tree()
    overlay = {}
    if args.action != "headless":
        require(args.sdk, "Supply --sdk with a pinned local SDK checkout")
        args.sdk = args.sdk.resolve()
        require(not out.is_relative_to(args.sdk), "Keep --out outside the SDK.")
        if args.prepare:
            require(not out.exists() or not any(out.iterdir()), "Prepare with an empty --out.")
        overlay = check_sdk(args.sdk, args.prepare, cross)
    else:
        require(not args.prepare and not args.sdk, "Headless mode takes no SDK")
    configure(args, overlay)
    if args.configure_only:
        return
    build = ["cmake", "--build", out, "--parallel", str(args.jobs)]
    if not overlay:
        sp.run(build, check=True)
        sp.run(["ctest", "--test-dir", out, "--output-on-failure"], check=True)
        return
    targets = ["rexglue", "rexruntime", "rexgpu-xenos"]
    if cross:
        targets = ["rexruntime", "ao2_lobby_server"]
        if args.action == "probes":
            targets += ["ao2_unicode_probe", "ao2_profile_probe", "ao2_sdk_seh_probe",
                        "xenos_hlsl_test", "texture_loader_test"]
    elif args.action == "probes":
        targets += ["ao2_session_probe", "ao2_input_probe", "ao2_unicode_probe",
                    "ao2_vulkan_factory", "ao2_host_controls_test"]
    sp.run([*build, "--target", *targets], check=True)
    if cross:
        sdk_bin = args.sdk / "out/win-amd64"
        for name in ("rexruntime.dll", "rexruntime.pdb"):
            shutil.copy2(sdk_bin / name, out / name)
        windows_cross.stage_pe(args.llvm_mingw, out, [name + ".exe" for name in targets[1:]])
    if args.action == "game":
        if cross:
            emitted = windows_cross.snapshot(args.linux_build.resolve(), out, AOT.parent, args.arch)
            log = out / "native-codegen.log"
        else:
            log = out / "codegen.log"
            with log.open("wb") as stream:
                sp.run([*build, "--target", "armyoftworecomp_codegen"],
                       stdout=stream, stderr=sp.STDOUT, check=True)
        proof = b"XEX patch applied successfully: base version: 0.0.0.1, new version: 0.0.2.1"
        require(proof in log.read_bytes(), f"TU2 not confirmed. Inspect {log}")
        for name in ("armyoftworecomp_init.h", "sources.cmake"):
            require((generated / name).is_file(), f"Generator did not emit {name}")
        configure(args, overlay, after_codegen=True)  # Read the new sources.cmake.
        sp.run([*build, "--target", "armyoftworecomp"], check=True)
        if cross:
            windows_cross.stage_pe(args.llvm_mingw, out, ["armyoftworecomp.exe"])
            require(windows_cross.manifest.generated_hash(generated) == emitted,
                    "Windows generated inventory changed while compiling")
        elif not WINDOWS:
            for name in ("librexruntime.so", "librexgpu-xenos.so"):
                shutil.copy2(args.sdk / "out/linux-amd64" / name, out / name)
            dynamic = sp.check_output(["readelf", "-d", out / "armyoftworecomp"])
            require(any((b"(RUNPATH)" in line or b"(RPATH)" in line) and b"[$ORIGIN]" in line
                        for line in dynamic.splitlines()), "Expected $ORIGIN loader path")
        stage_resources(out)
        require(source_tree() == tree and check_sdk(args.sdk, False, cross) == overlay,
                "Source changed during build. Choose a fresh --out.")
        write_if_changed(out / "game-source-tree.txt", tree + "\n")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, sp.CalledProcessError) as error:
        sys.exit(str(error))
