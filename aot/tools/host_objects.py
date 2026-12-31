"""Build the real game host objects using a trusted CMake compilation database.

No generated inputs are manufactured. On an empty title checkout main.cpp
will fail at the generated include. Aggregate only the successful objects.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
from pathlib import Path
import shlex
import subprocess as sp

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("build", type=Path)
p.add_argument("dest", type=Path)
p.add_argument("-j", "--jobs", type=int, default=2)
p.add_argument("--without-title", action="store_true", help="expect exactly the missing init header")
p.add_argument("--audit", type=Path, help="directory with the pinned SDK .so and .a libraries")
args = p.parse_args()
if args.audit and not args.without_title:
    p.error("--audit is specific to the titleless Linux build")
out = args.dest.resolve()
out.mkdir(parents=True, exist_ok=True)
root = Path(__file__).resolve().parents[1] / "src"
db = json.loads((args.build / "compile_commands.json").read_text())
entries = [r for r in db if Path(r["file"]).is_relative_to(root)
           and "CMakeFiles/armyoftworecomp.dir/" in r["command"]]
if not entries or not any(Path(e["file"]).name == "main.cpp" for e in entries):
    p.error("missing game target in compile_commands.json")


def compile_one(entry):
    source = Path(entry["file"])
    obj = out / (str(source.relative_to(root)).replace("/", "_") + ".o")
    command = shlex.split(entry["command"])
    command[command.index("-o") + 1] = str(obj)
    status = sp.run(command, cwd=entry["directory"], stdout=sp.PIPE, stderr=sp.STDOUT, text=True)
    obj.with_suffix(".txt").write_text(status.stdout)
    print(source.name, status.returncode, flush=True)
    return (source.name, None if status.returncode else obj, status.stdout)


with ThreadPoolExecutor(args.jobs) as pool:
    results = list(pool.map(compile_one, entries))
files = [obj for _, obj, _ in results if obj]
failed = {name: msg for name, obj, msg in results if not obj}
print(f"Compiled {len(files)}/{len(results)}. Failed", sorted(failed))
main = next(e for e in entries if Path(e["file"]).name == "main.cpp")
if args.without_title:
    # Parse real setup and shutdown code and retain the actual cvar
    # definitions. The generated-image constructor lives in main.cpp.
    app = out / "app.o"
    command = shlex.split(main["command"])
    command[command.index("-o") + 1] = str(app)
    i = command.index(main["file"])
    command[i:i+1] = ["-x", "c++", "-Wno-pragma-once-outside-header", str(root / "armyoftworecomp_app.h")]
    sp.run(command, cwd=main["directory"], check=True)
    files.append(app)
if files:
    partial = out / "host.o"
    sp.run(["ld", "-r", "-o", partial, *files], check=True)
    with (out / "undefined.txt").open("w") as log:
        sp.run(["nm", "-uC", partial], check=True, stdout=log)
if args.without_title:
    if list(failed) != ["main.cpp"] or "'armyoftworecomp_init.h' file not found" not in failed["main.cpp"]:
        raise SystemExit("Unexpected result. Inspect the corresponding compiler logs.")
elif failed:
    raise SystemExit(1)

if args.audit:
    lib = args.audit.resolve()
    # Ask the normal executable linker to report what is still missing.
    # This command must fail. Do not ignore or supply any guest symbol.
    command = [shlex.split(main["command"])[0], "-mcmodel=large", "-Wl,--no-relax",
               "-o", out / "audit-only", partial, "-pthread", lib / "librexruntime.so",
               "-lcrypto", "-ldl", lib / "libspdlog.a", lib / "libfmt.a", lib / "libSDL3.a", "-lm"]
    test = sp.run(command, text=True, capture_output=True, env=dict(os.environ, LC_ALL="C"))
    (out / "link.txt").write_text(test.stderr)
    symbols = set(re.findall(r"undefined reference to .([^']+)'", test.stderr))
    host = {s for s in symbols if s != "main" and not re.fullmatch(r"(?:__imp__)?sub_[0-9A-Fa-f]+", s)}
    if not test.returncode or host or "main" not in symbols or len(symbols) < 2:
        print("Additional unresolved symbols", sorted(host))
        raise SystemExit("Unexpected linker result. Inspect link.txt (GNU ld required).")
    print(f"Expected link failure: main and {len(symbols)-1} guest references. Review link.txt.")
