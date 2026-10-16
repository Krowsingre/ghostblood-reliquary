from __future__ import annotations

import datetime
import hashlib
import os
import platform
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID


@dataclass(frozen=True)
class Identity:
    alias: str
    fingerprint: str
    cert_path: Path
    key_path: Path


def fingerprint_of_der(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def default_alias() -> str:
    name = (platform.node() or "").strip() or "Ghostblood"
    return name[:40]


def load_or_create_identity(folder: Path, alias: str | None = None) -> Identity:
    """A self-signed certificate that identifies this device on the network.

    It holds no personal data: a random key, the name "Ghostblood", and a
    device alias that the user can see and change.
    """
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cert_path, key_path = folder / "device.pem", folder / "device-key.pem"
    alias = (alias or default_alias()).strip()[:40] or "Ghostblood"
    if not (cert_path.is_file() and key_path.is_file()):
        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Ghostblood")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=3650))
            .sign(key, hashes.SHA256())
        )
        key_bytes = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        descriptor = os.open(str(key_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(key_bytes)
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    fingerprint = fingerprint_of_der(cert.public_bytes(serialization.Encoding.DER))
    return Identity(alias, fingerprint, cert_path, key_path)
