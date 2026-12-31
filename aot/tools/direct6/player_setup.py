"""First-run console setup for the Windows partner. Keep private state outside the ZIP."""
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import stat
import tempfile

INPUT_NAMES = ("default.xex", "default.xexp")


def _check_path(path):
    if path.is_symlink() or (path.exists() and
                             getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError(f"Choose a regular file or folder for {path.name}.")
    return path


def _locations(root, home):
    root, home = root.resolve(strict=True), home.resolve()
    if not root.is_dir() or home.is_relative_to(root):
        raise ValueError("Keep the private player folder outside the game installation.")
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root, home


def _read(path, limit=16384):
    if not _check_path(path).is_file() or path.stat().st_size > limit:
        raise ValueError(f"Missing or invalid {path.name}.")
    return path.read_bytes()


def _write(path, data):
    _check_path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temp = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        except OSError:
            file.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _json(path):
    if not _check_path(path).exists():
        return None
    try:
        value = json.loads(_read(path))
        if isinstance(value, dict):
            return value
    except ValueError:
        pass
    raise ValueError(f"Cannot read {path.name}. Restore a known good copy from your own backup.")


def _ask(label, default=""):
    text = input(label + (f" [{default}]" if default else "") + " > ").strip()
    if len(text) > 1 and text[0] == text[-1] and text[0] in ('"', "'"):
        text = text[1:-1]
    return text or default


def _game(path):
    try:
        return (all((path / name).is_file() and (path / name).stat().st_size
                    for name in INPUT_NAMES)
                and any(p.is_file() and p.stat().st_size for p in (path / "AO2Game").rglob("*")))
    except OSError:
        return False


def _choose_assets(root, home, edit):
    record = home / "game-folder.json"
    old = _json(record) or {}
    options = [root / "GameFiles", root.parent / "GameFiles"]
    if isinstance(old.get("path"), str) and Path(old["path"]).is_absolute():
        options.insert(0 if old.get("override") is True else 2, Path(old["path"]))
    candidate = next((p.resolve() for p in options if _game(p)), None)
    if not candidate or (edit and old):
        print("Choose the European game folder with default.xex, default.xexp and AO2Game.")
        while True:
            choice = _ask("Game folder", str(candidate or ""))
            if choice and _game(Path(choice)):
                candidate = Path(choice).resolve()
                break
            print("These files are missing or empty. Check the game folder and Title Update 2.")
    keep = old.get("override") is True and str(candidate) == old.get("path")
    new = {"path": str(candidate), "override": (edit and bool(old)) or keep}
    return candidate, (json.dumps(new).encode() if old != new else None)


def find_assets(root: Path, home: Path) -> Path:
    """Locate inputs for offline use. The launcher must still check the actual content hashes."""
    root, home = _locations(root, home)
    assets, pending = _choose_assets(root, home, edit=False)
    if pending:
        _write(home / "game-folder.json", pending)
    return assets


def _ipv6(text):
    ip = ipaddress.IPv6Address(text)
    if ("%" in text or ip.is_unspecified or ip.is_loopback or ip.is_multicast or
            ip.is_link_local or ip.ipv4_mapped):
        raise ValueError("Use a reachable IPv6 address.")
    return str(ip)


def _route(peer):
    # UDP connect asks the OS for its preferred source address. Send no datagram.
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as sock:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
            sock.connect((peer, 39470))
            local = _ipv6(sock.getsockname()[0])
            return local if local != peer else None
    except (ValueError, OSError):
        return None


def _network(old, edit):
    name = old.get("name", "")
    if edit or not name:
        name = _ask("Your player name", name)
    while not re.fullmatch(r"[A-Za-z0-9_-]{1,15}", name):
        name = _ask("Use 1 to 15 English letters, numbers, underscores or hyphens")
    peer = old.get("peer", "")
    if edit or not peer:
        peer = _ask("Host's IPv6 address", peer)
    while True:
        try:
            peer = _ipv6(peer)
            break
        except ValueError:
            peer = _ask("Enter a full IPv6 address without brackets, port or % suffix")
    route = None
    local = old.get("local", "")
    if edit or not local or old.get("auto"):
        route = _route(peer)
        if route:
            if edit or local != route:
                print("Suggested IPv6 address for this PC", route)
            if not local or old.get("auto"):
                local = "auto"
        elif not local or old.get("auto"):
            print("Could not find a route. Check your IPv6 connection or choose a local address.")
            local = ""
        if edit or not old or not local:
            local = _ask("This PC's IPv6 address", local)
    while True:
        try:
            resolved = _ipv6(route if local == "auto" and route else local)
            if resolved != peer:
                return dict(name=name, peer=peer, local=resolved, auto=local == "auto")
        except ValueError:
            pass
        local = _ask("Choose this PC's own IPv6 address, different from the host's")


def _certificate(path):
    from cryptography import x509
    from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
    from cryptography.hazmat.primitives import hashes, serialization
    data = _read(path)
    try:
        cert = x509.load_pem_x509_certificate(data)
        cert.verify_directly_issued_by(cert)
    except (ValueError, TypeError, InvalidSignature, UnsupportedAlgorithm) as error:
        raise ValueError("Choose the public self.pem file from the co-op setup.") from error
    public = cert.public_bytes(serialization.Encoding.PEM)
    if data.replace(b"\r\n", b"\n").strip() != public.strip():
        raise ValueError("Choose a single public certificate with no extra data.")
    if not cert.not_valid_before_utc <= datetime.now(timezone.utc) < cert.not_valid_after_utc:
        raise ValueError(f"{path.name} is outside its valid dates. Check the clock and certificate.")
    return data, cert.fingerprint(hashes.SHA256()).hex()


def _identity(root, home, saved):
    import credentials
    keys = _check_path(home / "keys")
    if not keys.exists():
        if saved:
            raise ValueError("Your keys are missing. Restore your own private setup from backup.")
        credentials.create(keys)
    own, fingerprint = _certificate(keys / "self.pem")
    if saved and fingerprint != saved["self_sha256"]:
        raise ValueError("This PC's certificate changed. Restore the original private setup.")
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_cert_chain(
            keys / "self.pem", _check_path(keys / "key.pem"), password=b"")
    except OSError as error:
        raise ValueError("This PC's key is missing or does not match its certificate.") from error
    public = _check_path(root / "self.pem")
    if not public.exists():
        with public.open("xb") as file:
            file.write(own)
    elif _read(public).replace(b"\r\n", b"\n") != own.replace(b"\r\n", b"\n"):
        raise ValueError("A different self.pem is beside the launcher. Move it aside and try again.")
    return keys, fingerprint


def _fingerprint(value):
    return " ".join(value[i:i+8] for i in range(0, 64, 8)).upper()


def _pair(root, keys, own, old, edit):
    stored = _check_path(keys / "peer.pem")
    if old:
        try:
            data, fingerprint = _certificate(stored)
            if fingerprint != old["peer_sha256"] or fingerprint == own:
                raise ValueError("The saved host certificate has changed.")
        except (ValueError, OSError):
            if not edit:
                raise ValueError("Cannot verify the saved host. Edit settings to pair again.") from None
            print("The saved host cannot be verified. Pair again to continue.")
        else:
            if not edit:
                return data, fingerprint
            answer = _ask("Press Enter to keep this host certificate, or type CHANGE to pair again")
            if not answer:
                return data, fingerprint
            if answer.upper() != "CHANGE":
                raise ValueError("Host pairing cancelled.")
    print("Share only this public file with the host", root / "self.pem")
    print("Keep your private key and player folder on this PC.")
    print("Your SHA-256 fingerprint", _fingerprint(own))
    print("Ask the host for their public certificate. Save it as peer.pem beside the launcher.")
    choice = _ask("Press Enter when ready, or paste the host certificate path")
    data, fingerprint = _certificate(Path(choice) if choice else root / "peer.pem")
    if fingerprint == own:
        raise ValueError("That is your own certificate. Choose the host's public certificate.")
    print("Host SHA-256 fingerprint", _fingerprint(fingerprint))
    print("Check both fingerprints with the host over a trusted call. Compare every group.")
    if _ask("Type MATCH only if both agree").upper() != "MATCH":
        raise ValueError("Pairing cancelled. No new host was trusted.")
    return data, fingerprint


def setup(root: Path, home: Path, *, edit=False) -> dict:
    """Resolve the partner's private profile. Never copy key.pem into the release."""
    import credentials
    root, home = _locations(root, home)
    profile = home / "player.json"
    saved = _json(profile)
    if saved is not None:
        if (not all(isinstance(saved.get(k), str) for k in ("name", "peer", "local")) or
                type(saved.get("auto")) is not bool or
                not all(isinstance(saved.get(k), str) and re.fullmatch("[0-9a-f]{64}", saved[k])
                        for k in ("self_sha256", "peer_sha256"))):
            raise ValueError("Incomplete player settings. Restore your own setup from backup.")
    old = saved or {}
    assets, pending = _choose_assets(root, home, edit)
    keys, own = _identity(root, home, old)
    details = _network(old, edit)
    public, fingerprint = _pair(root, keys, own, old, edit)
    state = _check_path(home / "state")
    state.mkdir(mode=0o700, exist_ok=True)
    new = dict(details, self_sha256=own, peer_sha256=fingerprint)
    target = keys / "peer.pem"
    previous = _read(target) if target.exists() else None
    try:
        if previous != public:
            _write(target, public)
        _, accepted = credentials.tls(keys, 1)
        if hashlib.sha256(accepted).hexdigest() != fingerprint:
            raise ValueError("The host certificate changed during setup. Pair again.")
        if pending:
            _write(home / "game-folder.json", pending)
        if old != new:
            _write(profile, json.dumps(new).encode())
    except Exception:
        if previous != public:
            if previous is None:
                target.unlink(missing_ok=True)
            else:
                _write(target, previous)
        raise
    return dict(assets=assets, keys=keys, state=state,
                local=details["local"], peer=details["peer"], name=details["name"])
