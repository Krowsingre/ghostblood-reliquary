"""Release tooling for Update on Startup.

    python tools/release_update.py keygen
        Makes a new signing key. Prints the private key (store it as the
        GitHub Actions secret GHOSTBLOOD_UPDATE_SIGNING_KEY, nowhere else)
        and the public key it matches.

    python tools/release_update.py write-key
        Writes the public key that matches GHOSTBLOOD_UPDATE_SIGNING_KEY into
        ghostblood/update_key.py, so the build can check its own updates.

    python tools/release_update.py package "dist/Ghostblood Reliquary" release
        Zips the built folder and writes latest.json next to it, signed with
        GHOSTBLOOD_UPDATE_SIGNING_KEY. Without the secret the manifest is
        written unsigned, which installed copies refuse.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import runpy
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ghostblood.app_update import (  # noqa: E402
    DOWNLOAD_PREFIX, EXECUTABLE_NAME, sign_message, signed_message,
)

SECRET = "GHOSTBLOOD_UPDATE_SIGNING_KEY"


def _version() -> str:
    return str(runpy.run_path(str(ROOT / "ghostblood" / "version.py"))["__version__"])


def _private_key() -> str:
    return os.environ.get(SECRET, "").strip()


def _public_from_private(private_b64: str) -> str:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_b64))
    raw = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def keygen() -> int:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

    key = Ed25519PrivateKey.generate()
    private = base64.b64encode(
        key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    ).decode("ascii")
    print(f"Private key (GitHub secret {SECRET}):")
    print(private)
    print()
    print("Public key:")
    print(_public_from_private(private))
    return 0


def write_key() -> int:
    private = _private_key()
    if not private:
        print(f"{SECRET} is not set: this build will not update itself.")
        return 0
    public = _public_from_private(private)
    target = ROOT / "ghostblood" / "update_key.py"
    text = target.read_text(encoding="utf-8")
    marker = 'UPDATE_PUBLIC_KEY = ""'
    if marker not in text:
        print("update_key.py already holds a key.")
        return 0
    target.write_text(text.replace(marker, f'UPDATE_PUBLIC_KEY = "{public}"'), encoding="utf-8")
    print(f"Wrote the update public key into the build: {public}")
    return 0


def package(app_folder: str, out_dir: str) -> int:
    folder = Path(app_folder)
    if not (folder / EXECUTABLE_NAME).is_file():
        print(f"{folder} does not contain {EXECUTABLE_NAME}.")
        return 1
    version = _version()
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    name = f"Ghostblood-Reliquary-{version}-Windows-x64.zip"
    archive = out / name
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zipped:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                zipped.write(path, path.relative_to(folder).as_posix())
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    size = archive.stat().st_size
    url = f"{DOWNLOAD_PREFIX}v{version}/{name}"
    private = _private_key()
    signature = sign_message(private, signed_message(version, url, size, digest)) if private else ""
    manifest = {
        "version": version,
        "notes": f"Ghostblood Reliquary {version}",
        "pub_date": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platforms": {
            "windows-x86_64": {"url": url, "size": size, "sha256": digest, "signature": signature}
        },
    }
    (out / "latest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"{archive} ({size} bytes, sha256 {digest}){'' if signature else ' UNSIGNED'}")
    return 0


def main(argv: list[str]) -> int:
    if argv[:1] == ["keygen"]:
        return keygen()
    if argv[:1] == ["write-key"]:
        return write_key()
    if argv[:1] == ["package"] and len(argv) == 3:
        return package(argv[1], argv[2])
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
