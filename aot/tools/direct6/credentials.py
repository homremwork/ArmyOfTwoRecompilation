"""Create a per-computer test certificate. Exchange only self.pem out of band."""
import datetime
import os
from pathlib import Path
import ssl
import sys
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


def create(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=False)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "direct6-" + os.urandom(8).hex())])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
            .public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5))
            .not_valid_after(now + datetime.timedelta(days=90))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH,
                                                  x509.ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
            .sign(key, hashes.SHA256()))
    pem = serialization.Encoding.PEM
    with os.fdopen(os.open(path / "key.pem", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as file:
        file.write(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    (path / "self.pem").write_bytes(cert.public_bytes(pem))
    return cert.fingerprint(hashes.SHA256()).hex()


def tls(path, side):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT if side else ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    ctx.check_hostname = False  # direct mutual certificate pins instead of a DNS name
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.load_cert_chain(path / "self.pem", path / "key.pem")
    ctx.load_verify_locations(cafile=str(path / "peer.pem"))
    cert = x509.load_pem_x509_certificate((path / "peer.pem").read_bytes())
    if cert == x509.load_pem_x509_certificate((path / "self.pem").read_bytes()):
        raise ValueError("two different peer certificates required")
    return ctx, cert.public_bytes(serialization.Encoding.DER)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python credentials.py NEW_PRIVATE_DIRECTORY")
    print("New certificate SHA-256", create(Path(sys.argv[1])))
