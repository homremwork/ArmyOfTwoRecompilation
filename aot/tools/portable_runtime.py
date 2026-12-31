"""Build the portable Windows x64 helper runtime on Linux using Python 3.11+.

    python3 -B portable_runtime.py fetch --cache /path/to/cache
    python3 -B portable_runtime.py stage --cache /path/to/cache --dest /new/kit/runtime
    AO2_PORTABLE_CACHE=/path/to/cache python3 -B test_portable_runtime.py -v

Only fetch uses the network. The Linux builder needs 'packaging' to check wheel
metadata. The Windows recipient needs neither pip nor a Python installation.
Use runtime/python.exe -B with a script in the verified sibling tools tree.

The archive digest comes from www.python.org/downloads/release/python-31411/.
Wheel digests come from the corresponding pypi.org/pypi/<project>/<version>/json
release files. Preserve LICENSE.txt and all *.dist-info/licenses alongside the
runtime. Changing the lock requires reviewing Python ABI, licenses and imports.
"""
import argparse
from email.parser import BytesParser
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import stat
from struct import unpack_from
import sys
import tempfile
from urllib.request import build_opener, HTTPRedirectHandler
from zipfile import ZipFile

LOCK = Path(__file__).with_suffix(".lock.json")
# Every entry in python314._pth (including '.') resolves relative to the DLL.
# No 'import site', PYTHONPATH, user site, working directory or script directory.
PATHS = ("python314.zip", ".", "wheels", "../tools/direct6", "../tools/diagnostics",
         "../tools/cross_lite", "../tools", "../payload/tools/direct6", "../payload/tools/diagnostics")
SYSTEM = set(("advapi32 bcrypt bcryptprimitives crypt32 iphlpapi kernel32 ntdll ole32 oleaut32 "
              "propsys rpcrt4 user32 version winmm ws2_32").split())


def artifacts():
    lock = json.loads(LOCK.read_bytes())
    for item in [lock["python"], *lock["wheels"]]:
        url = item["url"]
        if not re.fullmatch(r"https://(?:www\.python\.org/ftp/python/3\.14\.11/"
                            r"python-3\.14\.11-embed-amd64\.zip|files\.pythonhosted\.org/packages/"
                            r"[a-f0-9]{2}/[a-f0-9]{2}/[a-f0-9]{60}/[a-zA-Z0-9_.-]+\.whl)", url):
            raise ValueError(f"unapproved source for {item['name']}")
        yield url.rsplit("/", 1)[1], item


def checked(data, item):
    if len(data) != item["size"] or sha256(data).hexdigest() != item["sha256"]:
        raise ValueError(f"size or SHA-256 mismatch for {item['name']}")
    return data


def cached(path, item):
    if path.is_symlink() or not path.is_file() or path.stat().st_size != item["size"]:
        raise ValueError(f"missing or invalid {path.name} in runtime cache")
    return checked(path.read_bytes(), item)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(cache: Path):
    if sys.platform != "linux":
        raise RuntimeError("fetch is for the Linux builder only")
    cache.mkdir(parents=True, exist_ok=True)
    opener = build_opener(NoRedirect())
    for name, item in artifacts():
        path = cache / name
        if not path.exists() and not path.is_symlink():
            with opener.open(item["url"], timeout=60) as response:
                data = checked(response.read(item["size"] + 1), item)
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                local = Path(tmp) / name
                local.write_bytes(data)
                path.hardlink_to(local)
        cached(path, item)
        print(f"Verified {name}  {item['sha256']}", flush=True)


def extract(archive, root, item):
    # All inputs have already passed the lock's byte count and SHA-256.
    for entry in archive.infolist():
        name = entry.filename
        if (not re.fullmatch(r"[a-zA-Z0-9_+./-]+", name) or
                any(p in ("", ".", "..") or p.endswith((".", ".data")) for p in name.split("/")) or
                stat.S_ISLNK(entry.external_attr >> 16) or name.endswith(".pth")):
            raise ValueError(f"unexpected archive entry {name}")
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as file:
            file.write(archive.read(entry))  # includes the CRC check
    for name in item["licenses"]:
        if not archive.read(name).strip():
            raise ValueError(f"missing license for {item['name']}")


def check_dependencies(root, lock):
    from packaging.requirements import Requirement
    from packaging.specifiers import SpecifierSet
    from packaging.tags import cpython_tags

    version = lock["python"]["version"]
    target = dict(python_version="3.14", python_full_version=version, implementation_name="cpython",
                  implementation_version=version, platform_python_implementation="CPython",
                  os_name="nt", sys_platform="win32", platform_system="Windows",
                  platform_machine="AMD64", extra="")
    supported = {str(t) for t in cpython_tags((3, 14), ["cp314"], ["win_amd64"])} | {"py3-none-any"}
    versions = {w["name"].lower(): w["version"] for w in lock["wheels"]}
    metadata = {}
    for folder in (root / "wheels").glob("*.dist-info"):
        info = BytesParser().parsebytes((folder / "METADATA").read_bytes())
        name = info["Name"].lower()
        wheel = BytesParser().parsebytes((folder / "WHEEL").read_bytes())
        if (name in metadata or versions.get(name) != info["Version"] or
                version not in SpecifierSet(info["Requires-Python"]) or
                not supported.intersection(wheel.get_all("Tag", []))):
            raise ValueError(f"incompatible wheel {name}")
        metadata[name] = info.get_all("Requires-Dist", [])

    # Resolve only the declared runtime requirements against Windows CPython.
    # Linux's host version and optional test/docs extras must not leak in.
    todo = (LOCK.parent / "direct6/requirements.txt").read_text().splitlines()
    active = set()
    while todo:
        req = Requirement(todo.pop())
        if req.marker and not req.marker.evaluate(target):
            continue
        name = req.name.lower()
        if name not in metadata or versions[name] not in req.specifier:
            raise ValueError(f"unsatisfied Windows dependency {req}")
        if name not in active:
            active.add(name)
            todo.extend(metadata[name])
    if active != versions.keys():
        raise ValueError("unexpected wheels outside direct6 dependency closure")


def pe_imports(path):
    """Read ordinary PE imports from the hash-verified target without loading code."""
    data = path.read_bytes()
    header, = unpack_from("<I", data, 60)
    sig, cpu, count, size, flags, magic = unpack_from("<4sHH12xHHH", data, header)
    if (data[:2] != b"MZ" or sig != b"PE\0\0" or cpu != 0x8664 or magic != 0x20b or
            not flags & 2 or bool(flags & 0x2000) != (path.suffix != ".exe")):
        raise ValueError(f"expected Windows x64 image {path.name}")
    optional = header + 24
    table, length = unpack_from("<II", data, optional + 112 + 8)
    sections = [unpack_from("<III", data, optional + size + 40 * i + 12) for i in range(count)]

    def offset(rva):
        for start, n, pos in sections:
            if start <= rva < start + n:
                return pos + rva - start
        raise ValueError(f"unmapped RVA in {path.name}")

    imports = set()
    for delta in range(0, length, 20):
        name, = unpack_from("<I", data, offset(table + delta) + 12)
        if not name:
            break
        pos = offset(name)
        imports.add(data[pos:data.index(b"\0", pos)].decode("ascii").lower())
    return imports


def check_runtime(root):
    with ZipFile(root / "python314.zip") as stdlib:
        if stdlib.testzip() or not {"encodings/__init__.pyc", "ssl.pyc", "subprocess.pyc",
                                    "tomllib/__init__.pyc"}.issubset(stdlib.namelist()):
            raise ValueError("incomplete embedded standard library")
    supplied = {p.name.lower() for p in root.glob("*.dll")}
    expected = {"python.exe": "python314.dll", "_rust.pyd": "python3.dll",
                "_cffi_backend.cp314-win_amd64.pyd": "python314.dll"}
    for path in root.rglob("*"):
        if path.suffix.lower() not in (".exe", ".pyd", ".dll"):
            continue
        deps = pe_imports(path)
        for dll in deps - supplied:
            if not (dll.startswith("api-ms-win-") or dll.removesuffix(".dll") in SYSTEM):
                raise ValueError(f"unresolved Windows dependency {path.name}: {dll}")
        if path.name in expected and expected.pop(path.name) not in deps:
            raise ValueError(f"unexpected CPython ABI for {path.name}")
    if expected:
        raise ValueError(f"missing runtime images {sorted(expected)}")


def stage(cache: Path, dest: Path) -> None:
    """Atomically stage a new archive-root/runtime using the verified offline cache."""
    if dest.exists() or dest.is_symlink():
        raise ValueError("choose a new destination")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp) / "runtime"
        for name, item in artifacts():
            with ZipFile(BytesIO(cached(cache / name, item))) as archive:
                extract(archive, root if name.endswith(".zip") else root / "wheels", item)
        check_dependencies(root, json.loads(LOCK.read_bytes()))
        check_runtime(root)
        (root / "python314._pth").write_bytes(("\r\n".join(PATHS) + "\r\n").encode("ascii"))
        (root / LOCK.name).write_bytes(LOCK.read_bytes())
        if dest.exists() or dest.is_symlink():
            raise ValueError("destination appeared during staging")
        root.rename(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("fetch", "stage"):
        cmd = commands.add_parser(action)
        cmd.add_argument("--cache", required=True, type=Path)
        if action == "stage":
            cmd.add_argument("--dest", required=True, type=Path)
    args = parser.parse_args()
    if args.action == "fetch":
        fetch(args.cache)
    else:
        stage(args.cache, args.dest)
