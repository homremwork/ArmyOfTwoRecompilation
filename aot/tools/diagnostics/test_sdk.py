"""Compile the production adapter with game flags and a synthetic cvar fixture."""
import os
import shlex
import json
import subprocess
import sys
import tempfile
from pathlib import Path
import check


def run(build, library):
    build = build.resolve()
    library = library.resolve()
    db = json.loads((build / "compile_commands.json").read_text())
    row, = [e for e in db if Path(e["file"]).name == "coop_diagnostics.cpp"]
    cmd = shlex.split(row["command"])
    del cmd[cmd.index("-o"):cmd.index("-o") + 2]
    cmd.remove("-c")
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        exe = root / "probe"
        subprocess.run(cmd + [str(check.HERE / "sdk_probe.cpp"), str(library),
                              "-pthread", "-Wl,-rpath," + str(library.parent), "-o", str(exe)],
                       cwd=row["directory"], check=True)
        exercise(exe, root)


def exercise(exe, root):
    """Run the same behavioral checks on a native prebuilt probe."""
    for mode in ("play", "trace"):
        args = subprocess.check_output(
            [sys.executable, "-B", check.HERE / "profile_flags.py", mode], text=True).splitlines()
        folder = root / mode
        folder.mkdir()
        env = dict(os.environ, AO2_RUN_ID="synthetic", AO2_LEVEL="test")
        subprocess.run([exe, *args], cwd=folder, check=True, env=env)
        run_dir, = (folder / "diagnostics").iterdir()
        export = run_dir / "effective.toml"
        expected = check.preset(mode)
        assert not list(check.problems(check.load(export), expected))
        expected_bytes = "".join(f"{key} = {json.dumps(value)}\n" for key, value in expected.items()).encode()
        assert export.read_bytes() == expected_bytes
        assert check.load(run_dir / "capture-v1.toml")["run"] == "synthetic"
        status = check.load(run_dir / "status.toml")
        assert status["first_flags"] == 8 and status["samples"] == 121
        assert b",3000,500,1250," in (run_dir / "flight.csv").read_bytes()
        assert (run_dir / "sync_trace.log").exists() == (mode == "trace")
        bad = [flag.replace("lod_scale=2.0", "lod_scale=2.0000001") for flag in args]
        fail = subprocess.run([exe, *bad], cwd=folder, env=env, text=True, capture_output=True)
        assert fail.returncode == 2 and "ao2_coop_lod_scale differs" in fail.stderr, fail
        print(f"{mode} SDK flags, {len(expected)} canonical keys, sub-decimal drift, live callback, cold export passed")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--exe":
        with tempfile.TemporaryDirectory() as work:
            exercise(Path(sys.argv[2]).resolve(), Path(work))
    else:
        run(*map(Path, sys.argv[1:]))
