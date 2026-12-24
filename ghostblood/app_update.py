"""Updates for Ghostblood itself, from this project's GitHub Releases.

The installed app asks GitHub for the latest published release. When it is
newer, the person is asked; on yes the installer is downloaded, its SHA-256
checked against the one published with the release, and run silently. The
installer closes Ghostblood, replaces it and starts it again.

Nothing is sent but the request for the release list, and nothing is stored.
A copy run from source (not the installed app) can check, but does not
install: it is updated with git.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .version import __version__

REPOSITORY = "Krowsingre/ghostblood-reliquary"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
INSTALLER_PREFIX = "Ghostblood-Reliquary-Setup-"
INSTALLER_SUFFIX = ".exe"
CHECKSUM_SUFFIX = ".sha256"
# Inno Setup switches: progress only, no questions, close and restart the app.
INSTALLER_ARGUMENTS = ("/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS")

_PRERELEASE_RANK = {"alpha": 0, "beta": 1, "rc": 2, "": 3}
_VERSION_PATTERN = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:[-_ .]?([A-Za-z]+)(\d*))?$")
_SHA256_PATTERN = re.compile(r"\b([0-9a-fA-F]{64})\b")


class AppUpdateError(RuntimeError):
    pass


@dataclass(frozen=True)
class AppRelease:
    version: str
    tag: str
    installer_name: str
    installer_url: str
    installer_size: int
    sha256: str
    page_url: str


def parse_version(text: str) -> tuple[int, int, int, int, int]:
    """``1.2.11-alpha`` -> (1, 2, 11, 0, 0). A plain ``1.2.11`` ranks above
    its alpha, beta and rc. Raises ValueError for anything else."""
    match = _VERSION_PATTERN.match(str(text).strip())
    if match is None:
        raise ValueError(f"not a version: {text!r}")
    major, minor, patch, label, number = match.groups()
    label = (label or "").lower()
    if label not in _PRERELEASE_RANK:
        raise ValueError(f"unknown pre-release label: {text!r}")
    return int(major), int(minor), int(patch), _PRERELEASE_RANK[label], int(number or 0)


def is_newer(candidate: str, current: str = __version__) -> bool:
    return parse_version(candidate) > parse_version(current)


def can_install_updates() -> bool:
    """Only the installed Windows app replaces itself."""
    return os.name == "nt" and bool(getattr(sys, "frozen", False))


def _request(url: str, accept: str) -> urllib.request.Request:
    return urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": "Ghostblood-Reliquary-Updater",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )


def _fetch_json(url: str, timeout: float = 15.0) -> dict[str, Any]:
    import json

    with urllib.request.urlopen(_request(url, "application/vnd.github+json"), timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _fetch_text(url: str, timeout: float = 15.0) -> str:
    with urllib.request.urlopen(_request(url, "application/octet-stream"), timeout=timeout) as response:
        return response.read(4096).decode("utf-8", "replace")


def release_from_payload(
    payload: dict[str, Any],
    fetch_text: Callable[[str], str] = _fetch_text,
) -> AppRelease:
    if payload.get("draft") or payload.get("prerelease"):
        raise AppUpdateError("The latest release is not published.")
    tag = str(payload.get("tag_name") or "")
    try:
        parse_version(tag)
    except ValueError as exc:
        raise AppUpdateError(f"The latest release tag {tag!r} is not a version.") from exc
    assets = [asset for asset in payload.get("assets") or () if isinstance(asset, dict)]
    installers = [
        asset
        for asset in assets
        if str(asset.get("name", "")).startswith(INSTALLER_PREFIX)
        and str(asset.get("name", "")).endswith(INSTALLER_SUFFIX)
    ]
    if len(installers) != 1:
        raise AppUpdateError("The latest release has no single Ghostblood installer.")
    installer = installers[0]
    name = str(installer["name"])
    digest = str(installer.get("digest") or "")
    sha256 = digest.split(":", 1)[1] if digest.lower().startswith("sha256:") else ""
    if not sha256:
        checksum = next((a for a in assets if a.get("name") == name + CHECKSUM_SUFFIX), None)
        if checksum is not None:
            found = _SHA256_PATTERN.search(fetch_text(str(checksum.get("browser_download_url", ""))))
            sha256 = found.group(1) if found else ""
    if not _SHA256_PATTERN.fullmatch(sha256 or ""):
        raise AppUpdateError("The latest release publishes no SHA-256 for its installer.")
    return AppRelease(
        version=tag.lstrip("v"),
        tag=tag,
        installer_name=name,
        installer_url=str(installer.get("browser_download_url", "")),
        installer_size=max(0, int(installer.get("size") or 0)),
        sha256=sha256.lower(),
        page_url=str(payload.get("html_url") or ""),
    )


def latest_release(
    fetch_json: Callable[[str], dict[str, Any]] = _fetch_json,
    fetch_text: Callable[[str], str] = _fetch_text,
) -> AppRelease:
    return release_from_payload(fetch_json(LATEST_RELEASE_API), fetch_text)


def check_for_update(
    fetch_json: Callable[[str], dict[str, Any]] = _fetch_json,
    fetch_text: Callable[[str], str] = _fetch_text,
    current: str = __version__,
) -> AppRelease | None:
    """The newer release, or None when this copy is current."""
    release = latest_release(fetch_json, fetch_text)
    return release if is_newer(release.version, current) else None


def download_installer(
    release: AppRelease,
    folder: Path,
    progress: Callable[[int, int], None] | None = None,
) -> Path:
    """Download into ``folder`` and check the SHA-256. A mismatch deletes the
    file and raises; nothing is run."""
    from .profile_updates import _download_file

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / Path(release.installer_name).name
    digest = _download_file(
        release.installer_url,
        target,
        expected_size=release.installer_size,
        progress_callback=progress,
    )
    if digest.lower() != release.sha256:
        target.unlink(missing_ok=True)
        raise AppUpdateError("The downloaded installer failed its SHA-256 check and was deleted.")
    return target


def verify_file(path: Path, sha256: str) -> bool:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest() == sha256.lower()


def launch_installer(path: Path, popen: Callable[..., Any] = subprocess.Popen) -> None:
    """Start the installer on its own; the caller then quits so it can replace
    the app. The installer starts Ghostblood again when it finishes."""
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    popen([str(path), *INSTALLER_ARGUMENTS], close_fds=True, creationflags=flags)
