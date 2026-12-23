from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from PySide6.QtCore import QThread, Signal

from . import tool_downloads
from .release_checksums import (
    ChecksumUnavailable,
    checksum_from_release_assets,
    fetch_text as fetch_checksum_text,
    parse_checksum_text,
    unavailable_message,
    verify_file_sha256,
)
from .dependency_contract import (
    DEPENDENCY_CONTRACTS,
    assess_dependency_version,
    require_compatible_version,
)
from .profile_updates import (
    PROFILE_CHANNELS,
    ProfileInstallResult,
    bundled_profile_release,
    install_profile_release,
    installed_profile_state,
    latest_profile_release,
    probe_profile_executable,
    profile_executable_path,
    profile_metadata_path,
)
from .profiles import ProfileStore, SUPPORTED_HANDLERS
from .runtime_tools import (
    _probe_version,
    configure_sandbox_runtime,
    sandbox_profile_dir,
    sandbox_storage_error,
    sandbox_tool_executable,
    sandbox_tools_root,
)
from .update_transaction import UpdateTransaction, publish_last_known_good


_REQUIRED_RUNTIME_TOOLS = tuple(
    name for name, contract in DEPENDENCY_CONTRACTS.items() if contract.kind == "runtime"
)
_DENO_RELEASE_API = "https://api.github.com/repos/denoland/deno/releases/latest"
_DENO_WINDOWS_ASSET = "deno-x86_64-pc-windows-msvc.zip"
_FFMPEG_WINDOWS_ZIP = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
_USER_AGENT = "Ghostblood-Reliquary-runtime-setup/1.0"


@dataclass(frozen=True)
class RuntimeDependencyState:
    name: str
    executable: str
    available: bool
    version: str = ""
    compatible: bool = False
    minimum_version: str = ""
    compatibility_message: str = ""


@dataclass(frozen=True)
class RuntimeInstallResult:
    success: bool
    message: str
    installed: tuple[str, ...] = ()


@dataclass(frozen=True)
class RuntimeInstallProgress:
    stage: str
    component: str
    downloaded_bytes: int
    total_bytes: int
    overall_downloaded_bytes: int
    overall_total_bytes: int

    @property
    def percent(self) -> float | None:
        if self.overall_total_bytes <= 0:
            return None
        return max(
            0.0,
            min(100.0, self.overall_downloaded_bytes * 100.0 / self.overall_total_bytes),
        )


def _run_version(path: Path, name: str, timeout: float = 10.0) -> str:
    # Shares runtime_tools' cached probe, which is keyed by the file's identity,
    # so a freshly staged or replaced executable is always probed again.
    argument = "-version" if name in {"ffmpeg", "ffprobe"} else "--version"
    return _probe_version(path, argument, timeout=timeout)


def runtime_dependency_states(app_data: Path) -> tuple[RuntimeDependencyState, ...]:
    configure_sandbox_runtime(app_data)
    states: list[RuntimeDependencyState] = []
    for name in _REQUIRED_RUNTIME_TOOLS:
        path = sandbox_tool_executable(app_data, name)
        version = _run_version(path, name) if path.is_file() else ""
        compatibility = assess_dependency_version(name, version)
        states.append(
            RuntimeDependencyState(
                name=name,
                executable=str(path),
                available=compatibility.available,
                version=version,
                compatible=compatibility.compatible,
                minimum_version=compatibility.minimum_version,
                compatibility_message=compatibility.reason,
            )
        )
    return tuple(states)


def missing_runtime_dependencies(app_data: Path) -> tuple[str, ...]:
    return tuple(item.name for item in runtime_dependency_states(app_data) if not item.compatible)


def _request(url: str, *, accept: str = "application/octet-stream", method: str | None = None) -> urllib.request.Request:
    return urllib.request.Request(
        url,
        headers={"Accept": accept, "User-Agent": _USER_AGENT},
        method=method,
    )


def _json(url: str, timeout: float = 20.0) -> dict[str, Any]:
    with urllib.request.urlopen(_request(url, accept="application/vnd.github+json"), timeout=timeout) as response:
        value = json.loads(response.read().decode("utf-8"))
    if not isinstance(value, dict):
        raise RuntimeError("The runtime release service returned invalid data.")
    return value


def _content_length(url: str, timeout: float = 20.0) -> int:
    try:
        with urllib.request.urlopen(_request(url, method="HEAD"), timeout=timeout) as response:
            return max(0, int(response.headers.get("Content-Length", "0") or 0))
    except Exception:
        return 0


def _deno_release() -> tuple[str, int, str, str]:
    payload = _json(_DENO_RELEASE_API)
    version = str(payload.get("tag_name", "")).strip().lstrip("v")
    assets = payload.get("assets", [])
    if not isinstance(assets, list):
        assets = []
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        if str(asset.get("name", "")).casefold() != _DENO_WINDOWS_ASSET.casefold():
            continue
        url = str(asset.get("browser_download_url", "")).strip()
        if url:
            digest = checksum_from_release_assets(payload, _DENO_WINDOWS_ASSET)
            if not digest:
                raise ChecksumUnavailable(unavailable_message(f"Deno {version}"))
            return url, max(0, int(asset.get("size", 0) or 0)), version, digest
    raise RuntimeError("Deno did not publish the expected Windows runtime archive.")


def _ffmpeg_checksum() -> str:
    """FFmpeg's publisher releases a ``.sha256`` file beside the archive."""
    try:
        digest = parse_checksum_text(
            fetch_checksum_text(_FFMPEG_WINDOWS_ZIP + ".sha256"),
            Path(_FFMPEG_WINDOWS_ZIP).name,
        )
    except Exception:
        digest = ""
    if not digest:
        raise ChecksumUnavailable(unavailable_message("FFmpeg"))
    return digest


def _download(
    url: str,
    destination: Path,
    *,
    expected_size: int,
    callback: Callable[[int, int], None] | None,
    timeout: float = 60.0,
    attempts: int = 3,
) -> None:
    last_error: Exception | None = None
    for attempt in range(max(1, int(attempts))):
        downloaded = 0
        total = max(0, int(expected_size))
        try:
            with urllib.request.urlopen(_request(url), timeout=timeout) as response, destination.open("wb") as handle:
                reported = max(0, int(response.headers.get("Content-Length", "0") or 0))
                total = max(0, int(expected_size or reported))
                if callback is not None:
                    callback(0, total)
                while True:
                    tool_downloads.check()  # GB-021: quitting stops a download at once
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
                    downloaded += len(chunk)
                    if callback is not None:
                        callback(downloaded, total)
            if total > 0 and downloaded != total:
                raise RuntimeError(
                    f"The runtime download was incomplete ({downloaded} of {total} bytes)."
                )
            return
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
    raise RuntimeError(f"The runtime download failed after retrying: {last_error}") from last_error


def _extract_named(archive: Path, filename: str, destination: Path) -> None:
    with zipfile.ZipFile(archive) as bundle:
        member = next(
            (
                item
                for item in bundle.infolist()
                if not item.is_dir() and Path(item.filename).name.casefold() == filename.casefold()
            ),
            None,
        )
        if member is None:
            raise RuntimeError(f"The runtime archive did not contain {filename}.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        with bundle.open(member) as source, destination.open("wb") as target:
            shutil.copyfileobj(source, target)


def install_runtime_dependencies(
    app_data: Path,
    *,
    progress_callback: Callable[[RuntimeInstallProgress], None] | None = None,
    tools: Iterable[str] | None = None,
) -> RuntimeInstallResult:
    """Install Ghostblood's required media tools into its private sandbox.

    This is the same primitive intended for Initial Setup and for repairing an
    older installation. No tool is installed globally and no system copy is used.
    """
    if os.name != "nt":
        return RuntimeInstallResult(
            success=False,
            message="Ghostblood's automatic private runtime installer currently targets Windows.",
        )

    storage_error = sandbox_storage_error(app_data)
    if storage_error:
        return RuntimeInstallResult(success=False, message=storage_error)

    configure_sandbox_runtime(app_data)
    missing = set(missing_runtime_dependencies(app_data))
    if tools is not None:
        missing &= {str(name) for name in tools}
    if not missing:
        return RuntimeInstallResult(True, "Ghostblood's private runtime is complete.")

    tools_root = sandbox_tools_root(app_data)
    try:
        tools_root.mkdir(parents=True, exist_ok=True)
        stage_root = Path(
            tempfile.mkdtemp(prefix=".runtime-setup-", dir=str(tools_root.parent))
        )
    except OSError as exc:
        return RuntimeInstallResult(
            success=False,
            message=f"Ghostblood could not prepare the private runtime sandbox: {exc}",
        )
    backups: dict[str, Path] = {}
    activated: list[str] = []
    staged_tools: dict[str, Path] = {}
    transaction: UpdateTransaction | None = None
    preexisting_verified: set[str] = set()

    try:
        downloads: list[tuple[str, str, int, tuple[str, ...], str]] = []
        deno_version = ""
        if "deno" in missing:
            deno_url, deno_size, deno_version, deno_sha = _deno_release()
            downloads.append(("Deno", deno_url, deno_size, ("deno",), deno_sha))
        if {"ffmpeg", "ffprobe"} & missing:
            downloads.append(
                (
                    "FFmpeg",
                    _FFMPEG_WINDOWS_ZIP,
                    _content_length(_FFMPEG_WINDOWS_ZIP),
                    ("ffmpeg", "ffprobe"),
                    _ffmpeg_checksum(),
                )
            )

        known_sizes = [max(0, int(item[2])) for item in downloads]
        all_known = bool(known_sizes) and all(size > 0 for size in known_sizes)
        overall_total = sum(known_sizes) if all_known else 0
        completed_before = 0

        for index, (label, url, expected, members, expected_sha) in enumerate(downloads):
            archive = stage_root / f"{label.casefold()}.zip"

            def report(downloaded: int, total: int, *, slot=index, component=label) -> None:
                nonlocal overall_total
                measured = max(0, int(total))
                if known_sizes[slot] <= 0 and measured > 0:
                    known_sizes[slot] = measured
                    if all(size > 0 for size in known_sizes):
                        overall_total = sum(known_sizes)
                prior = sum(known_sizes[:slot]) if all(size > 0 for size in known_sizes[:slot]) else completed_before
                overall_downloaded = prior + max(0, int(downloaded))
                if overall_total > 0:
                    overall_downloaded = min(overall_downloaded, overall_total)
                if progress_callback is not None:
                    progress_callback(
                        RuntimeInstallProgress(
                            stage="downloading",
                            component=component,
                            downloaded_bytes=max(0, int(downloaded)),
                            total_bytes=max(0, int(measured or known_sizes[slot])),
                            overall_downloaded_bytes=max(0, int(overall_downloaded)),
                            overall_total_bytes=max(0, int(overall_total)),
                        )
                    )

            _download(url, archive, expected_size=expected, callback=report)
            if progress_callback is not None:
                progress_callback(
                    RuntimeInstallProgress(
                        stage="verifying",
                        component=label,
                        downloaded_bytes=0,
                        total_bytes=0,
                        overall_downloaded_bytes=max(0, int(overall_total)),
                        overall_total_bytes=max(0, int(overall_total)),
                    )
                )
            try:
                verify_file_sha256(archive, expected_sha, component=label)
            except Exception:
                archive.unlink(missing_ok=True)
                raise
            completed_before += max(0, int(known_sizes[index]))
            for member in members:
                staged = stage_root / (f"{member}.exe")
                _extract_named(archive, f"{member}.exe", staged)
                staged_tools[member] = staged

        # Validate every staged executable before replacing a working runtime.
        for name, staged in staged_tools.items():
            if progress_callback is not None:
                progress_callback(
                    RuntimeInstallProgress(
                        stage="verifying",
                        component=name,
                        downloaded_bytes=0,
                        total_bytes=0,
                        overall_downloaded_bytes=overall_total,
                        overall_total_bytes=overall_total,
                    )
                )
            staged_version = _run_version(staged, name, timeout=20.0)
            if not staged_version:
                raise RuntimeError(f"The downloaded {name} executable failed its version check.")
            require_compatible_version(name, staged_version)

        # Publish only verified active components as Last Known Good before any
        # mutation, then protect every activation target with one durable
        # transaction snapshot. A crash or later activation failure can restore
        # the exact pre-update tool set instead of leaving a mixed runtime.
        known_good_targets: list[Path] = []
        transaction_targets: list[Path] = []
        for name in staged_tools:
            final = sandbox_tool_executable(app_data, name)
            transaction_targets.append(final)
            current_version = _run_version(final, name, timeout=20.0) if final.is_file() else ""
            if assess_dependency_version(name, current_version).compatible:
                preexisting_verified.add(name)
                known_good_targets.append(final)
        metadata = tools_root / "metadata.json"
        transaction_targets.append(metadata)
        if metadata.is_file() and preexisting_verified:
            known_good_targets.append(metadata)
        if known_good_targets:
            publish_last_known_good(
                app_data,
                known_good_targets,
                label="runtime-before-update",
            )

        transaction = UpdateTransaction(
            app_data,
            transaction_targets,
            label="runtime-dependency-update",
        ).begin()

        for name, staged in staged_tools.items():
            final = sandbox_tool_executable(app_data, name)
            previous = final.with_name(f"{final.stem}.previous{final.suffix}")
            previous.unlink(missing_ok=True)
            if final.exists():
                os.replace(final, previous)
                backups[name] = previous
            os.replace(staged, final)
            activated.append(name)

        for name in activated:
            final = sandbox_tool_executable(app_data, name)
            active_version = _run_version(final, name, timeout=20.0)
            if not active_version:
                raise RuntimeError(f"The activated {name} runtime failed its version check.")
            require_compatible_version(name, active_version)

        versions = {
            name: _run_version(sandbox_tool_executable(app_data, name), name, timeout=20.0)
            for name in _REQUIRED_RUNTIME_TOOLS
            if sandbox_tool_executable(app_data, name).is_file()
        }
        metadata_tmp = tools_root / "metadata.tmp"
        metadata_tmp.write_text(
            json.dumps(
                {
                    "managed_by": "Ghostblood Reliquary",
                    "mode": "private-sandbox",
                    "deno_release": deno_version,
                    "versions": versions,
                    "compatibility_contract": {
                        name: DEPENDENCY_CONTRACTS[name].minimum_version
                        for name in _REQUIRED_RUNTIME_TOOLS
                    },
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        os.replace(metadata_tmp, metadata)
        if transaction is not None:
            transaction.commit()

        # A component with no prior verified copy has no older rollback state.
        # Seed its first verified installation as Last Known Good so later
        # corruption still has a verified recovery source.
        first_good_targets = [
            sandbox_tool_executable(app_data, name)
            for name in activated
            if name not in preexisting_verified
        ]
        if first_good_targets:
            first_good_targets.append(metadata)
            try:
                publish_last_known_good(
                    app_data,
                    first_good_targets,
                    label="runtime-first-verified-install",
                )
            except OSError:
                # There is no older component to roll back to on a first
                # install. The verified active runtime remains authoritative;
                # a later update will refresh its LKG copy before mutation.
                pass
        return RuntimeInstallResult(
            True,
            "Ghostblood's private runtime is ready.",
            tuple(activated),
        )
    except Exception as exc:
        rolled_back = False
        if transaction is not None and transaction.active:
            try:
                transaction.rollback()
                rolled_back = True
            except Exception:
                rolled_back = False
        if not rolled_back:
            for name in reversed(activated):
                final = sandbox_tool_executable(app_data, name)
                backup = backups.get(name)
                try:
                    final.unlink(missing_ok=True)
                    if backup is not None and backup.exists():
                        os.replace(backup, final)
                except OSError:
                    pass
        return RuntimeInstallResult(False, str(exc), tuple(activated))
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)


@dataclass(frozen=True)
class InitialSetupAssessment:
    complete: bool
    ready_handlers: tuple[str, ...]
    registered_handlers: tuple[str, ...]
    missing_handlers: tuple[str, ...]
    missing_runtime_tools: tuple[str, ...]
    incompatible_handlers: tuple[str, ...] = ()
    incompatible_runtime_tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class InitialSetupProgress:
    phase: str
    component: str
    message: str
    percent: float


@dataclass(frozen=True)
class InitialSetupResult:
    success: bool
    message: str
    assessment: InitialSetupAssessment
    runtime_result: RuntimeInstallResult
    profile_results: tuple[ProfileInstallResult, ...] = ()
    state_file: Path | None = None


def initial_setup_state_path(app_data: Path | str) -> Path:
    return Path(app_data) / "setup" / "initial-setup.json"


def _write_initial_setup_state(app_data: Path, payload: dict[str, object]) -> Path:
    path = initial_setup_state_path(app_data)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)
    return path


def _setup_state_payload(
    *,
    status: str,
    message: str,
    assessment: InitialSetupAssessment,
) -> dict[str, object]:
    return {
        "schema_version": 2,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "status": str(status),
        "message": str(message),
        "ready_handlers": list(assessment.ready_handlers),
        "registered_handlers": list(assessment.registered_handlers),
        "missing_handlers": list(assessment.missing_handlers),
        "missing_runtime_tools": list(assessment.missing_runtime_tools),
        "incompatible_handlers": list(assessment.incompatible_handlers),
        "incompatible_runtime_tools": list(assessment.incompatible_runtime_tools),
    }


def assess_initial_setup(app_data: Path, profiles_file: Path) -> InitialSetupAssessment:
    """Describe whether the current product sandbox still needs Initial Setup.

    Completion is component-derived rather than trusting a marker file. This
    means a missing/corrupt component automatically re-enters setup even when a
    previous run had reached Complete, while a fully prepared existing test
    sandbox is accepted without downloading the same components again.
    """
    app_data = Path(app_data)
    profiles_file = Path(profiles_file)
    try:
        configure_sandbox_runtime(app_data)
    except Exception:
        # Startup bootstrap owns fatal transaction/runtime publication errors.
        # Assessment remains conservative when called independently.
        pass

    try:
        profile_states = {
            handler: installed_profile_state(app_data, handler)
            for handler in SUPPORTED_HANDLERS
        }
    except Exception:
        profile_states = {}
    ready_handlers = tuple(
        handler
        for handler in SUPPORTED_HANDLERS
        if profile_states.get(handler) is not None
        and profile_states[handler].compatible
    )
    incompatible_handlers = tuple(
        handler
        for handler in SUPPORTED_HANDLERS
        if profile_states.get(handler) is not None
        and profile_states[handler].version != "unknown"
        and not profile_states[handler].compatible
    )
    try:
        registered_handlers = tuple(
            profile.handler for profile in ProfileStore(profiles_file).load()
            if profile.handler in SUPPORTED_HANDLERS
        )
    except Exception:
        registered_handlers = ()

    missing_handlers = tuple(
        handler
        for handler in SUPPORTED_HANDLERS
        if handler not in ready_handlers or handler not in registered_handlers
    )
    try:
        runtime_states = runtime_dependency_states(app_data)
        missing_tools = tuple(item.name for item in runtime_states if not item.compatible)
        incompatible_tools = tuple(
            item.name for item in runtime_states if item.available and not item.compatible
        )
    except Exception:
        missing_tools = tuple(_REQUIRED_RUNTIME_TOOLS)
        incompatible_tools = ()

    complete = not missing_handlers and not missing_tools
    return InitialSetupAssessment(
        complete=complete,
        ready_handlers=tuple(sorted(ready_handlers)),
        registered_handlers=tuple(sorted(set(registered_handlers))),
        missing_handlers=missing_handlers,
        missing_runtime_tools=missing_tools,
        incompatible_handlers=tuple(sorted(incompatible_handlers)),
        incompatible_runtime_tools=tuple(sorted(incompatible_tools)),
    )


def record_existing_initial_setup_state(
    app_data: Path,
    assessment: InitialSetupAssessment,
) -> Path | None:
    """Persist a Complete marker for an already-complete current sandbox."""
    if not assessment.complete:
        return None
    try:
        return _write_initial_setup_state(
            Path(app_data),
            _setup_state_payload(
                status="complete",
                message="Ghostblood Initial Setup is complete.",
                assessment=assessment,
            ),
        )
    except OSError:
        return None


def perform_initial_setup(
    app_data: Path,
    profiles_file: Path,
    *,
    profile_channels: dict[str, str] | None = None,
    progress_callback: Callable[[InitialSetupProgress], None] | None = None,
    handlers: Iterable[str] | None = None,
    runtime_tools: Iterable[str] | None = None,
) -> InitialSetupResult:
    """Install the first-run sandbox and leave a durable setup state.

    Runtime dependencies are installed first and may be retained after a later
    profile-network failure. Profile executables, metadata, and the registry are
    one durable transaction, so interruption or failure restores the exact
    pre-setup profile state. Retrying Initial Setup therefore resumes from the
    components that are actually missing instead of starting over blindly.
    """
    app_data = Path(app_data)
    profiles_file = Path(profiles_file)
    wanted_handlers = (
        tuple(SUPPORTED_HANDLERS)
        if handlers is None
        else tuple(h for h in SUPPORTED_HANDLERS if h in set(handlers))
    )
    wanted_tools = (
        tuple(_REQUIRED_RUNTIME_TOOLS)
        if runtime_tools is None
        else tuple(t for t in _REQUIRED_RUNTIME_TOOLS if t in set(runtime_tools))
    )

    def requested_ready(assessment: InitialSetupAssessment) -> bool:
        if handlers is None and runtime_tools is None:
            return assessment.complete
        return (
            all(h in assessment.ready_handlers and h in assessment.registered_handlers
                for h in wanted_handlers)
            and not (set(wanted_tools) & set(assessment.missing_runtime_tools))
        )

    channels = {
        handler: DEPENDENCY_CONTRACTS[handler].preferred_channel or "stable"
        for handler in SUPPORTED_HANDLERS
    }
    if profile_channels:
        channels.update(
            {
                str(key).strip().lower(): str(value).strip().lower()
                for key, value in profile_channels.items()
            }
        )

    def emit(phase: str, component: str, message: str, percent: float) -> None:
        if progress_callback is not None:
            progress_callback(
                InitialSetupProgress(
                    phase=str(phase),
                    component=str(component),
                    message=str(message),
                    percent=max(0.0, min(100.0, float(percent))),
                )
            )

    before = assess_initial_setup(app_data, profiles_file)
    if requested_ready(before):
        state_file = record_existing_initial_setup_state(app_data, before)
        runtime_result = RuntimeInstallResult(True, "Ghostblood's private runtime is complete.")
        emit("complete", "Ghostblood", "Initial Setup is already complete.", 100.0)
        return InitialSetupResult(
            True,
            "Ghostblood Initial Setup is already complete.",
            before,
            runtime_result,
            (),
            state_file,
        )

    for handler in SUPPORTED_HANDLERS:
        channel = channels.get(handler, "stable")
        if channel not in PROFILE_CHANNELS.get(handler, ()):
            failure = ProfileInstallResult(
                handler=handler,
                channel=channel,
                version="",
                success=False,
                message=f"Unsupported initial setup channel: {handler}/{channel}",
            )
            try:
                state_file = _write_initial_setup_state(
                    app_data,
                    _setup_state_payload(status="failed", message=failure.message, assessment=before),
                )
            except OSError:
                state_file = None
            return InitialSetupResult(
                False,
                failure.message,
                before,
                RuntimeInstallResult(False, failure.message),
                (failure,),
                state_file,
            )

    try:
        _write_initial_setup_state(
            app_data,
            _setup_state_payload(
                status="running",
                message="Ghostblood Initial Setup is preparing the private sandbox.",
                assessment=before,
            ),
        )
    except OSError as exc:
        runtime_result = RuntimeInstallResult(
            False,
            f"Ghostblood could not persist Initial Setup state: {exc}",
        )
        return InitialSetupResult(False, runtime_result.message, before, runtime_result)

    emit("runtime", "Ghostblood runtime", "Preparing private runtime components...", 1.0)

    def runtime_progress(progress: RuntimeInstallProgress) -> None:
        if progress.percent is None:
            mapped = 8.0 if progress.stage == "downloading" else 48.0
        else:
            mapped = 4.0 + (max(0.0, min(100.0, progress.percent)) * 0.48)
        if progress.stage == "verifying":
            mapped = max(mapped, 50.0)
        emit(
            "runtime",
            progress.component or "runtime",
            f"{progress.stage.title()} {progress.component or 'runtime'}...",
            min(54.0, mapped),
        )

    runtime_result = install_runtime_dependencies(
        app_data,
        progress_callback=runtime_progress,
        tools=wanted_tools,
    )
    if not runtime_result.success:
        failed = assess_initial_setup(app_data, profiles_file)
        try:
            state_file = _write_initial_setup_state(
                app_data,
                _setup_state_payload(
                    status="failed",
                    message=runtime_result.message,
                    assessment=failed,
                ),
            )
        except OSError:
            state_file = None
        return InitialSetupResult(
            False,
            runtime_result.message,
            failed,
            runtime_result,
            (),
            state_file,
        )

    emit("profiles", "download profiles", "Preparing Ghostblood download profiles...", 55.0)
    current = assess_initial_setup(app_data, profiles_file)
    install_handlers = tuple(
        handler for handler in wanted_handlers if handler not in current.ready_handlers
    )

    releases = []
    results: list[ProfileInstallResult] = []
    try:
        for index, handler in enumerate(install_handlers):
            channel = channels.get(handler, "stable")
            emit(
                "profiles",
                handler,
                f"Locating the {handler} {channel} release...",
                56.0 + (index * 4.0),
            )
            # yt-dlp ships with the app; everything else is downloaded.
            releases.append(
                bundled_profile_release(handler) or latest_profile_release(handler, channel)
            )
    except Exception as exc:
        message = f"Initial Setup could not locate the required profile release: {exc}"
        failed = assess_initial_setup(app_data, profiles_file)
        try:
            state_file = _write_initial_setup_state(
                app_data,
                _setup_state_payload(status="failed", message=message, assessment=failed),
            )
        except OSError:
            state_file = None
        return InitialSetupResult(False, message, failed, runtime_result, tuple(results), state_file)

    registry = profiles_file
    transaction_targets: list[Path] = [registry]
    for release in releases:
        transaction_targets.extend(
            (
                profile_executable_path(app_data, release.handler),
                profile_metadata_path(app_data, release.handler),
            )
        )

    transaction: UpdateTransaction | None = None
    if transaction_targets:
        try:
            transaction = UpdateTransaction(
                app_data,
                transaction_targets,
                label="initial-setup-profiles",
            ).begin()
        except Exception as exc:
            message = f"Ghostblood could not prepare Initial Setup rollback: {exc}"
            failed = assess_initial_setup(app_data, profiles_file)
            try:
                state_file = _write_initial_setup_state(
                    app_data,
                    _setup_state_payload(status="failed", message=message, assessment=failed),
                )
            except OSError:
                state_file = None
            return InitialSetupResult(False, message, failed, runtime_result, (), state_file)

    failure_message = ""
    try:
        total_profiles = max(1, len(releases))
        for index, release in enumerate(releases):
            slot_start = 60.0 + (32.0 * index / total_profiles)
            slot_end = 60.0 + (32.0 * (index + 1) / total_profiles)
            slot_width = slot_end - slot_start

            def report_profile(stage: str, downloaded: int, total: int, *, item=release) -> None:
                if total > 0:
                    fraction = max(0.0, min(1.0, downloaded / total))
                elif stage == "verifying":
                    fraction = 0.86
                elif stage == "activating":
                    fraction = 0.96
                else:
                    fraction = 0.10
                emit(
                    "profiles",
                    item.handler,
                    f"{stage.title()} {item.handler}...",
                    slot_start + (slot_width * fraction),
                )

            result = install_profile_release(
                app_data,
                release,
                expected_size=max(0, int(release.size_bytes)),
                progress_callback=report_profile,
            )
            results.append(result)
            if not result.success:
                failure_message = result.message or f"{release.handler} could not be installed."
                break

        if not failure_message:
            emit("registry", "profiles", "Registering installed profiles...", 94.0)
            try:
                store = ProfileStore(registry)
                for handler in SUPPORTED_HANDLERS:
                    if installed_profile_state(app_data, handler).compatible:
                        store.ensure_handler(handler)
            except Exception as exc:
                failure_message = f"Ghostblood could not save the Initial Setup profile registry: {exc}"

        if failure_message:
            if transaction is not None and transaction.active:
                try:
                    transaction.rollback()
                except Exception as exc:
                    failure_message = f"{failure_message}; setup rollback also failed: {exc}"
            failed = assess_initial_setup(app_data, profiles_file)
            try:
                state_file = _write_initial_setup_state(
                    app_data,
                    _setup_state_payload(status="failed", message=failure_message, assessment=failed),
                )
            except OSError:
                state_file = None
            return InitialSetupResult(
                False,
                failure_message,
                failed,
                runtime_result,
                tuple(results),
                state_file,
            )

        if transaction is not None and transaction.active:
            transaction.commit()

        first_good: list[Path] = []
        for release in releases:
            executable = profile_executable_path(app_data, release.handler)
            metadata = profile_metadata_path(app_data, release.handler)
            if executable.is_file() and installed_profile_state(app_data, release.handler).compatible:
                first_good.append(executable)
                if metadata.is_file():
                    first_good.append(metadata)
        if first_good:
            try:
                publish_last_known_good(
                    app_data,
                    first_good,
                    label="initial-setup-first-verified-profiles",
                )
            except OSError:
                pass

        configure_sandbox_runtime(app_data)
        completed = assess_initial_setup(app_data, profiles_file)
        if not requested_ready(completed):
            message = (
                "Initial Setup finished its installers, but Ghostblood could not verify every "
                "required sandbox component."
            )
            try:
                state_file = _write_initial_setup_state(
                    app_data,
                    _setup_state_payload(status="failed", message=message, assessment=completed),
                )
            except OSError:
                state_file = None
            return InitialSetupResult(
                False,
                message,
                completed,
                runtime_result,
                tuple(results),
                state_file,
            )

        emit("complete", "Ghostblood", "Initial Setup complete.", 100.0)
        state_file = _write_initial_setup_state(
            app_data,
            _setup_state_payload(
                status="complete",
                message="Ghostblood Initial Setup completed successfully.",
                assessment=completed,
            ),
        )
        return InitialSetupResult(
            True,
            "Ghostblood Initial Setup completed successfully.",
            completed,
            runtime_result,
            tuple(results),
            state_file,
        )
    except Exception as exc:
        if transaction is not None and transaction.active:
            try:
                transaction.rollback()
            except Exception:
                pass
        message = f"Initial Setup could not complete safely: {exc}"
        failed = assess_initial_setup(app_data, profiles_file)
        try:
            state_file = _write_initial_setup_state(
                app_data,
                _setup_state_payload(status="failed", message=message, assessment=failed),
            )
        except OSError:
            state_file = None
        return InitialSetupResult(
            False,
            message,
            failed,
            runtime_result,
            tuple(results),
            state_file,
        )


# Components are installed one at a time, in this order. yt-dlp is the only
# component Ghostblood cannot download without; every other one is optional and
# its absence only disables the features that need it.
CORE_COMPONENT = "yt-dlp"
OPTIONAL_COMPONENTS: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("gallery-dl", "gallery-dl", ("gallery-dl",), ()),
    ("ffmpeg", "FFmpeg and FFprobe", (), ("ffmpeg", "ffprobe")),
    ("deno", "Deno", (), ("deno",)),
)


@dataclass(frozen=True)
class SetupFailure:
    component: str
    label: str
    message: str
    core: bool = False


@dataclass(frozen=True)
class TolerantSetupResult:
    """Outcome of first-run setup where one failed component never blocks the rest."""

    core_ready: bool
    failures: tuple[SetupFailure, ...]
    assessment: InitialSetupAssessment

    @property
    def complete(self) -> bool:
        return not self.failures

    @property
    def ready_handlers(self) -> tuple[str, ...]:
        return self.assessment.ready_handlers

    def notice(self) -> str:
        if not self.failures:
            return ""
        names = ", ".join(item.label for item in self.failures)
        if not self.core_ready:
            return (
                "Ghostblood could not install yt-dlp, so downloads are unavailable "
                f"until setup succeeds. Not installed: {names}."
            )
        return (
            f"Downloads are ready. Not installed: {names}. "
            "Features that need these tools stay off until they are installed."
        )


def perform_tolerant_setup(
    app_data: Path,
    profiles_file: Path,
    *,
    profile_channels: dict[str, str] | None = None,
    progress_callback: Callable[[InitialSetupProgress], None] | None = None,
    only: Iterable[str] | None = None,
) -> TolerantSetupResult:
    """Install yt-dlp first, then each optional tool on its own.

    Every component runs inside its own transaction, so an offline start, a
    GitHub rate limit or a bad FFmpeg download costs only that component. Call
    again (``only`` limits the retry to named components) to try what is missing.
    """
    app_data = Path(app_data)
    profiles_file = Path(profiles_file)
    wanted = None if only is None else {str(name).casefold() for name in only}
    plan = [(CORE_COMPONENT, "yt-dlp", (CORE_COMPONENT,), (), True)]
    plan.extend((key, label, hs, ts, False) for key, label, hs, ts in OPTIONAL_COMPONENTS)
    plan = [item for item in plan if wanted is None or item[0] in wanted]

    failures: list[SetupFailure] = []
    total = max(1, len(plan))
    for index, (key, label, handler_names, tool_names, core) in enumerate(plan):
        base = 100.0 * index / total

        def scoped(progress: InitialSetupProgress, *, base=base) -> None:
            if progress_callback is not None:
                progress_callback(
                    InitialSetupProgress(
                        progress.phase,
                        progress.component,
                        progress.message,
                        base + progress.percent / total,
                    )
                )

        try:
            result = perform_initial_setup(
                app_data,
                profiles_file,
                profile_channels=profile_channels,
                progress_callback=scoped,
                handlers=handler_names,
                runtime_tools=tool_names,
            )
            ok, message = result.success, result.message
        except Exception as exc:  # one component must never stop the others
            ok, message = False, f"{label} could not be installed: {exc}"
        if not ok:
            failures.append(SetupFailure(key, label, message, core))

    final = assess_initial_setup(app_data, profiles_file)
    core_ready = CORE_COMPONENT in final.ready_handlers
    if core_ready:
        failures = [item for item in failures if not item.core]
    return TolerantSetupResult(core_ready, tuple(failures), final)


def pending_optional_setup(
    app_data: Path,
    profiles_file: Path,
    *,
    core_ready: bool = True,
) -> TolerantSetupResult:
    """Describe optional tools that are not installed yet, without installing."""
    final = assess_initial_setup(Path(app_data), Path(profiles_file))
    missing_tools = set(final.missing_runtime_tools) | set(final.incompatible_runtime_tools)
    missing_handlers = set(final.missing_handlers)
    failures = []
    for key, label, handler_names, tool_names in OPTIONAL_COMPONENTS:
        absent = any(h in missing_handlers for h in handler_names) or any(
            t in missing_tools for t in tool_names
        )
        if absent:
            failures.append(SetupFailure(key, label, "Not installed.", False))
    return TolerantSetupResult(core_ready, tuple(failures), final)


def install_initial_setup(
    app_data: Path,
    profiles_file: Path,
    *,
    profile_channels: dict[str, str] | None = None,
) -> tuple[RuntimeInstallResult, tuple[object, ...]]:
    """Compatibility wrapper around the complete Initial Setup workflow."""
    result = perform_initial_setup(
        app_data,
        profiles_file,
        profile_channels=profile_channels,
    )
    return result.runtime_result, tuple(result.profile_results)


class RuntimeHealthWorker(QThread):
    completed = Signal(object)

    def __init__(self, app_data: Path, parent=None) -> None:
        super().__init__(parent)
        self.app_data = Path(app_data)

    def run(self) -> None:
        self.completed.emit(missing_runtime_dependencies(self.app_data))


class SetupRetryWorker(QThread):
    progress = Signal(object)
    completed = Signal(object)

    def __init__(self, app_data: Path, profiles_file: Path, components, parent=None) -> None:
        super().__init__(parent)
        self.app_data = Path(app_data)
        self.profiles_file = Path(profiles_file)
        self.components = tuple(components)

    def run(self) -> None:
        result = perform_tolerant_setup(
            self.app_data,
            self.profiles_file,
            progress_callback=self.progress.emit,
            only=self.components,
        )
        self.completed.emit(result)


class RuntimeInstallWorker(QThread):
    progress = Signal(object)
    completed = Signal(object)

    def __init__(self, app_data: Path, parent=None) -> None:
        super().__init__(parent)
        self.app_data = Path(app_data)

    def run(self) -> None:
        result = install_runtime_dependencies(
            self.app_data,
            progress_callback=self.progress.emit,
        )
        self.completed.emit(result)


class BundledRefreshWorker(QThread):
    """Background check for a newer yt-dlp after a first install (GB-022).

    Always emits exactly one result: the ready handlers after the attempt, or
    None when nothing was attempted or the reassessment failed.
    """

    finished_result = Signal(object)

    def __init__(self, app_data: Path, profiles_file: Path, parent=None) -> None:
        super().__init__(parent)
        self.app_data = Path(app_data)
        self.profiles_file = Path(profiles_file)

    def run(self) -> None:
        from .profile_updates import refresh_bundled_profile

        ready: object = None
        try:
            attempted = refresh_bundled_profile(self.app_data) is not None
        except Exception:  # noqa: BLE001 - a failed refresh keeps the working copy
            attempted = True
        if attempted:
            try:
                ready = set(assess_initial_setup(self.app_data, self.profiles_file).ready_handlers)
            except Exception:  # noqa: BLE001
                ready = None
        self.finished_result.emit(ready)
