"""Stage an offline Windows test kit on Linux or run it on Windows x64."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
STANDALONE = ("ao2_diag_check.exe", "ao2_diag_trial.exe", "ao2_identity_check.exe",
              "ao2_seh_check.exe", "ao2_pair6.exe")
PROBES = ("ao2_sdk_seh_probe.exe", "ao2_unicode_probe.exe", "texture_loader_test.exe",
          "ao2_profile_probe.exe")
HELPERS = (["windows_checks.py", "cross_lite/smoke.py"] +
           ["direct6/" + name for name in ("test_pair.py", "credentials.py", "peer.py",
                                           "datagrams.py", "requirements.txt")] +
           ["diagnostics/" + name for name in ("test_sdk.py", "check.py", "profile_flags.py",
                                                "play.toml", "trace.toml", "shared.toml")])


def files(smoke, probes):
    from direct6.package_windows import pe64, sha
    sums = {}
    for line in (smoke / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ")
        sums[name] = digest
    payload = {name: HERE / name for name in HELPERS}
    payload["LICENSE"] = HERE.parents[1] / "LICENSE"
    for name in STANDALONE:
        file = smoke / name
        pe64(file)
        if sha(file) != sums[name]:
            raise ValueError(f"mismatched smoke tool {name}")
        payload[name] = file
    for name in (*PROBES, "rexruntime.dll", "libc++.dll", "libunwind.dll"):
        pe64(probes / name)
        payload[name] = probes / name
    # Deliberately omit the lobby server, build receipts, generated files,
    # credentials, symbols, and everything requiring a title or a shader dump.
    return payload


def pack(smoke, probes, dest):
    if dest.exists() or dest.is_symlink() or dest.suffix.lower() != ".zip":
        raise ValueError("use a new private ZIP file")
    payload = files(smoke, probes)
    with zipfile.ZipFile(dest, "x", compression=zipfile.ZIP_DEFLATED) as z:
        for name, file in sorted(payload.items()):
            if file.is_symlink():
                raise ValueError(f"linked input {name}")
            z.write(file, name)
    with dest.open("rb") as f:
        print("Private Windows checks SHA-256", hashlib.file_digest(f, "sha256").hexdigest())


def run():
    if os.name != "nt" or sys.flags.optimize:
        raise ValueError("use ordinary Python on native Windows x64 with assertions enabled")
    def python(tool, *args):
        return [sys.executable, "-B", HERE / tool, *args]

    checks = [
        python("cross_lite/smoke.py", HERE),
        [HERE / "ao2_sdk_seh_probe.exe"],
        [HERE / "ao2_unicode_probe.exe"],
        [HERE / "texture_loader_test.exe"],
        python("diagnostics/test_sdk.py", "--exe", HERE / "ao2_profile_probe.exe"),
        python("direct6/test_pair.py", HERE / "ao2_pair6.exe", "--follow-host", "--repeat", "3"),
        python("direct6/test_pair.py", HERE / "ao2_pair6.exe", "--reject"),
    ]
    with tempfile.TemporaryDirectory() as work:
        for cmd in checks:
            print("Checking", sp.list2cmdline(cmd), flush=True)
            sp.run(cmd, check=True, timeout=220, cwd=work)
    print("PASS Windows host tools and local IPv6 checks")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    kit = sub.add_parser("pack")
    kit.add_argument("--smoke", type=Path, required=True)
    kit.add_argument("--probes", type=Path, required=True)
    kit.add_argument("--out", type=Path, required=True)
    sub.add_parser("run")
    args = p.parse_args()
    if args.action == "pack":
        pack(args.smoke, args.probes, args.out)
    else:
        run()
