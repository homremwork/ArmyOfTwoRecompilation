"""Run native host diagnostics and verify a throwaway identity across two processes."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess as sp
import tempfile

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils


def identity(exe):
    with tempfile.TemporaryDirectory(prefix="ao2-key-") as directory:
        original = None
        for action in ("create", "reload"):
            result = sp.check_output([exe, action], cwd=directory, text=True, timeout=15)
            key, player, raw = (bytes.fromhex(value) for value in result.split())
            if (len(key) != 64 or len(raw) != 64 or sha256(key).digest()[:16] != player or
                    (original is not None and key != original)):
                raise RuntimeError("wrong identity format, ID, or changed key")
            point = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b"\x04" + key)
            signature = utils.encode_dss_signature(int.from_bytes(raw[:32], "big"),
                                                   int.from_bytes(raw[32:], "big"))
            point.verify(signature, b"AO2 host component signature test", ec.ECDSA(hashes.SHA256()))
            if action == "create":
                original = key
                (Path(directory) / "test.created").touch(exist_ok=False)
    print("PASS identity creation, reload, SHA-256 identifier and P-256 verification", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="directory with the native executables")
    args = parser.parse_args()
    folder = args.folder.resolve()
    extension = ".exe" if os.name == "nt" else ""
    diagnostics = ["diag_check", "diag_trial"]
    if os.name == "nt":
        diagnostics.append("seh_check")
    with tempfile.TemporaryDirectory(prefix="ao2-diag-") as cwd:
        for unit in diagnostics:
            sp.run([folder / ("ao2_" + unit + extension)], cwd=cwd, check=True, timeout=30)
        if os.name == "nt":
            sp.run([folder / "ao2_seh_check.exe", "--page-read"], cwd=cwd,
                   check=True, timeout=10)
    identity(folder / ("ao2_identity_check" + extension))


if __name__ == "__main__":
    main()
