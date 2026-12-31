"""Compile the titleless Windows host on Linux with LLVM-MinGW and Ninja.

Point --build at a trusted LLVM-MinGW game build with compile_commands.json
and --out at a separate scratch directory with no files to preserve.
The default serial compile uses the actual CMake commands.
--smoke-o0 speeds up the game .cpp files only.
--pch additionally forces rex/ppc.h and rex/cvar.h before each game unit
(and windows.h where included without winsock2.h). This can mask missing
includes or change macro order. Repeat without either option for release
coverage. The two SDK entry units, app header and icon always use stock flags.

--audit also needs the SDK DLL import library and static dependencies. It
runs the real Clang/LLD link command without pre/post-build steps, replacing
missing main.cpp with the actual app header compiled as its own TU. It keeps
all sections and collects every undefined reference. ONLY the missing
app creator and generated sub_* symbols are expected. No game is produced.
--audit-only reuses trusted existing objects without freshness checks. Its
result applies to those specific objects, not a clean build or runtime.
"""
import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess as sp
import tempfile

SRC = Path(__file__).resolve().parents[1] / "src"
MISSING = "'armyoftworecomp_init.h' file not found"
TARGET = "armyoftworecomp.exe"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def object_name(path):
    if path == SRC / "armyoftworecomp.rc":
        return "icon.res"
    if path.is_relative_to(SRC) and path.suffix == ".cpp":
        return "_".join(path.relative_to(SRC).with_suffix("").parts) + ".obj"
    if path.name in ("windowed_app_main_sdl.cpp", "rex_app.cpp"):
        return path.stem + ".obj"
    raise SystemExit(f"Unexpected game input {path}. Use a titleless configuration.")


def run(command, cwd, log):
    log.with_suffix(".cmd").write_text(shlex.join(command) + "\n")
    result = sp.run(command, cwd=cwd, text=True, stdout=sp.PIPE, stderr=sp.STDOUT)
    log.write_text(result.stdout)
    return result


def compile_all(rows, main, out, args):
    pch = {}
    if args.pch:
        for name in ("ppc", "windows"):
            header = out / (name + ".hpp")
            header.write_text("#include <rex/ppc.h>\n#include <rex/cvar.h>\n" +
                              ("#include <windows.h>\n" if name == "windows" else ""))
            pch[name] = str(out / (name + ".pch"))
            command = shlex.split(main["command"])
            command = command[:command.index("-o")] + (["-O0"] if args.smoke_o0 else [])
            command += ["-x", "c++-header", str(header), "-o", pch[name]]
            log = out / (name + ".log")
            require(not run(command, main["directory"], log).returncode, f"PCH failed. See {log}")

    failed = []
    for index, row in enumerate([*rows, main]):
        source = Path(row["file"])
        app = index == len(rows)
        command = shlex.split(row["command"])
        obj = out / object_name(source)
        if source.suffix == ".rc":
            command[-1] = str(obj)
        else:
            if app:
                obj = out / "app.obj"
                i = command.index(str(source))
                command[i:i+1] = ["-Wno-pragma-once-outside-header", "-x", "c++",
                                  str(SRC / "armyoftworecomp_app.h")]
            elif row is not main and source.is_relative_to(SRC):
                if args.smoke_o0:
                    command.append("-O0")
                if pch:
                    text = source.read_text()
                    win = "#include <windows.h>" in text and "#include <winsock2.h>" not in text
                    command += ["-include-pch", pch["windows" if win else "ppc"]]
            command[command.index("-o") + 1] = str(obj)
        obj.unlink(missing_ok=True)
        result = run(command, row["directory"], obj.with_suffix(".log"))
        if row is main and not app:
            ok = result.returncode != 0 and MISSING in result.stdout
        else:
            ok = result.returncode == 0 and obj.is_file()
        status = "expected missing header" if row is main and not app else "OK"
        print(obj.name, status if ok else "FAILED", flush=True)
        if not ok:
            failed.append(obj.name)
    require(not failed, f"Unexpected compile results {failed}. See {out}/*.log")


def audit(build, out, objects):
    # Extract the linker invocation, never execute a shell, pre-link, or copy step.
    lines = sp.check_output(["ninja", "-C", build, "-t", "commands", TARGET],
                            text=True).splitlines()
    words = shlex.split(lines[-1])
    start = next((i for i, word in enumerate(words) if word.endswith("x86_64-w64-mingw32-clang++")), None)
    require(start is not None, "Missing LLVM-MinGW Ninja link rule")
    command = words[start:words.index("&&", start) if "&&" in words[start:] else None]
    require("-o" in command and command[command.index("-o") + 1] == TARGET and "-municode" in command,
            "Unsupported Ninja link rule")
    require(any(word.endswith("librexruntime.dll.a") for word in command),
            "No SDK import library in link command")
    for word in command:
        if not word.startswith("-") and word.endswith(".a"):
            require((build / word).is_file(), f"Build the Windows SDK libraries first. Missing {word}")
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        seen = set()
        for i, word in enumerate(command):
            if word.endswith((".obj", ".res")):
                key = (build / word).resolve()
                require(key in objects, f"Unrecognized object {word}")
                seen.add(key)
                command[i] = str(objects[key])
            elif word.startswith("-Wl,--out-implib,"):
                command[i] = "-Wl,--out-implib," + str(Path(tmp) / "audit.dll.a")
            elif word.startswith("-Wl,--pdb="):
                command[i] = "-Wl,--pdb=" + str(Path(tmp) / "audit.pdb")
        require(seen == objects.keys(), "Ninja and compile_commands disagree on the object inventory")
        command[command.index("-o") + 1] = str(Path(tmp) / "audit.exe")
        command.append("-Wl,--error-limit=0,--no-demangle,--no-gc-sections")
        result = run(command, build, out / "link.log")
    errors = re.findall(r"^.*?: error: (.+)$", result.stdout, re.M)
    refs = {e.removeprefix("undefined symbol: ") for e in errors if e.startswith("undefined symbol: ")}
    other = [e for e in errors if not e.startswith(("undefined symbol: ", "linker command failed"))]
    guest = {s for s in refs if re.fullmatch(r"(?:__imp__)?sub_[0-9A-Fa-f]{8}", s)}
    creator = "_ZN3rex2ui21GetWindowedAppCreatorEv"
    extra = refs - guest - {creator}
    (out / "undefined.txt").write_text("".join(s + "\n" for s in sorted(refs)))
    print(f"LLD reported {len(guest)} guest symbols, {int(creator in refs)} app creator, "
          f"{len(extra)} additional undefined symbols and {len(other)} other errors")
    require(result.returncode and guest and creator in refs and not extra and not other,
            f"Unexpected linker result. Inspect {out}/link.log")
    print("Expected link failure only. No executable built.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--pch", action="store_true")
    parser.add_argument("--smoke-o0", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--audit", action="store_true")
    mode.add_argument("--audit-only", action="store_true")
    args = parser.parse_args()
    require(not (args.audit_only and (args.pch or args.smoke_o0)), "No compile flags with --audit-only")
    build, out = args.build.resolve(), args.out.resolve()
    require(build != out and not out.is_relative_to(SRC), "Choose a separate scratch directory")
    out.mkdir(parents=True, exist_ok=True)
    rows = [r for r in json.loads((build / "compile_commands.json").read_text())
            if "CMakeFiles/armyoftworecomp.dir/" in r["command"]]
    mains = [r for r in rows if Path(r["file"]) == SRC / "main.cpp"]
    require(len(mains) == 1 and "x86_64-w64-mingw32-clang++" in mains[0]["command"],
            "Expected LLVM-MinGW game target")
    entry = mains[0]
    objects = {(Path(r["directory"]) / r["output"]).resolve():
               out / ("app.obj" if r is entry else object_name(Path(r["file"]))) for r in rows}
    require(len(set(objects.values())) == len(rows), "Object name collision")
    if not args.audit_only:
        compile_all(rows, entry, out, args)
    require(MISSING in (out / "main.log").read_text(), "Missing main.cpp diagnostic")
    for obj in objects.values():
        require(obj.is_file(), f"Missing {obj}")
    print(f"{len(objects)} compiled inputs including app header, SDK entry units and icon")
    if args.audit or args.audit_only:
        audit(build, out, objects)


if __name__ == "__main__":
    main()
