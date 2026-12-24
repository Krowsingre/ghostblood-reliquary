"""Update on Startup: Ghostblood updating itself from its GitHub releases.

Modelled on The Bound Vigil's updater:

* Each release on GitHub carries the app as a zip and a small ``latest.json``
  manifest (version, download link, size, SHA-256 and an Ed25519 signature).
  The newest release is always at ``releases/latest/download/latest.json``.
* The manifest is signed with a private key that only exists as a GitHub
  Actions secret. The matching public key is written into the build by CI
  (``update_key.py``); a build without one never updates itself.
* With Update on Startup on, Ghostblood looks for a newer release a little
  after Home opens, downloads it in the background, checks size, hash and
  signature, and unpacks it next to the install folder. The next time
  Ghostblood starts, it swaps the folders and starts the new version before
  any window opens. Nothing is replaced while Ghostblood is running.

Only the Windows folder build updates itself. Running from source never does.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Callable

from .version import __version__

SETTING_KEY = "updates/auto_check"
REPOSITORY = "Krowsingre/ghostblood-reliquary"
MANIFEST_URL = f"https://github.com/{REPOSITORY}/releases/latest/download/latest.json"
DOWNLOAD_PREFIX = f"https://github.com/{REPOSITORY}/releases/download/"
EXECUTABLE_NAME = "Ghostblood Reliquary.exe"
MANIFEST_LIMIT = 64 * 1024
PACKAGE_LIMIT = 1024 * 1024 * 1024
STATE_FILE = "staged.json"
_USER_AGENT = "Ghostblood-Reliquary-Updater"

_VERSION_RE = re.compile(
    r"^v?(\d+)\.(\d+)\.(\d+)(?:[-_ ]?(alpha|beta|rc)[.-]?(\d+)?)?$", re.IGNORECASE
)
_STAGES = {"alpha": 0, "beta": 1, "rc": 2, None: 3}


class UpdateError(Exception):
    """Something about an update was not right; nothing was installed."""


def public_key() -> str:
    try:
        from .update_key import UPDATE_PUBLIC_KEY
    except ImportError:
        return ""
    return str(UPDATE_PUBLIC_KEY or "").strip()


def parse_version(text: str) -> tuple[int, int, int, int, int]:
    """``1.2.11-alpha`` -> (1, 2, 11, 0, 0). A final release sorts after its pre-releases."""
    match = _VERSION_RE.match(str(text or "").strip())
    if not match:
        raise UpdateError(f"Not a version number: {text!r}")
    major, minor, patch, stage, number = match.groups()
    stage_key = stage.lower() if stage else None
    return (int(major), int(minor), int(patch), _STAGES[stage_key], int(number or 0))


def is_newer(candidate: str, current: str = __version__) -> bool:
    try:
        return parse_version(candidate) > parse_version(current)
    except UpdateError:
        return False


@dataclass(frozen=True)
class UpdateManifest:
    version: str
    url: str
    size: int
    sha256: str
    signature: str
    notes: str = ""

    def signed_message(self) -> bytes:
        return signed_message(self.version, self.url, self.size, self.sha256)


def signed_message(version: str, url: str, size: int, sha256: str) -> bytes:
    """The exact bytes the release key signs."""
    return f"ghostblood-update\n{version}\n{url}\n{int(size)}\n{sha256.lower()}\n".encode("utf-8")


def sign_message(private_key_b64: str, message: bytes) -> str:
    """Used by the release tooling; the app itself never signs anything."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(private_key_b64))
    return base64.b64encode(key.sign(message)).decode("ascii")


def verify_manifest(manifest: UpdateManifest, key_b64: str | None = None) -> bool:
    key_b64 = public_key() if key_b64 is None else key_b64
    if not key_b64:
        return False
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        key = Ed25519PublicKey.from_public_bytes(base64.b64decode(key_b64))
        key.verify(base64.b64decode(manifest.signature), manifest.signed_message())
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def parse_manifest(data: bytes) -> UpdateManifest:
    try:
        raw = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError("The update manifest is not valid JSON.") from exc
    if not isinstance(raw, dict):
        raise UpdateError("The update manifest is not an object.")
    platform = (raw.get("platforms") or {}).get("windows-x86_64")
    if not isinstance(platform, dict):
        raise UpdateError("The update manifest has no Windows package.")
    version = str(raw.get("version") or "")
    parse_version(version)
    url = str(platform.get("url") or "")
    if not url.startswith(DOWNLOAD_PREFIX) or ".." in url:
        raise UpdateError("The update package is not on Ghostblood's own releases.")
    try:
        size = int(platform.get("size"))
    except (TypeError, ValueError) as exc:
        raise UpdateError("The update manifest has no package size.") from exc
    if not 0 < size <= PACKAGE_LIMIT:
        raise UpdateError("The update package size is out of range.")
    sha256 = str(platform.get("sha256") or "").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise UpdateError("The update manifest has no valid SHA-256.")
    signature = str(platform.get("signature") or "")
    if not signature:
        raise UpdateError("The update manifest is not signed.")
    return UpdateManifest(version, url, size, sha256, signature, str(raw.get("notes") or ""))


def _open(url: str, timeout: float):
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 - https only, fixed host


def fetch_manifest(timeout: float = 10.0, opener: Callable = _open) -> UpdateManifest:
    with opener(MANIFEST_URL, timeout) as response:
        data = response.read(MANIFEST_LIMIT + 1)
    if len(data) > MANIFEST_LIMIT:
        raise UpdateError("The update manifest is too large.")
    return parse_manifest(data)


def download_package(
    manifest: UpdateManifest,
    target: Path,
    timeout: float = 30.0,
    opener: Callable = _open,
    cancelled: Callable[[], bool] = lambda: False,
) -> Path:
    """Download the zip, stopping at the stated size; keep it only if the hash matches."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    digest = hashlib.sha256()
    written = 0
    try:
        with opener(manifest.url, timeout) as response, partial.open("wb") as handle:
            while True:
                if cancelled():
                    raise UpdateError("The update download was stopped.")
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > manifest.size:
                    raise UpdateError("The update package is larger than its manifest says.")
                digest.update(chunk)
                handle.write(chunk)
        if written != manifest.size:
            raise UpdateError("The update package is incomplete.")
        if digest.hexdigest() != manifest.sha256:
            raise UpdateError("The update package does not match its SHA-256.")
        os.replace(partial, target)
    finally:
        partial.unlink(missing_ok=True)
    return target


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def extract_package(
    package: Path, destination: Path, cancelled: Callable[[], bool] = lambda: False
) -> Path:
    """Unpack the zip into ``destination`` and return the folder holding the exe.

    Entries that would land outside ``destination`` are refused.
    """
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir(parents=True)
    root = destination.resolve()
    with zipfile.ZipFile(package) as archive:
        for info in archive.infolist():
            name = PurePosixPath(info.filename.replace("\\", "/"))
            if name.is_absolute() or ".." in name.parts:
                raise UpdateError(f"Unsafe path in the update package: {info.filename}")
            target = (destination / Path(*name.parts)).resolve()
            if target != root and root not in target.parents:
                raise UpdateError(f"Unsafe path in the update package: {info.filename}")
        for info in archive.infolist():
            if cancelled():
                raise UpdateError("The update was stopped.")
            archive.extract(info, destination)
    if (destination / EXECUTABLE_NAME).is_file():
        return destination
    children = [child for child in destination.iterdir() if child.is_dir()]
    if len(children) == 1 and (children[0] / EXECUTABLE_NAME).is_file():
        return children[0]
    raise UpdateError("The update package does not contain Ghostblood Reliquary.exe.")


def install_dir() -> Path | None:
    """The folder of the running Windows build, or None when running from source."""
    if not getattr(sys, "frozen", False):
        return None
    return Path(sys.executable).resolve().parent


def _writable(folder: Path) -> bool:
    probe = folder / f".ghostblood-write-test-{os.getpid()}"
    try:
        probe.write_bytes(b"")
        probe.unlink()
        return True
    except OSError:
        return False


def can_self_update(folder: Path | None = None) -> bool:
    folder = install_dir() if folder is None else folder
    return (
        os.name == "nt"
        and folder is not None
        and (folder / EXECUTABLE_NAME).is_file()
        and _writable(folder.parent)
        and bool(public_key())
    )


def updates_root(app_data: Path) -> Path:
    return Path(app_data) / "updates"


def staged_app_dir(install: Path) -> Path:
    return install.with_name(install.name + ".update")


def previous_app_dir(install: Path) -> Path:
    return install.with_name(install.name + ".previous")


def stage_update(
    app_data: Path,
    install: Path,
    manifest: UpdateManifest,
    *,
    opener: Callable = _open,
    key_b64: str | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> Path:
    """Download, verify and unpack ``manifest``; the swap waits for the next start."""
    if not verify_manifest(manifest, key_b64):
        raise UpdateError("The update manifest signature is not valid.")
    root = updates_root(app_data)
    root.mkdir(parents=True, exist_ok=True)
    (root / STATE_FILE).unlink(missing_ok=True)
    package = download_package(
        manifest, root / f"Ghostblood-{manifest.version}.zip", opener=opener, cancelled=cancelled
    )
    if cancelled():
        raise UpdateError("The update was stopped.")
    staging = staged_app_dir(install)
    unpacked = extract_package(
        package, staging.with_name(staging.name + ".unpack"), cancelled=cancelled
    )
    if staging.exists():
        shutil.rmtree(staging)
    os.replace(unpacked, staging)
    leftover = staging.with_name(staging.name + ".unpack")
    if leftover.exists():
        shutil.rmtree(leftover, ignore_errors=True)
    state = {
        "version": manifest.version,
        "url": manifest.url,
        "size": manifest.size,
        "sha256": manifest.sha256,
        "signature": manifest.signature,
        "package": package.name,
        "staged_app": str(staging),
    }
    temporary = root / (STATE_FILE + ".tmp")
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(temporary, root / STATE_FILE)
    return staging


@dataclass(frozen=True)
class StagedUpdate:
    version: str
    staged_app: Path


def find_staged_update(
    app_data: Path,
    install: Path,
    current: str = __version__,
    key_b64: str | None = None,
) -> StagedUpdate | None:
    """A staged update that is newer, still signed and still matches its package."""
    root = updates_root(app_data)
    try:
        state = json.loads((root / STATE_FILE).read_text(encoding="utf-8"))
        manifest = UpdateManifest(
            str(state["version"]), str(state["url"]), int(state["size"]),
            str(state["sha256"]), str(state["signature"]),
        )
        package = root / str(state["package"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    staging = staged_app_dir(install)
    if (
        not is_newer(manifest.version, current)
        or not verify_manifest(manifest, key_b64)
        or Path(str(state.get("staged_app") or "")) != staging
        or not (staging / EXECUTABLE_NAME).is_file()
        or not package.is_file()
        or file_sha256(package) != manifest.sha256
    ):
        return None
    return StagedUpdate(manifest.version, staging)


def helper_script(install: Path, staging: Path, previous: Path, state_file: Path, pid: int) -> str:
    """A cmd script that waits for Ghostblood to exit, swaps the folders, and starts it again.

    If the new folder cannot be moved in, the old one is put back.
    """
    exe = install / EXECUTABLE_NAME
    return "\r\n".join(
        [
            "@echo off",
            "chcp 65001 >nul",
            "setlocal",
            ":wait",
            f'tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul',
            "if not errorlevel 1 (",
            "  timeout /t 1 /nobreak >nul",
            "  goto wait",
            ")",
            f'if exist "{previous}" rmdir /s /q "{previous}"',
            f'move "{install}" "{previous}" >nul || goto launch',
            f'move "{staging}" "{install}" >nul || (move "{previous}" "{install}" >nul & goto launch)',
            f'del "{state_file}" >nul 2>&1',
            ":launch",
            f'start "" "{exe}"',
            "endlocal",
            '(goto) 2>nul & del "%~f0"',
            "",
        ]
    )


def apply_staged_update(app_data: Path) -> str | None:
    """At startup: hand a verified staged update to the swap helper.

    Returns the new version when the helper was started; the caller must then
    exit straight away so the helper can replace the folder.
    """
    install = install_dir()
    if install is None or not can_self_update(install):
        return None
    staged = find_staged_update(app_data, install)
    if staged is None:
        return None
    root = updates_root(app_data)
    script = root / "apply-update.cmd"
    script.write_text(
        helper_script(install, staged.staged_app, previous_app_dir(install), root / STATE_FILE, os.getpid()),
        encoding="utf-8",
    )
    flags = 0
    for name in ("DETACHED_PROCESS", "CREATE_NEW_PROCESS_GROUP", "CREATE_NO_WINDOW"):
        flags |= int(getattr(subprocess, name, 0))
    try:
        subprocess.Popen(
            ["cmd.exe", "/c", str(script)],
            cwd=str(install.parent),
            creationflags=flags,
            close_fds=True,
        )
    except OSError:
        return None
    return staged.version


def clean_after_update(app_data: Path) -> None:
    """Remove the previous folder and old packages once the new version runs."""
    install = install_dir()
    if install is not None:
        previous = previous_app_dir(install)
        if previous.exists():
            shutil.rmtree(previous, ignore_errors=True)
    root = updates_root(app_data)
    if not root.is_dir() or (root / STATE_FILE).exists():
        return
    for package in root.glob("Ghostblood-*.zip"):
        package.unlink(missing_ok=True)


INSTALL_NOW_KEY = "updates/install_now"


def manual_check(app_data: Path, cancelled: Callable[[], bool] = lambda: False) -> tuple[str, str]:
    """Check for Updates in Preferences: returns (outcome, version).

    outcome is "staged" (a newer version is downloaded, verified and ready),
    "current" (this is the newest version) or "unavailable" (this copy cannot
    update itself, for example when run from source). Network and disk errors
    are raised for the caller to report.
    """
    install = install_dir()
    if install is None or not can_self_update(install):
        return "unavailable", ""
    manifest = fetch_manifest()
    if not is_newer(manifest.version):
        return "current", manifest.version
    existing = find_staged_update(app_data, install)
    if existing is None or existing.version != manifest.version:
        stage_update(app_data, install, manifest, cancelled=cancelled)
    return "staged", manifest.version


def check_and_stage(app_data: Path, cancelled: Callable[[], bool] = lambda: False) -> str:
    """Background step: returns the staged version, or "" when there is nothing to do."""
    install = install_dir()
    if install is None or not can_self_update(install):
        return ""
    manifest = fetch_manifest()
    if not is_newer(manifest.version):
        return ""
    existing = find_staged_update(app_data, install)
    if existing is not None and existing.version == manifest.version:
        return manifest.version
    stage_update(app_data, install, manifest, cancelled=cancelled)
    return manifest.version
