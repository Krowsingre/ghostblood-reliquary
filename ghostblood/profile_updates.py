from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal

from . import tool_downloads
from .release_checksums import (
    ChecksumUnavailable,
    checksum_from_release_assets,
    normalize_digest,
    unavailable_message,
)
from .dependency_contract import (
    assess_dependency_version,
    dependency_contract,
    require_compatible_version,
    version_at_least,
)
from .profiles import ProfileStore
from .runtime_tools import (
    _probe_version,
    sandbox_profile_dir,
    sandbox_profile_executable,
    sandbox_storage_error,
    sandbox_which,
)
from .update_transaction import UpdateTransaction, publish_last_known_good


PROFILE_CHANNELS: dict[str, tuple[str, ...]] = {
    "yt-dlp": ("stable", "nightly", "master"),
    "gallery-dl": ("stable", "dev"),
}

CHANNEL_LABELS: dict[tuple[str, str], str] = {
    ("yt-dlp", "stable"): "Stable",
    ("yt-dlp", "nightly"): "Nightly",
    ("yt-dlp", "master"): "Master",
    ("gallery-dl", "stable"): "Stable",
    ("gallery-dl", "dev"): "Dev / Nightly",
}

_GITHUB_API = "https://api.github.com/repos/{repository}/releases/latest"
_YTDLP_REPOSITORIES = {
    "stable": "yt-dlp/yt-dlp",
    "nightly": "yt-dlp/yt-dlp-nightly-builds",
    "master": "yt-dlp/yt-dlp-master-builds",
}
_GALLERY_STABLE_CODEBERG_API = (
    "https://codeberg.org/api/v1/repos/mikf/gallery-dl/releases/latest"
)
_GALLERY_STABLE_GITHUB_MIRROR = "mikf/gallery-dl"
_GALLERY_DEV_REPOSITORY = "gdl-org/builds"
_USER_AGENT = "Ghostblood-Reliquary-profile-updater/1.0"


@dataclass(frozen=True)
class ProfileRelease:
    handler: str
    channel: str
    channel_label: str
    version: str
    tag: str
    download_url: str
    sha256: str = ""
    size_bytes: int = 0


@dataclass(frozen=True)
class InstalledProfileState:
    handler: str
    version: str
    channel: str
    channel_label: str
    release_tag: str
    executable: str
    source: str
    compatible: bool = False
    minimum_version: str = ""
    compatibility_message: str = ""


@dataclass(frozen=True)
class ProfileUpdateSnapshot:
    handler: str
    current: InstalledProfileState
    releases: tuple[ProfileRelease, ...]
    errors: tuple[str, ...] = ()

    def release_for(self, channel: str) -> ProfileRelease | None:
        requested = str(channel or "").strip().lower()
        return next((item for item in self.releases if item.channel == requested), None)

    def current_on_latest_channel_release(self) -> bool:
        if not self.current.compatible:
            return False
        if self.current.channel not in PROFILE_CHANNELS.get(self.handler, ()):
            return False
        release = self.release_for(self.current.channel)
        if release is None:
            return False
        return bool(self.current.release_tag and self.current.release_tag == release.tag)


@dataclass(frozen=True)
class ProfileInstallResult:
    handler: str
    channel: str
    version: str
    success: bool
    message: str


@dataclass(frozen=True)
class ProfileInstallProgress:
    handler: str
    channel: str
    channel_label: str
    stage: str
    downloaded_bytes: int
    total_bytes: int
    overall_downloaded_bytes: int
    overall_total_bytes: int

    @property
    def percent(self) -> float | None:
        if self.overall_total_bytes <= 0:
            return None
        return max(0.0, min(100.0, self.overall_downloaded_bytes * 100.0 / self.overall_total_bytes))


def channel_label(handler: str, channel: str) -> str:
    normalized_handler = str(handler or "").strip().lower()
    normalized_channel = str(channel or "").strip().lower()
    return CHANNEL_LABELS.get(
        (normalized_handler, normalized_channel),
        normalized_channel.replace("-", " ").title() or "Bundled",
    )


def profile_update_root(app_data: Path) -> Path:
    """Return the one active sandbox profile root."""
    return Path(app_data) / "runtime" / "profiles"


def profile_runtime_dir(app_data: Path, handler: str) -> Path:
    return sandbox_profile_dir(app_data, handler)


def profile_executable_path(app_data: Path, handler: str) -> Path:
    return sandbox_profile_executable(app_data, handler)


def profile_metadata_path(app_data: Path, handler: str) -> Path:
    return profile_runtime_dir(app_data, handler) / "metadata.json"


def _request(url: str, *, accept: str, method: str | None = None) -> urllib.request.Request:
    return urllib.request.Request(
        url,
        headers={
            "Accept": accept,
            "User-Agent": _USER_AGENT,
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method=method,
    )


def _fetch_json(url: str, *, timeout: float = 15.0) -> dict[str, Any]:
    request = _request(url, accept="application/vnd.github+json")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read()
    value = json.loads(raw.decode("utf-8"))
    if not isinstance(value, dict):
        raise RuntimeError("The release service returned an invalid response.")
    return value


def _normalize_version(tag: str) -> str:
    value = str(tag or "").strip()
    return value[1:] if value.startswith("v") and len(value) > 1 else value


def _asset_from_release(
    release: dict[str, Any],
    *,
    exact_names: tuple[str, ...],
    contains: str,
) -> tuple[str, str, int]:
    assets = release.get("assets", [])
    if not isinstance(assets, list):
        assets = []
    normalized: list[dict[str, Any]] = [item for item in assets if isinstance(item, dict)]
    for exact in exact_names:
        for asset in normalized:
            if str(asset.get("name", "")).casefold() == exact.casefold():
                url = str(asset.get("browser_download_url", "")).strip()
                digest = str(asset.get("digest", "")).strip()
                if url:
                    return url, digest, int(asset.get("size", 0) or 0)
    for asset in normalized:
        name = str(asset.get("name", "")).casefold()
        if contains.casefold() in name and name.endswith(".exe") and "x86" not in name:
            url = str(asset.get("browser_download_url", "")).strip()
            digest = str(asset.get("digest", "")).strip()
            if url:
                return url, digest, int(asset.get("size", 0) or 0)
    raise RuntimeError("No compatible Windows executable was published for this channel.")


def _digest_value(raw: str) -> str:
    value = str(raw or "").strip().lower()
    if value.startswith("sha256:"):
        return value.partition(":")[2]
    return value if len(value) == 64 and all(char in "0123456789abcdef" for char in value) else ""


def _yt_dlp_release(channel: str) -> ProfileRelease:
    repository = _YTDLP_REPOSITORIES[channel]
    release = _fetch_json(_GITHUB_API.format(repository=repository))
    tag = str(release.get("tag_name", "")).strip()
    if not tag:
        raise RuntimeError("yt-dlp did not publish a release tag.")
    url, digest, size_bytes = _asset_from_release(
        release,
        exact_names=("yt-dlp.exe",),
        contains="yt-dlp",
    )
    return ProfileRelease(
        handler="yt-dlp",
        channel=channel,
        channel_label=channel_label("yt-dlp", channel),
        version=_normalize_version(tag),
        tag=tag,
        download_url=url,
        sha256=_digest_value(digest) or checksum_from_release_assets(release, "yt-dlp.exe"),
        size_bytes=size_bytes,
    )


def _gallery_stable_release() -> ProfileRelease:
    release: dict[str, Any] | None = None
    try:
        release = _fetch_json(_GALLERY_STABLE_CODEBERG_API)
    except Exception:
        release = _fetch_json(
            _GITHUB_API.format(repository=_GALLERY_STABLE_GITHUB_MIRROR)
        )
    tag = str((release or {}).get("tag_name", "")).strip()
    if not tag:
        raise RuntimeError("gallery-dl did not publish a stable release tag.")

    url = ""
    digest = ""
    size_bytes = 0
    try:
        url, digest, size_bytes = _asset_from_release(
            release or {},
            exact_names=("gallery-dl.exe",),
            contains="gallery-dl",
        )
    except RuntimeError:
        # gallery-dl moved active releases to Codeberg. The stable standalone
        # executable uses this release-asset path even when the GitHub mirror
        # contains only release metadata.
        url = (
            "https://codeberg.org/mikf/gallery-dl/releases/download/"
            f"{tag}/gallery-dl.exe"
        )

    return ProfileRelease(
        handler="gallery-dl",
        channel="stable",
        channel_label=channel_label("gallery-dl", "stable"),
        version=_normalize_version(tag),
        tag=tag,
        download_url=url,
        sha256=_digest_value(digest)
        or checksum_from_release_assets(release or {}, "gallery-dl.exe"),
        size_bytes=size_bytes,
    )


def _gallery_dev_release() -> ProfileRelease:
    release = _fetch_json(_GITHUB_API.format(repository=_GALLERY_DEV_REPOSITORY))
    tag = str(release.get("tag_name", "")).strip()
    if not tag:
        raise RuntimeError("gallery-dl did not publish a dev/nightly release tag.")
    url, digest, size_bytes = _asset_from_release(
        release,
        exact_names=("gallery-dl.exe",),
        contains="gallery-dl",
    )
    return ProfileRelease(
        handler="gallery-dl",
        channel="dev",
        channel_label=channel_label("gallery-dl", "dev"),
        version=tag,
        tag=tag,
        download_url=url,
        sha256=_digest_value(digest)
        or checksum_from_release_assets(release, "gallery-dl.exe"),
        size_bytes=size_bytes,
    )


def latest_profile_release(handler: str, channel: str) -> ProfileRelease:
    normalized_handler = str(handler or "").strip().lower()
    normalized_channel = str(channel or "").strip().lower()
    if normalized_channel not in PROFILE_CHANNELS.get(normalized_handler, ()):
        raise ValueError(f"Unsupported update channel: {normalized_handler}/{normalized_channel}")
    if normalized_handler == "yt-dlp":
        return _yt_dlp_release(normalized_channel)
    if normalized_handler == "gallery-dl" and normalized_channel == "stable":
        return _gallery_stable_release()
    if normalized_handler == "gallery-dl" and normalized_channel == "dev":
        return _gallery_dev_release()
    raise ValueError(f"Unsupported update channel: {normalized_handler}/{normalized_channel}")


# ---------------------------------------------------------------------------
# Bundled profile: yt-dlp ships inside the application so a first launch works
# offline. The release build writes data/bundled/yt-dlp.exe plus yt-dlp.json
# (version, tag and SHA-256); setup installs from it through the same checks
# as a download.
# ---------------------------------------------------------------------------

_BUNDLED_ROOT: Path | None = None
_BUNDLED_PREFIX = "bundled:"
_FIRST_UPDATE_RETRY_SECONDS = 24 * 3600


def set_bundled_profile_root(root: Path | str | None) -> None:
    global _BUNDLED_ROOT
    _BUNDLED_ROOT = Path(root) if root else None


def bundled_profile_release(handler: str) -> ProfileRelease | None:
    """Describe the copy of ``handler`` shipped with the app, if there is one."""
    root = _BUNDLED_ROOT
    normalized = str(handler or "").strip().lower()
    if root is None or not normalized:
        return None
    try:
        info = json.loads((root / f"{normalized}.json").read_text(encoding="utf-8"))
        file_name = str(info.get("file") or f"{normalized}.exe")
        executable = root / file_name
        digest = normalize_digest(str(info.get("sha256", "")))
        if not digest or not executable.is_file():
            return None
        tag = str(info.get("tag") or info.get("version") or "").strip()
        version = _normalize_version(str(info.get("version") or tag))
        return ProfileRelease(
            handler=normalized,
            channel="stable",
            channel_label=channel_label(normalized, "stable"),
            version=version,
            tag=tag,
            download_url=_BUNDLED_PREFIX + str(executable),
            sha256=digest,
            size_bytes=executable.stat().st_size,
        )
    except (OSError, ValueError, AttributeError):
        return None


def _copy_bundled_file(
    source: Path,
    destination: Path,
    progress_callback: Callable[[int, int], None] | None = None,
) -> str:
    digest = hashlib.sha256()
    total = source.stat().st_size
    copied = 0
    with source.open("rb") as reader, destination.open("wb") as writer:
        while True:
            chunk = reader.read(1024 * 1024)
            if not chunk:
                break
            writer.write(chunk)
            digest.update(chunk)
            copied += len(chunk)
            if progress_callback is not None:
                progress_callback(copied, total)
    try:
        os.chmod(destination, source.stat().st_mode | 0o700)
    except OSError:
        pass
    return digest.hexdigest()


def refresh_bundled_profile(app_data: Path, handler: str = "yt-dlp") -> ProfileInstallResult | None:
    """After a first install from the bundled copy, install a newer release.

    Runs at most once a day while the installed copy is still the bundled one,
    and never disturbs a working install: a failed update keeps the bundled copy.
    """
    metadata = _read_metadata(app_data, handler)
    if not str(metadata.get("download_url", "")).startswith(_BUNDLED_PREFIX):
        return None
    marker = profile_runtime_dir(app_data, handler) / "first-update-check.json"
    try:
        last = float(json.loads(marker.read_text(encoding="utf-8")).get("checked_at", 0))
    except (OSError, ValueError, AttributeError):
        last = 0.0
    if time.time() - last < _FIRST_UPDATE_RETRY_SECONDS:
        return None
    try:
        marker.write_text(json.dumps({"checked_at": time.time()}), encoding="utf-8")
    except OSError:
        pass
    try:
        latest = latest_profile_release(handler, "stable")
    except Exception:
        return None
    installed = probe_profile_executable(profile_executable_path(app_data, handler))
    if not installed or not latest.version or latest.version == installed:
        return None
    if not version_at_least(latest.version, installed):
        return None
    # Same transactional path as a Settings update: journal, Last Known Good
    # copy and rollback, so a failed refresh leaves the working copy intact.
    results = install_profile_set(app_data, (latest,))
    return results[0] if results else None


def _read_metadata(app_data: Path, handler: str) -> dict[str, Any]:
    path = profile_metadata_path(app_data, handler)
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def probe_profile_executable(executable: str | Path, *, timeout: float = 10.0) -> str:
    path = str(executable)
    if not path:
        return ""
    # Shares runtime_tools' cached probe, keyed by the file's identity, so a
    # freshly staged or replaced executable is always probed again.
    return _probe_version(Path(path), "--version", timeout=timeout)


def installed_profile_state(app_data: Path, handler: str) -> InstalledProfileState:
    normalized = str(handler or "").strip().lower()
    resolved = sandbox_which(normalized, app_data=app_data) or ""
    version = probe_profile_executable(resolved) if resolved else ""
    metadata = _read_metadata(app_data, normalized)
    compatibility = assess_dependency_version(normalized, version)

    if resolved and version:
        channel = str(metadata.get("channel", "")).strip().lower()
        if channel not in PROFILE_CHANNELS.get(normalized, ()):
            channel = "custom"
        release_tag = str(metadata.get("release_tag", "")).strip()
        source = "sandbox"
    else:
        channel = "unavailable"
        release_tag = ""
        source = "invalid-sandbox" if resolved else "unavailable"

    label = "Unavailable" if channel == "unavailable" else (
        "Installed" if channel == "custom" else channel_label(normalized, channel)
    )
    return InstalledProfileState(
        handler=normalized,
        version=version or "unknown",
        channel=channel,
        channel_label=label,
        release_tag=release_tag,
        executable=resolved,
        source=source,
        compatible=compatibility.compatible,
        minimum_version=compatibility.minimum_version,
        compatibility_message=compatibility.reason,
    )


def check_profile_updates(app_data: Path) -> tuple[ProfileUpdateSnapshot, ...]:
    snapshots: list[ProfileUpdateSnapshot] = []
    for handler, channels in PROFILE_CHANNELS.items():
        current = installed_profile_state(app_data, handler)
        releases: list[ProfileRelease] = []
        errors: list[str] = []
        for channel in channels:
            try:
                releases.append(latest_profile_release(handler, channel))
            except Exception as exc:
                errors.append(f"{channel_label(handler, channel)}: {exc}")
        snapshots.append(
            ProfileUpdateSnapshot(
                handler=handler,
                current=current,
                releases=tuple(releases),
                errors=tuple(errors),
            )
        )
    return tuple(snapshots)


def _remote_content_length(url: str, *, timeout: float = 15.0) -> int:
    try:
        request = _request(url, accept="application/octet-stream", method="HEAD")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return max(0, int(response.headers.get("Content-Length", "0") or 0))
    except Exception:
        return 0


def _download_file(
    url: str,
    destination: Path,
    *,
    timeout: float = 45.0,
    expected_size: int = 0,
    progress_callback: Callable[[int, int], None] | None = None,
    attempts: int = 3,
) -> str:
    last_error: Exception | None = None
    for attempt in range(max(1, int(attempts))):
        digest = hashlib.sha256()
        downloaded = 0
        total = max(0, int(expected_size))
        try:
            request = _request(url, accept="application/octet-stream")
            with urllib.request.urlopen(request, timeout=timeout) as response, destination.open("wb") as handle:
                reported_size = max(0, int(response.headers.get("Content-Length", "0") or 0))
                total = max(0, int(expected_size or reported_size))
                if progress_callback is not None:
                    progress_callback(0, total)
                while True:
                    tool_downloads.check()  # GB-021: quitting stops a download at once
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
                    digest.update(chunk)
                    downloaded += len(chunk)
                    if progress_callback is not None:
                        progress_callback(downloaded, total)
            if total > 0 and downloaded != total:
                raise RuntimeError(
                    f"The downloaded update was incomplete ({downloaded} of {total} bytes)."
                )
            return digest.hexdigest()
        except Exception as exc:
            last_error = exc
            try:
                destination.unlink(missing_ok=True)
            except OSError:
                pass
            if isinstance(exc, tool_downloads.DownloadCancelled):
                raise
            if attempt + 1 >= max(1, int(attempts)):
                break
            time.sleep(0.35 * (2 ** attempt))
    raise RuntimeError(f"The profile download failed after retrying: {last_error}") from last_error


def _write_metadata(app_data: Path, release: ProfileRelease, program_version: str) -> None:
    directory = profile_runtime_dir(app_data, release.handler)
    directory.mkdir(parents=True, exist_ok=True)
    path = profile_metadata_path(app_data, release.handler)
    temporary = path.with_suffix(".tmp")
    payload = {
        "handler": release.handler,
        "channel": release.channel,
        "channel_label": release.channel_label,
        "release_tag": release.tag,
        "release_version": release.version,
        "program_version": program_version,
        "minimum_compatible_version": dependency_contract(release.handler).minimum_version,
        "download_url": release.download_url,
    }
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def install_profile_release(
    app_data: Path,
    release: ProfileRelease,
    *,
    expected_size: int = 0,
    progress_callback: Callable[[str, int, int], None] | None = None,
) -> ProfileInstallResult:
    storage_error = sandbox_storage_error(app_data)
    if storage_error:
        return ProfileInstallResult(
            handler=release.handler,
            channel=release.channel,
            version="",
            success=False,
            message=storage_error,
        )
    directory = profile_runtime_dir(app_data, release.handler)
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return ProfileInstallResult(
            handler=release.handler,
            channel=release.channel,
            version="",
            success=False,
            message=f"Ghostblood could not prepare the profile sandbox: {exc}",
        )
    final = profile_executable_path(app_data, release.handler)
    suffix = ".exe" if os.name == "nt" else ""
    previous = directory / f"{release.handler}.previous{suffix}"

    try:
        fd, staged_name = tempfile.mkstemp(
            prefix=f".{release.handler}-",
            suffix=suffix,
            dir=str(directory),
        )
        os.close(fd)
    except OSError as exc:
        return ProfileInstallResult(
            handler=release.handler,
            channel=release.channel,
            version="",
            success=False,
            message=f"Ghostblood could not stage the profile update: {exc}",
        )
    staged = Path(staged_name)
    # Only an activated update may touch ``final``. Everything before
    # activation (download, checksum, size, version probe, backup) leaves the
    # working executable exactly as it was.
    backup_created = False
    activated = False
    try:
        if not normalize_digest(release.sha256):
            raise ChecksumUnavailable(
                unavailable_message(f"{release.handler} {release.version}")
            )
        if progress_callback is not None:
            progress_callback("downloading", 0, max(0, int(expected_size)))
        report_copy = (
            (lambda downloaded, total: progress_callback("downloading", downloaded, total))
            if progress_callback is not None
            else None
        )
        if release.download_url.startswith(_BUNDLED_PREFIX):
            actual_digest = _copy_bundled_file(
                Path(release.download_url[len(_BUNDLED_PREFIX):]), staged, report_copy
            )
        else:
            actual_digest = _download_file(
                release.download_url,
                staged,
                expected_size=expected_size,
                progress_callback=report_copy,
            )
        if staged.stat().st_size < 64 * 1024:
            raise RuntimeError("The downloaded update is unexpectedly small.")
        if progress_callback is not None:
            final_size = staged.stat().st_size
            progress_callback("verifying", final_size, max(int(expected_size), final_size))
        if actual_digest.lower() != normalize_digest(release.sha256):
            raise RuntimeError("The downloaded update failed SHA-256 verification.")

        program_version = probe_profile_executable(staged, timeout=20.0)
        if not program_version:
            raise RuntimeError("The downloaded executable failed its version check.")
        require_compatible_version(release.handler, program_version)

        try:
            previous.unlink(missing_ok=True)
        except OSError:
            pass
        if progress_callback is not None:
            final_size = staged.stat().st_size
            progress_callback("activating", final_size, max(int(expected_size), final_size))
        if final.exists():
            os.replace(final, previous)
            backup_created = True
        os.replace(staged, final)
        activated = True

        active_version = probe_profile_executable(final, timeout=20.0)
        if not active_version:
            raise RuntimeError("The installed executable failed its activation check.")
        require_compatible_version(release.handler, active_version)
        _write_metadata(app_data, release, active_version)
        return ProfileInstallResult(
            handler=release.handler,
            channel=release.channel,
            version=active_version,
            success=True,
            message=f"{release.handler} is now using {release.channel_label} {active_version}.",
        )
    except Exception as exc:
        try:
            if activated:
                # The staged file replaced ``final`` and then failed its
                # activation check (or metadata could not be written).
                if backup_created and previous.exists():
                    os.replace(previous, final)
                else:
                    # First install: nothing older to restore.
                    final.unlink(missing_ok=True)
            elif backup_created and previous.exists() and not final.exists():
                # The backup move happened but activation did not.
                os.replace(previous, final)
        except OSError:
            pass
        return ProfileInstallResult(
            handler=release.handler,
            channel=release.channel,
            version="",
            success=False,
            message=str(exc),
        )
    finally:
        try:
            staged.unlink(missing_ok=True)
        except OSError:
            pass


class ProfileUpdateCheckWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, app_data: Path, parent=None) -> None:
        super().__init__(parent)
        self.app_data = Path(app_data)

    def run(self) -> None:
        try:
            snapshots = check_profile_updates(self.app_data)
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        self.completed.emit(snapshots)


def _rolled_back_results(
releases: tuple[ProfileRelease, ...],
results: list[ProfileInstallResult],
    *,
    failure_message: str,
) -> tuple[ProfileInstallResult, ...]:
    by_handler = {item.handler: item for item in results}
    rolled_back: list[ProfileInstallResult] = []
    for release in releases:
        current = by_handler.get(release.handler)
        if current is not None and not current.success:
            message = f"{current.message} No selected profile changes were kept."
        elif current is not None:
            message = (
                f"{release.handler} was updated successfully, but the selected profile "
                f"update set was rolled back because {failure_message}"
            )
        else:
            message = (
                f"{release.handler} was not installed because the selected profile "
                f"update set was rolled back because {failure_message}"
            )
        rolled_back.append(
            ProfileInstallResult(
                handler=release.handler,
                channel=release.channel,
                version="",
                success=False,
                message=message,
            )
        )
    return tuple(rolled_back)


def install_profile_set(
    app_data: Path,
    releases: tuple[ProfileRelease, ...],
    *,
    progress_callback: Callable[["ProfileInstallProgress"], None] | None = None,
) -> tuple[ProfileInstallResult, ...]:
    """Install one or more profile releases under a single update transaction.

    Every caller (the Settings update worker and the automatic bundled-profile
    refresh) goes through here, so a failure anywhere rolls the executables,
    metadata and registry back together and the Last Known Good copy is kept.
    """
    app_data = Path(app_data)
    releases = tuple(releases)

    def emit_progress(value) -> None:
        if progress_callback is not None:
            progress_callback(value)

    sizes = [max(0, int(item.size_bytes)) for item in releases]
    for index, release in enumerate(releases):
        if sizes[index] <= 0:
            sizes[index] = _remote_content_length(release.download_url)

    registry = app_data / "profiles" / "profiles.json"
    transaction_targets: list[Path] = [registry]
    known_good_targets: list[Path] = []
    preexisting_verified: set[str] = set()
    for release in releases:
        executable = profile_executable_path(app_data, release.handler)
        metadata = profile_metadata_path(app_data, release.handler)
        transaction_targets.extend((executable, metadata))
        state = installed_profile_state(app_data, release.handler)
        if executable.is_file() and state.compatible:
            preexisting_verified.add(release.handler)
            known_good_targets.append(executable)
            if metadata.is_file():
                known_good_targets.append(metadata)

    if known_good_targets:
        try:
            publish_last_known_good(
                app_data,
                known_good_targets,
                label="profiles-before-update",
            )
        except Exception as exc:
            failures = tuple(
                ProfileInstallResult(
                    handler=release.handler,
                    channel=release.channel,
                    version="",
                    success=False,
                    message=f"Ghostblood could not preserve Last Known Good profile state: {exc}",
                )
                for release in releases
            )
            return failures

    transaction = UpdateTransaction(
        app_data,
        transaction_targets,
        label="profile-update-set",
    )
    try:
        transaction.begin()
    except Exception as exc:
        failures = tuple(
            ProfileInstallResult(
                handler=release.handler,
                channel=release.channel,
                version="",
                success=False,
                message=f"Ghostblood could not prepare transactional profile rollback: {exc}",
            )
            for release in releases
        )
        return failures

    results: list[ProfileInstallResult] = []
    failure_message = ""
    try:
        for index, release in enumerate(releases):
            def report(stage: str, downloaded: int, total: int, *, slot=index, item=release) -> None:
                measured_total = max(0, int(total))
                if measured_total > 0 and sizes[slot] <= 0:
                    sizes[slot] = measured_total
                all_known = bool(sizes) and all(size > 0 for size in sizes)
                overall_total = sum(sizes) if all_known else 0
                prior = sum(sizes[:slot]) if all(size > 0 for size in sizes[:slot]) else 0
                overall_downloaded = prior + max(0, int(downloaded))
                if overall_total > 0:
                    overall_downloaded = min(overall_downloaded, overall_total)
                emit_progress(
                    ProfileInstallProgress(
                        handler=item.handler,
                        channel=item.channel,
                        channel_label=item.channel_label,
                        stage=str(stage),
                        downloaded_bytes=max(0, int(downloaded)),
                        total_bytes=max(0, int(measured_total or sizes[slot])),
                        overall_downloaded_bytes=max(0, int(overall_downloaded)),
                        overall_total_bytes=max(0, int(overall_total)),
                    )
                )

            result = install_profile_release(
                app_data,
                release,
                expected_size=sizes[index],
                progress_callback=report,
            )
            results.append(result)
            if not result.success:
                failure_message = result.message or f"{release.handler} could not be installed."
                break

        if not failure_message:
            try:
                store = ProfileStore(registry)
                for release in releases:
                    store.ensure_handler(release.handler)
            except Exception as exc:
                failure_message = f"the profile registry could not be committed: {exc}"

        if failure_message:
            try:
                transaction.rollback()
            except Exception as exc:
                failure_message = f"{failure_message}; rollback also failed: {exc}"
            return _rolled_back_results(releases, results, failure_message=failure_message)

        transaction.commit()

        # New profiles have no older executable to preserve. Once verified,
        # seed their current executable and metadata as the first LKG copy.
        first_good: list[Path] = []
        for release in releases:
            if release.handler in preexisting_verified:
                continue
            executable = profile_executable_path(app_data, release.handler)
            metadata = profile_metadata_path(app_data, release.handler)
            state = installed_profile_state(app_data, release.handler)
            if executable.is_file() and state.compatible:
                first_good.append(executable)
                if metadata.is_file():
                    first_good.append(metadata)
        if first_good:
            try:
                publish_last_known_good(
                    app_data,
                    first_good,
                    label="profile-first-verified-install",
                )
            except OSError:
                # No previous verified executable exists for a first
                # install. Keep the committed profile active; its next
                # update will capture it before any replacement occurs.
                pass
        return tuple(results)
    except Exception as exc:
        if transaction.active:
            try:
                transaction.rollback()
            except Exception as rollback_exc:
                exc = RuntimeError(f"{exc}; rollback also failed: {rollback_exc}")
        return _rolled_back_results(releases, results, failure_message=str(exc))


class ProfileUpdateInstallWorker(QThread):
    completed = Signal(object)
    progress = Signal(object)

    def __init__(self, app_data: Path, releases: tuple[ProfileRelease, ...], parent=None) -> None:
        super().__init__(parent)
        self.app_data = Path(app_data)
        self.releases = tuple(releases)

    def run(self) -> None:
        try:
            results = install_profile_set(
                self.app_data, self.releases, progress_callback=self.progress.emit
            )
        except Exception as exc:  # always deliver a terminal result
            results = _rolled_back_results(self.releases, [], failure_message=str(exc))
        self.completed.emit(results)
