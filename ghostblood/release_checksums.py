"""SHA-256 checksums for downloaded tools.

Ghostblood installs executables that it downloads itself, so every one of them
must match a checksum its publisher released. When no checksum can be found the
install is refused rather than trusting the download.
"""

from __future__ import annotations

import hashlib
import re
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable

_HEX64 = re.compile(r"\b([0-9a-fA-F]{64})\b")
_USER_AGENT = "Ghostblood-Reliquary-checksum/1.0"
_MAX_CHECKSUM_BYTES = 1024 * 1024

# Sidecar files publishers use, tried in this order after the API digest.
_SUM_LIST_NAMES = ("sha2-256sums", "sha256sums", "sha256sums.txt", "checksums.txt")


class ChecksumUnavailable(RuntimeError):
    """The publisher released no checksum Ghostblood can verify against."""


class ChecksumMismatch(RuntimeError):
    """The downloaded file does not match its published checksum."""


def unavailable_message(component: str) -> str:
    return (
        f"{component} has no published SHA-256 checksum, so Ghostblood will not "
        "install it. Nothing was changed. Try another release channel, or "
        "install this tool later."
    )


def normalize_digest(raw: str) -> str:
    value = str(raw or "").strip().lower()
    if value.startswith("sha256:"):
        value = value.partition(":")[2]
    return value if re.fullmatch(r"[0-9a-f]{64}", value) else ""


def parse_checksum_text(text: str, filename: str = "") -> str:
    """Return the SHA-256 for ``filename`` from checksum text, or ``""``.

    Accepts ``<hash>  <name>``, ``<hash> *<name>``, ``SHA256 (<name>) = <hash>``
    and a bare single hash. A multi-line list must name the file.
    """
    wanted = Path(filename).name.casefold() if filename else ""
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    for line in lines:
        match = _HEX64.search(line)
        if not match:
            continue
        rest = (line[: match.start()] + " " + line[match.end():]).strip().strip("*()= ")
        names = {Path(token.strip("*()=")).name.casefold() for token in rest.split() if token}
        if wanted and wanted in names:
            return match.group(1).lower()
    if len(lines) == 1:
        match = _HEX64.search(lines[0])
        if match:
            return match.group(1).lower()
    return ""


def fetch_text(url: str, *, timeout: float = 15.0) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read(_MAX_CHECKSUM_BYTES).decode("utf-8", errors="replace")


def checksum_from_release_assets(
    release: dict[str, Any],
    asset_name: str,
    *,
    fetch: Callable[[str], str] = fetch_text,
) -> str:
    """Find the checksum for one release asset.

    Order: the asset's own API ``digest``, a ``<asset>.sha256``/``.sha256sum``
    sidecar, then a combined list such as ``SHA2-256SUMS``.
    """
    assets = [item for item in release.get("assets", []) or [] if isinstance(item, dict)]
    by_name = {str(item.get("name", "")).casefold(): item for item in assets}
    target = by_name.get(asset_name.casefold())
    if target is not None:
        digest = normalize_digest(str(target.get("digest", "")))
        if digest:
            return digest
    candidates: list[tuple[str, str]] = []
    for suffix in (".sha256", ".sha256sum", ".sha256.txt"):
        item = by_name.get((asset_name + suffix).casefold())
        if item is not None:
            candidates.append((str(item.get("browser_download_url", "")), asset_name))
    for name in _SUM_LIST_NAMES:
        item = by_name.get(name)
        if item is not None:
            candidates.append((str(item.get("browser_download_url", "")), asset_name))
    for url, wanted in candidates:
        if not url:
            continue
        try:
            digest = parse_checksum_text(fetch(url), wanted)
        except Exception:
            continue
        if digest:
            return digest
    return ""


def sha256_of_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_file_sha256(path: Path, expected: str, *, component: str = "The download") -> None:
    wanted = normalize_digest(expected)
    if not wanted:
        raise ChecksumUnavailable(unavailable_message(component))
    actual = sha256_of_file(path)
    if actual.lower() != wanted:
        raise ChecksumMismatch(
            f"{component} failed SHA-256 verification and was discarded."
        )
