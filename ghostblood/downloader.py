from __future__ import annotations

import ast
import errno
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlparse

from PySide6.QtCore import QThread, Signal

from .acceleration import ACCELERATION_LEVELS
from .parallel_queue import looks_throttled
from .audio_extraction import (
    AUDIO_EXTRACTION_PROGRAMS,
    AUDIO_FORMAT_LABELS,
    AUDIO_FORMAT_TARGETS,
    audio_bitrate,
    audio_format_supported,
    available_encoders,
    extract_audio,
    normalize_audio_format,
)
from .console_signals import (
    POSIX as POSIX_MODE,
    SHARED_CONSOLE,
    interrupt_recorder,
    recorder_spawn_options,
)
from .output_contract import OutputContract, inspect_output
from .media_capabilities import compatibility_error
from .download_location import avoid_reserved_name
from .execution_plan import (
    ExecutionPlan,
    PlanningError,
    build_execution_plan,
    format_selector as _format_selector,
    quality_sort as _quality_sort,
    select_source_item,
)
from .download_queue import QueueItem
from .profiles import DownloadProfile, ProfileStore
from .atomic_write import write_text_atomic
from .capabilities import with_runtime_hint
from .failure_evidence import primary_error, redact
from .runtime_tools import (
    sandbox_program_ready,
    sandbox_ready_which as sandbox_which,
    ytdlp_runtime_args,
)
from .site_sessions import SiteSessionStore, browser_cookie_args
from .source_resolver import (
    ResolvedSource,
    ResolutionState,
    SourceResolver,
    classify_resolution_failure,
    decode_header_value as _resolved_header_value,
    write_header_cookie_file,
    CANCEL_MESSAGE_RE,
    names_missing_tool,
)


# Seconds a downloader may stay silent before Ghostblood treats it as hung.
# A long merge or conversion of a large file prints nothing for minutes, so
# this is generous; network stalls are caught sooner by --socket-timeout.
_PROCESS_IDLE_TIMEOUT = 900.0


def _discover_dynamic_media(
    url: str,
    headers: dict[str, str],
    timeout_ms: int,
    *,
    cancel_check: Callable[[], bool] | None = None,
):
    # Hidden-browser discovery is a late-stage capability. Import it only when
    # SourceResolver searches a page no site extractor recognises.
    from .dynamic_media import discover_dynamic_media

    return discover_dynamic_media(url, headers, timeout_ms, cancel_check=cancel_check)


@dataclass(frozen=True)
class DownloadRequest:
    url: str
    mode: str
    quality: str
    destination: Path
    source_type: str = "download"
    queue_name: str = ""
    queue_index: int | None = None
    queue_total: int | None = None
    preferred_profile_id: str = ""
    preflight_resolved: bool = False
    force_profile: bool = False
    profile_snapshot: dict | None = None
    acceleration_enabled: bool = True
    acceleration_connections: int = 4
    is_live: bool = False
    resolved_url: str = ""
    resolver_method: str = ""
    request_headers: tuple[tuple[str, str], ...] = ()
    cookie_file: str = ""
    temporary_source: bool = False
    has_audio: bool | None = None
    has_video: bool | None = None
    media_items: tuple[dict, ...] = ()
    capability_evidence: tuple[str, ...] = ()
    item_key: str = ""
    available_formats: tuple[dict, ...] = ()
    execution_plan: ExecutionPlan | None = None
    artist_override: str = ""
    filename_override: str = ""
    # A stable key lets a returned queue item continue from its partial file.
    partial_key: str = ""
    # Settings > Audio Format (or the quality card's choice for this download).
    audio_format: str = "original"

    @property
    def output_contract(self) -> OutputContract:
        if self.execution_plan is not None:
            return self.execution_plan.contract
        return OutputContract(mode=self.mode, quality=self.quality)

    @property
    def headers(self) -> dict[str, str]:
        if self.execution_plan is not None:
            return dict(self.execution_plan.request_headers)
        return dict(self.request_headers)


@dataclass(frozen=True)
class ProgressUpdate:
    stage: str
    percent: float | None = None
    downloaded_bytes: int | None = None
    total_bytes: int | None = None
    speed_bytes: float | None = None
    eta_seconds: int | None = None
    filename: str = ""
    profile_name: str = ""
    accelerated: bool = False
    elapsed_seconds: int | None = None


@dataclass(frozen=True)
class DownloadResult:
    success: bool
    cancelled: bool = False
    profile_id: str = ""
    profile_name: str = ""
    title: str = ""
    output_path: str = ""
    error: str = ""
    failure_kind: str = ""
    checked_profiles: tuple[str, ...] = ()
    profile_snapshot: dict | None = None

    output_verified: bool = False
    produced_output: dict[str, object] | None = None
    live_stopped: bool = False
    # A short line for the message log, e.g. why Audio Format was not applied.
    note: str = ""


@dataclass(frozen=True)
class ResolvedMedia:
    url: str
    filename: str
    headers: dict[str, str]


class DownloadFailureKind(str, Enum):
    CANCELLED = "cancelled"
    RUNTIME = "runtime"
    FILESYSTEM = "filesystem"
    POSTPROCESSING = "postprocessing"
    NETWORK = "network"
    SESSION = "session"
    AUTHENTICATION = "authentication"
    MEDIA = "media"
    SOURCE = "source"
    UNKNOWN = "unknown"


class StagingDisposition(str, Enum):
    """What happens to a worker's staging folder when it finishes (GB-012, RP-010)."""

    PUBLISH = "publish"                       # output published; the folder is then cleaned
    KEEP_FOR_RETRY = "keep-for-retry"         # failed, but a retry can resume the partial
    KEEP_FOR_QUEUE = "keep-for-queue"         # Return to queue: resume later this session
    DISCARD_INVALID = "discard-invalid"       # nothing worth keeping
    DISCARD_ON_APPLICATION_EXIT = "discard-on-exit"  # quit erases partials (product rule)
    CLEANUP_COMPLETED = "cleanup-completed"


# A resumed download that fails with one of these cannot continue from the
# partial file; it restarts from zero once (owner's rule, 2026-10-15).
_RESUME_INCOMPATIBLE_MARKERS = (
    "http error 416",
    "status code 416",
    "416 requested range",
    "range not satisfiable",
    "cannot resume",
    "unable to resume",
    "does not support resum",
    "http error 403",
    "status code 403",
    "403 forbidden",
)

# Failures after which the same item can be retried and resume its partial.
_RETRYABLE_KINDS = {"network", "session", "authentication", "filesystem"}


def resume_incompatible(detail: str) -> bool:
    text = str(detail or "").casefold()
    return any(marker in text for marker in _RESUME_INCOMPATIBLE_MARKERS)


def classify_download_failure(
    detail: str,
    *,
    temporary_source: bool = False,
) -> DownloadFailureKind:
    """Classify a download failure before source/fallback logic sees it.

    Runtime, filesystem, and post-processing failures intentionally take
    precedence over source/challenge classification. This prevents a missing
    FFmpeg executable, destination write failure, or merge/conversion error
    from being reinterpreted as an authentication or extractor fallback case.
    """

    text = str(detail or "").casefold()
    # Cancellation is decided by the worker's own flag; here only Ghostblood's
    # own whole-message wording counts, never a site error that mentions the word.
    if CANCEL_MESSAGE_RE.fullmatch(text.strip()):
        return DownloadFailureKind.CANCELLED

    filesystem_markers = (
        "permission denied",
        "access is denied",
        "read-only file system",
        "no space left on device",
        "disk full",
        "not enough space",
        "cannot create file",
        "could not create file",
        "failed to create file",
        "unable to write",
        "write error",
    )
    if any(marker in text for marker in filesystem_markers):
        return DownloadFailureKind.FILESYSTEM

    runtime_markers = (
        "traceback (most recent call last)",
        "modulenotfounderror",
        "failed to execute",
        "unable to execute",
        "failed to start",
        "winerror 2",
        "is not installed",
        "runtime is missing",
        "private deno runtime is missing",
    )
    if any(marker in text for marker in runtime_markers) or names_missing_tool(text):
        return DownloadFailureKind.RUNTIME

    postprocess_markers = (
        "postprocessing",
        "post-processing",
        "merger error",
        "merge failed",
        "failed to merge",
        "conversion failed",
        "failed to convert",
        "extractaudio error",
        "audio extraction failed",
        "invalid data found when processing input",
        "encoder not found",
        "muxer not found",
    )
    if any(marker in text for marker in postprocess_markers):
        return DownloadFailureKind.POSTPROCESSING

    state = classify_resolution_failure(detail)
    if state is ResolutionState.RUNTIME_FAILURE:
        return DownloadFailureKind.RUNTIME
    if state is ResolutionState.NETWORK_FAILURE:
        return DownloadFailureKind.NETWORK
    if state is ResolutionState.SESSION_EXPIRED:
        return DownloadFailureKind.SESSION
    if state is ResolutionState.AUTHENTICATION_REQUIRED:
        return DownloadFailureKind.AUTHENTICATION
    if state is ResolutionState.MEDIA_UNAVAILABLE:
        return DownloadFailureKind.MEDIA
    if state in {ResolutionState.UNSUPPORTED, ResolutionState.SOURCE_FAILED, ResolutionState.INVALID_URL}:
        if temporary_source and any(
            marker in text
            for marker in (
                "http error 403",
                "status code 403",
                "403 forbidden",
                "signature has expired",
                "token expired",
                "expired token",
            )
        ):
            return DownloadFailureKind.SESSION
        return DownloadFailureKind.SOURCE
    return DownloadFailureKind.UNKNOWN


_GALLERY_PROGRESS_PREFIX = "__GHOSTBLOOD_GALLERY_PROGRESS__:"
_GALLERY_PROGRESS_UNKNOWN_PREFIX = "__GHOSTBLOOD_GALLERY_PROGRESS_UNKNOWN__:"
_GALLERY_START_PREFIX = "__GHOSTBLOOD_GALLERY_START__:"
_GALLERY_SUCCESS_PREFIX = "__GHOSTBLOOD_GALLERY_SUCCESS__:"
_GALLERY_SKIP_PREFIX = "__GHOSTBLOOD_GALLERY_SKIP__:"


def _gallery_output_mode_option() -> str:
    """Return a machine-readable gallery-dl output mode.

    gallery-dl's native terminal progress is written with carriage returns and
    is intended for a human terminal. Ghostblood instead asks gallery-dl's
    documented custom output mode for newline-delimited progress records. The
    percentage still comes from gallery-dl's own byte counters, while the
    newline makes every update immediately consumable from a redirected pipe.
    """

    return json.dumps(
        {
            "start": f"{_GALLERY_START_PREFIX}{{0}}\n",
            "skip": f"{_GALLERY_SKIP_PREFIX}{{0}}\n",
            "success": f"{_GALLERY_SUCCESS_PREFIX}{{0}}\n",
            "progress": f"{_GALLERY_PROGRESS_UNKNOWN_PREFIX}{{0}}|{{1}}\n",
            "progress-total": f"{_GALLERY_PROGRESS_PREFIX}{{3}}|{{0}}|{{2}}|{{1}}\n",
        },
        separators=(",", ":"),
    )


def _gallery_formatted_bytes(value: str) -> int | None:
    """Parse gallery-dl's compact decimal byte strings (for example 72.40M)."""

    match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)([kKMGTPEZY]?)\s*", value or "")
    if not match:
        return None
    number = float(match.group(1))
    suffix = match.group(2)
    powers = {"": 0, "k": 1, "K": 1, "M": 2, "G": 3, "T": 4, "P": 5, "E": 6, "Z": 7, "Y": 8}
    return max(0, int(number * (1000 ** powers[suffix])))


def _windows_safe_name(value: str, fallback: str = "download") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", value).strip().rstrip(". ")
    return avoid_reserved_name(cleaned[:220].rstrip(". ")) or fallback


_MEDIA_FILENAME_SUFFIXES = frozenset(
    {
        ".aac", ".avi", ".flac", ".m4a", ".m4v", ".mkv", ".mov",
        ".mp3", ".mp4", ".mpeg", ".mpg", ".oga", ".ogg", ".opus",
        ".ts", ".wav", ".webm", ".wma", ".wmv",
    }
)


def _filename_override_stem(value: str, *, output_suffix: str = "") -> str:
    """Normalize a user rename as a stem while Ghostblood preserves the media extension."""

    cleaned = _windows_safe_name(value, "download")
    suffix = Path(cleaned).suffix
    if suffix and (
        suffix.casefold() in _MEDIA_FILENAME_SUFFIXES
        or (output_suffix and suffix.casefold() == output_suffix.casefold())
    ):
        cleaned = cleaned[: -len(suffix)].rstrip(". ")
    return cleaned or "download"


def _resolved_filename(url: str, metadata: dict[str, Any], index: int) -> str:
    filename = ""
    for key in ("_filename", "filename", "file_name", "name", "title"):
        candidate = metadata.get(key)
        if isinstance(candidate, str) and candidate.strip():
            filename = candidate.strip()
            break
    extension = ""
    for key in ("extension", "ext", "file_extension"):
        candidate = metadata.get(key)
        if isinstance(candidate, str) and candidate.strip():
            extension = candidate.strip().lstrip(".")
            break
    if not filename:
        filename = Path(unquote(urlparse(url).path)).name
    if not filename:
        filename = f"download-{index + 1}"
    if extension and not Path(filename).suffix:
        filename = f"{filename}.{extension}"
    return _windows_safe_name(filename, f"download-{index + 1}")


def _resolved_headers(metadata: dict[str, Any]) -> dict[str, str]:
    headers: dict[str, str] = {}
    for key in ("_http_headers", "http_headers", "headers", "_headers"):
        value = metadata.get(key)
        if isinstance(value, dict):
            for name, item in value.items():
                if item is not None and str(name).strip():
                    headers[str(name)] = _resolved_header_value(item)
    referer = metadata.get("referer") or metadata.get("referrer")
    if referer and "Referer" not in headers:
        headers["Referer"] = _resolved_header_value(referer)
    user_agent = metadata.get("user_agent") or metadata.get("user-agent")
    if user_agent and "User-Agent" not in headers:
        headers["User-Agent"] = _resolved_header_value(user_agent)
    cookies = metadata.get("cookies")
    if isinstance(cookies, dict) and cookies and "Cookie" not in headers:
        headers["Cookie"] = "; ".join(
            f"{key}={_resolved_header_value(value)}" for key, value in cookies.items()
        )
    return headers


def _gallery_resolved_media(lines: list[str]) -> list[ResolvedMedia]:
    text = "\n".join(lines).strip()
    payloads: list[Any] = []
    if text:
        try:
            payloads.append(json.loads(text))
        except json.JSONDecodeError:
            for line in lines:
                try:
                    payloads.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    found: list[tuple[str, dict[str, Any]]] = []

    def walk(value: Any) -> None:
        if isinstance(value, list):
            if (
                len(value) >= 3
                and isinstance(value[0], int)
                and value[0] == 3
                and isinstance(value[1], str)
                and value[1].startswith(("http://", "https://"))
            ):
                metadata = value[2] if isinstance(value[2], dict) else {}
                found.append((value[1], metadata))
                return
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)

    for payload in payloads:
        walk(payload)

    media: list[ResolvedMedia] = []
    seen: set[str] = set()
    for index, (url, metadata) in enumerate(found):
        if url in seen:
            continue
        seen.add(url)
        media.append(
            ResolvedMedia(
                url=url,
                filename=_resolved_filename(url, metadata, index),
                headers=_resolved_headers(metadata),
            )
        )
    return media

def _unique_path(directory: Path, stem: str, extension: str) -> Path:
    path = directory / f"{stem}.{extension}"
    counter = 1
    while path.exists():
        path = directory / f"{stem} ({counter}).{extension}"
        counter += 1
    return path


def _file_snapshot(directory: Path) -> set[Path]:
    if not directory.exists():
        return set()
    return {path.resolve() for path in directory.rglob("*") if path.is_file()}


def _new_output_file(directory: Path, before: set[Path]) -> Path | None:
    candidates = [
        path
        for path in directory.rglob("*")
        if path.is_file()
        and path.resolve() not in before
        and not path.name.endswith((".part", ".ytdl", ".tmp"))
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda item: item.stat().st_mtime_ns)


def _clean_number(value: str) -> float | None:
    cleaned = re.sub(r"[^0-9.+-]", "", value or "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _clean_int(value: str) -> int | None:
    number = _clean_number(value)
    return int(number) if number is not None else None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class DownloadWorker(QThread):
    status_changed = Signal(str)
    progress_changed = Signal(object)
    finished_result = Signal(object)

    def __init__(
        self,
        profile_store: ProfileStore,
        request: DownloadRequest,
        parent=None,
        *,
        session_store: SiteSessionStore | None = None,
    ) -> None:
        super().__init__(parent)
        self.profile_store = profile_store
        self.request = request
        self.session_store = session_store
        self._active_process: subprocess.Popen[str] | None = None
        self._active_process_mode = SHARED_CONSOLE
        self._shutdown_requested = False
        self._cancel_requested = False
        self._stop_requested = False
        self._staging_root: Path | None = None
        self._keep_partial = False
        self._resumed = False
        self._published_output: Path | None = None
        self._current_profile_id = ""
        self._current_profile_name = ""
        self._accelerated_active = False
        self._live_started_at: float | None = None
        self._live_recording_active = False
        self._last_resolution_state = ResolutionState.SOURCE_FAILED
        self._temporary_refresh_required = False
        self._last_failure_kind = DownloadFailureKind.UNKNOWN
        self._reported_output_paths: list[Path] = []
        self.staging_disposition: StagingDisposition | None = None
        self._stopper: threading.Thread | None = None
        self._stopper_lock = threading.Lock()

    def run(self) -> None:
        try:
            # Folder creation can fail (permissions, bad path, full disk); it
            # must still end in a reported result so Home never stays locked.
            self.request.destination.mkdir(parents=True, exist_ok=True)
            self._prepare_staging_workspace()
            result = self._route_and_download()
            if (
                self._resumed
                and not result.success
                and not result.cancelled
                and not self._cancel_requested
                and resume_incompatible(result.error)
            ):
                # The source refused to continue the partial file (range
                # refused, 403, 416...). That is not an error: start this item
                # again from zero. Any other failure keeps the partial (GB-012).
                self._resumed = False
                self._reset_staging_contents()
                self._emit_progress("Restarting from the beginning")
                result = self._route_and_download()
            if result.success and not result.cancelled:
                self._emit_progress("Finalizing output")
                result = self._reconcile_completed_output(result)
                if result.success:
                    self._emit_progress("Binding the ghostblood")
                    error, produced = inspect_output(
                        Path(result.output_path), self.request.output_contract,
                        executable=sandbox_which("ffprobe"), run_capture=self._run_probe_capture,
                    )
                    result = replace(
                        result,
                        success=not bool(error),
                        output_verified=not bool(error),
                        produced_output=produced,
                        output_path="" if error else result.output_path,
                        error=error,
                        failure_kind=DownloadFailureKind.POSTPROCESSING.value if error else "",
                    )
                if result.success and not self._cancel_requested:
                    self._emit_progress("Publishing output")
                    result = self._publish_completed_output(result)
                if result.success and not self._cancel_requested:
                    self._emit_progress(
                        "Completed",
                        percent=100.0,
                        filename=Path(result.output_path).name,
                    )
        except Exception as exc:  # defensive boundary for worker threads
            if self._cancel_requested:
                result = self._cancelled_result()
            else:
                result = DownloadResult(
                    success=False,
                    profile_id=self._current_profile_id,
                    profile_name=self._current_profile_name,
                    error=redact(str(exc)),
                    failure_kind=classify_download_failure(str(exc)).value,
                )

        if self._cancel_requested and self._published_output is None:
            self._emit_progress("Cancelling")
            self._cleanup_cancelled_download()
            result = self._cancelled_result(result.checked_profiles)
        self.staging_disposition = self._staging_disposition(result)
        self._cleanup_staging_workspace(keep_partial=self.staging_disposition in {
            StagingDisposition.KEEP_FOR_QUEUE, StagingDisposition.KEEP_FOR_RETRY,
        })
        if not result.success and result.error and not self._cancel_requested:
            hinted = with_runtime_hint(result.error, deno_available=sandbox_which("deno") is not None)
            if hinted != result.error:
                result = replace(result, error=hinted)
        self.finished_result.emit(result)

    def _staging_disposition(self, result: "DownloadResult") -> StagingDisposition:
        """One rule for every exit path (RP-010)."""
        if self._cancel_requested:
            return StagingDisposition.KEEP_FOR_QUEUE if self._keep_partial else StagingDisposition.DISCARD_INVALID
        if result.success:
            return StagingDisposition.CLEANUP_COMPLETED
        stable = bool("".join(ch for ch in str(self.request.partial_key or "") if ch.isalnum()))
        if (
            stable
            and str(result.failure_kind or "") in _RETRYABLE_KINDS
            and not resume_incompatible(result.error)
        ):
            return StagingDisposition.KEEP_FOR_RETRY
        return StagingDisposition.DISCARD_INVALID

    def _prepare_staging_workspace(self) -> None:
        if self._staging_root is not None:
            return
        parent: Path | None = None
        store_path = getattr(self.profile_store, "path", None)
        if store_path is not None:
            try:
                app_data = Path(store_path).resolve().parent.parent
                candidate = app_data / "temporary"
                candidate.mkdir(parents=True, exist_ok=True)
                if candidate.is_dir():
                    parent = candidate
            except OSError:
                parent = None
        key = "".join(ch for ch in str(self.request.partial_key or "") if ch.isalnum())[:40]
        if parent is not None and key:
            stable = parent / f".media-item-{key}"
            stable.mkdir(parents=True, exist_ok=True)
            self._resumed = any(stable.iterdir())
            self._staging_root = stable.resolve()
            return
        self._staging_root = Path(
            tempfile.mkdtemp(
                prefix=".media-item-" if parent is not None else "ghostblood-item-",
                dir=str(parent) if parent is not None else None,
            )
        ).resolve()

    def _reset_staging_contents(self) -> None:
        root = self._staging_root
        if root is None:
            return
        for child in list(root.iterdir()):
            if child.is_dir():
                shutil.rmtree(child, ignore_errors=True)
            else:
                try:
                    child.unlink()
                except OSError:
                    pass

    def _cleanup_staging_workspace(self, keep_partial: bool = False) -> None:
        root = self._staging_root
        self._staging_root = None
        if root is None:
            return
        if not keep_partial:
            shutil.rmtree(root, ignore_errors=True)
        try:
            root.with_name(root.name + ".cookies.txt").unlink(missing_ok=True)
        except OSError:
            pass

    def cancel(self, keep_partial: bool = False) -> None:
        """Stop this item. With keep_partial the partial file stays for a later resume."""
        self._keep_partial = bool(keep_partial)
        self._cancel_requested = True
        self.status_changed.emit("Cancelling download")
        self.progress_changed.emit(
            ProgressUpdate(
                stage="Cancelling download",
                profile_name=self._current_profile_name,
            )
        )
        self._stop_processes_in_background()

    def _stop_processes_in_background(self) -> None:
        """GB-020: killing a process tree can block (taskkill, a 2 s wait), so it
        never runs on the caller's (GUI) thread. Repeated calls start one stopper."""
        with self._stopper_lock:
            if self._stopper is not None and self._stopper.is_alive():
                return
            self._stopper = threading.Thread(
                target=self._terminate_active_process_tree, name="download-stop", daemon=True
            )
            self._stopper.start()

    def stop_recording(self) -> None:
        """Gracefully stop a live recording and keep the captured media."""
        if not self.request.is_live or self._stop_requested:
            return
        if not self._live_recording_active:
            self.cancel()
            return
        self._stop_requested = True
        self.status_changed.emit("Finalizing")
        self.progress_changed.emit(
            ProgressUpdate(
                stage="Finalizing",
                profile_name=self._current_profile_name,
            )
        )
        self._interrupt_active_process()

    def stop_process_for_shutdown(self) -> None:
        self._shutdown_requested = True
        self._cancel_requested = True
        # At exit the kill stays synchronous: a background stopper could be cut
        # off with the app and leave the downloader running.
        self._terminate_active_process_tree()

    def _cancelled_result(self, checked: tuple[str, ...] = ()) -> DownloadResult:
        return DownloadResult(
            success=False,
            cancelled=True,
            profile_id=self._current_profile_id,
            profile_name=self._current_profile_name,
            error="Download cancelled by the user.",
            failure_kind=DownloadFailureKind.CANCELLED.value,
            checked_profiles=checked,
        )

    def _terminate_active_process_tree(self) -> None:
        process = self._active_process
        if process is None or process.poll() is not None:
            return

        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            else:
                os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        except Exception:
            try:
                process.terminate()
            except Exception:
                return

        try:
            process.wait(timeout=2)
        except Exception:
            try:
                if os.name != "nt":
                    os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                else:
                    process.kill()
            except Exception:
                pass

    def _interrupt_active_process(self) -> None:
        """Ask a live downloader to stop cleanly so its current file is playable."""
        process = self._active_process
        if process is None or process.poll() is not None:
            return
        if interrupt_recorder(process, self._active_process_mode):
            return
        try:
            process.terminate()
        except Exception:
            return

    def _process_creation_options(self) -> tuple[int, bool]:
        creationflags = 0
        start_new_session = False
        if os.name == "nt":
            creationflags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
            creationflags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            start_new_session = True
        return creationflags, start_new_session

    def _run_process(
        self,
        args: list[str],
        *,
        line_callback: Callable[[str], None] | None = None,
        idle_timeout: float | None = None,
        idle_callback: Callable[[float], None] | None = None,
    ) -> tuple[int, list[str]]:
        if self._cancel_requested:
            return 130, []

        creationflags, start_new_session = self._process_creation_options()
        startupinfo = None
        self._active_process_mode = POSIX_MODE if os.name != "nt" else SHARED_CONSOLE
        if self.request.is_live:
            # A live recorder needs a console (kept hidden) so Stop can send it
            # Ctrl+C; CREATE_NO_WINDOW would leave nothing to signal.
            live_flags, startupinfo, self._active_process_mode = recorder_spawn_options()
            if os.name == "nt":
                creationflags = live_flags
        self._active_process = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
            start_new_session=start_new_session,
            **({"startupinfo": startupinfo} if startupinfo is not None else {}),
        )
        lines: list[str] = []
        output_queue: queue.Queue[str | None] = queue.Queue()
        last_output = time.monotonic()
        idle_notified = False

        def read_output() -> None:
            process = self._active_process
            stream = process.stdout if process is not None else None
            if stream is None:
                output_queue.put(None)
                return
            try:
                for line in stream:
                    output_queue.put(line)
            finally:
                output_queue.put(None)

        reader = threading.Thread(
            target=read_output,
            name="GhostbloodProcessOutput",
            daemon=True,
        )
        reader.start()
        timed_out = False
        try:
            while True:
                if self._cancel_requested:
                    self._terminate_active_process_tree()

                try:
                    line = output_queue.get(timeout=0.25)
                except queue.Empty:
                    idle_for = time.monotonic() - last_output
                    if idle_callback is not None and idle_for >= 12.0 and not idle_notified:
                        idle_notified = True
                        idle_callback(idle_for)
                    if idle_timeout is not None and idle_for >= max(1.0, float(idle_timeout)):
                        timed_out = True
                        self._terminate_active_process_tree()
                        lines.append(
                            "ERROR: Ghostblood stopped the media locator after it produced no response for "
                            f"{int(idle_for)} seconds."
                        )
                        break
                    process = self._active_process
                    if process is not None and process.poll() is not None and not reader.is_alive():
                        break
                    continue

                if line is None:
                    break
                last_output = time.monotonic()
                idle_notified = False
                cleaned = line.rstrip()
                lines.append(cleaned)
                if line_callback:
                    line_callback(cleaned)

            process = self._active_process
            return_code = process.wait() if process is not None else (124 if timed_out else 1)
            if timed_out:
                return 124, lines
            return return_code, lines
        finally:
            process = self._active_process
            if process is not None and process.stdout is not None:
                try:
                    process.stdout.close()
                except OSError:
                    pass
            self._active_process = None

    def _run_capture(
        self, args: list[str], timeout: int, *, split_stderr: bool = False
    ) -> tuple[int, list[str]] | tuple[int, list[str], list[str]]:
        if self._cancel_requested:
            return (130, [], []) if split_stderr else (130, [])

        creationflags, start_new_session = self._process_creation_options()
        self._active_process = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if split_stderr else subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
            start_new_session=start_new_session,
        )
        try:
            stdout, stderr = self._active_process.communicate(timeout=timeout)
            stdout_lines = stdout.splitlines()
            if split_stderr:
                return (
                    self._active_process.returncode,
                    stdout_lines,
                    (stderr or "").splitlines(),
                )
            return self._active_process.returncode, stdout_lines
        except subprocess.TimeoutExpired:
            self._terminate_active_process_tree()
            return (124, [], []) if split_stderr else (124, [])
        finally:
            self._active_process = None

    def _run_probe_capture(self, args: list[str], timeout: int = 90) -> tuple[int, list[str]]:
        """Run ffprobe and return only stdout, so a warning on stderr cannot break its JSON."""
        result = self._run_capture(args, timeout, split_stderr=True)
        return result[0], result[1]

    def _run_resolver_capture(
        self, args: list[str], timeout: int = 90
    ) -> tuple[int, list[str], list[str]]:
        result = self._run_capture(args, timeout, split_stderr=True)
        assert len(result) == 3
        return result

    def _default_download_stage(self) -> str:
        return "Downloading audio" if self.request.mode == "audio" else "Downloading video"

    def _emit_recording_progress(
        self,
        *,
        downloaded_bytes: int | None = None,
        speed_bytes: float | None = None,
        filename: str = "",
    ) -> None:
        started = self._live_started_at or time.monotonic()
        self._emit_progress(
            "Recording",
            downloaded_bytes=downloaded_bytes,
            speed_bytes=speed_bytes,
            filename=filename,
            elapsed_seconds=max(0, int(time.monotonic() - started)),
        )

    def _emit_progress(
        self,
        stage: str,
        *,
        percent: float | None = None,
        downloaded_bytes: int | None = None,
        total_bytes: int | None = None,
        speed_bytes: float | None = None,
        eta_seconds: int | None = None,
        filename: str = "",
        elapsed_seconds: int | None = None,
    ) -> None:
        if percent is not None:
            percent = max(0.0, min(100.0, float(percent)))
            if str(stage or "").strip().casefold() != "completed":
                percent = min(99.0, percent)
        self.status_changed.emit(stage)
        self.progress_changed.emit(
            ProgressUpdate(
                stage=stage,
                percent=percent,
                downloaded_bytes=downloaded_bytes,
                total_bytes=total_bytes,
                speed_bytes=speed_bytes,
                eta_seconds=eta_seconds,
                filename=filename,
                profile_name=self._current_profile_name,
                accelerated=self._accelerated_active,
                elapsed_seconds=elapsed_seconds,
            )
        )

    def _set_accelerated(self, active: bool) -> None:
        self._accelerated_active = bool(active and self.request.acceleration_enabled and self.request.acceleration_connections > 1)

    def _download_target_url(self) -> str:
        if self.request.execution_plan is not None:
            return str(self.request.execution_plan.target_url).strip()
        return str(self.request.resolved_url or self.request.url).strip()

    def _gallery_item_selection_args(self) -> list[str]:
        """Return the exact handler-owned file selector for this plan.

        gallery-dl's --range is 1-based and applies to files prepared by the
        extractor. The range is rebuilt after every source refresh from the
        stable selected item rather than being persisted in history.
        """
        plan = self.request.execution_plan
        if plan is None or plan.handler != "gallery-dl":
            return []
        index = int(plan.handler_item_index or 0)
        return ["--range", str(index)] if index > 0 else []

    def _gallery_cookie_args(self) -> list[str]:
        plan = self.request.execution_plan
        cookie_file = plan.cookie_file if plan is not None else self.request.cookie_file
        headers = plan.request_headers if plan is not None else self.request.request_headers
        cookie_header = "; ".join(
            str(value) for name, value in headers
            if str(name).strip().casefold() == "cookie" and value
        )
        cookie_file = self._request_cookie_file(cookie_file, cookie_header)
        return (["--cookies", cookie_file] if cookie_file else []) + browser_cookie_args(self.request.url)

    def _ytdlp_request_context_args(self) -> list[str]:
        args: list[str] = []
        plan = self.request.execution_plan
        cookie_file = plan.cookie_file if plan is not None else self.request.cookie_file
        headers = plan.request_headers if plan is not None else self.request.request_headers
        cookie_header = "; ".join(
            str(value) for name, value in headers
            if str(name).strip().casefold() == "cookie" and value
        )
        cookie_file = self._request_cookie_file(cookie_file, cookie_header)
        if cookie_file:
            args.extend(["--cookies", cookie_file])
        args.extend(browser_cookie_args(self.request.url))
        for name, value in headers:
            if str(name).strip().casefold() == "cookie":
                continue  # never on the command line, where other programs can read it
            if str(name).strip() and value is not None:
                args.extend(["--add-headers", f"{name}:{value}"])
        return args

    def _request_cookie_file(self, cookie_file: str, cookie_header: str) -> str:
        """Fold a Cookie header into a private cookie file in the item workspace."""
        if not cookie_header or self._staging_root is None:
            return cookie_file
        try:
            return write_header_cookie_file(
                self._staging_root.with_name(self._staging_root.name + ".cookies.txt"),
                self._download_target_url(),
                cookie_header,
                cookie_file,
            )
        except OSError:
            return cookie_file

    def _route_and_download(self) -> DownloadResult:
        """Resolve once, download with that result, and re-resolve only if stale.

        SourceInspector normally supplies the resolved source before this worker is
        created.  Non-preflight worker callers are normalized through the same
        SourceResolver here, so the downloader never performs a second simulation
        probe immediately after a successful resolution.
        """
        self._last_resolution_state = ResolutionState.SOURCE_FAILED
        self._temporary_refresh_required = False
        self._last_failure_kind = DownloadFailureKind.UNKNOWN
        self._reported_output_paths.clear()

        preflight_failure = self._ensure_preflight_resolution()
        if preflight_failure is not None:
            return preflight_failure
        planning_failure = self._ensure_execution_plan()
        if planning_failure is not None:
            return planning_failure

        result = self._route_and_download_once()
        if result.success or result.cancelled:
            return result

        refresh_needed = (
            self.request.temporary_source
            and self._temporary_source_needs_refresh(result)
        ) or self._preflight_source_needs_refresh(result)
        if not refresh_needed:
            return result

        refresh_failure = self._refresh_source()
        if refresh_failure is not None:
            return refresh_failure
        self._last_resolution_state = ResolutionState.SOURCE_FAILED
        self._temporary_refresh_required = False
        return self._route_and_download_once()

    def _ensure_preflight_resolution(self) -> DownloadResult | None:
        if self.request.preflight_resolved or self.request.force_profile:
            return None
        return self._resolve_original_source("Resolving source")

    def _ensure_execution_plan(self) -> DownloadResult | None:
        if self.request.execution_plan is not None or self.request.force_profile:
            return None
        mismatch = compatibility_error(
            self.request.mode,
            self.request.media_items,
            self.request.has_audio,
            self.request.has_video,
        )
        if mismatch:
            return DownloadResult(
                success=False,
                error=mismatch,
                failure_kind=DownloadFailureKind.MEDIA.value,
            )
        item = QueueItem(
            url=self.request.url,
            title=self.request.url,
            source_url=self.request.url,
            is_live=self.request.is_live,
            resolver_profile_id=self.request.preferred_profile_id,
            resolved_url=self.request.resolved_url,
            resolver_method=self.request.resolver_method,
            request_headers=self.request.request_headers,
            cookie_file=self.request.cookie_file,
            temporary_source=self.request.temporary_source,
            has_audio=self.request.has_audio,
            has_video=self.request.has_video,
            media_items=self.request.media_items,
            capability_evidence=self.request.capability_evidence,
            item_key=self.request.item_key,
            available_formats=self.request.available_formats,
            artist_override=self.request.artist_override,
            filename_override=self.request.filename_override,
        )
        try:
            plan = build_execution_plan(
                item,
                self.request.mode,
                self.request.quality,
                self.request.destination,
                self.profile_store.load(),
            )
        except PlanningError as exc:
            return DownloadResult(
                success=False,
                error=str(exc),
                failure_kind=DownloadFailureKind.MEDIA.value,
            )
        self._apply_execution_plan(plan)
        return None

    def _apply_execution_plan(self, plan: ExecutionPlan) -> None:
        self.request = replace(
            self.request,
            preferred_profile_id=plan.profile_id,
            preflight_resolved=True,
            force_profile=False,
            profile_snapshot=None,
            is_live=plan.is_live,
            resolved_url=plan.resolved_url,
            request_headers=plan.request_headers,
            cookie_file=plan.cookie_file,
            item_key=plan.item_key,
            available_formats=plan.available_formats,
            execution_plan=plan,
            artist_override=plan.artist_override,
            filename_override=plan.filename_override,
        )

    def _route_and_download_once(self) -> DownloadResult:
        mismatch = compatibility_error(self.request.mode, self.request.media_items,
                                       self.request.has_audio, self.request.has_video)
        if mismatch:
            return DownloadResult(success=False, error=mismatch,
                                  failure_kind=DownloadFailureKind.MEDIA.value)
        profiles = self.profile_store.load()
        self._emit_progress("Preparing ritual")

        snapshot = self.request.profile_snapshot
        plan = self.request.execution_plan
        preferred_id = (plan.profile_id if plan is not None else self.request.preferred_profile_id).strip()
        if self.request.force_profile and isinstance(snapshot, dict):
            profile = DownloadProfile.from_dict(snapshot)
            if not profile.id or not profile.name:
                return DownloadResult(
                    success=False,
                    error="The saved download profile is incomplete.",
                )
            profile.enabled = True
        else:
            profile = next(
                (item for item in profiles if item.id == preferred_id and item.enabled),
                None,
            )
            if profile is None:
                return DownloadResult(
                    success=False,
                    error="The resolved download profile is no longer available.",
                )

        if plan is not None and profile.handler != plan.handler:
            return DownloadResult(
                success=False,
                profile_id=profile.id,
                profile_name=profile.name,
                error="The execution plan no longer matches the selected download handler.",
                failure_kind=DownloadFailureKind.RUNTIME.value,
                checked_profiles=(profile.name,),
            )

        if not profile.supports_mode(self.request.mode):
            return DownloadResult(
                success=False,
                profile_id=profile.id,
                profile_name=profile.name,
                error=f"{profile.name}: {self.request.mode} is disabled",
                checked_profiles=(profile.name,),
            )

        missing = self._missing_programs(profile)
        if missing:
            return DownloadResult(
                success=False,
                profile_id=profile.id,
                profile_name=profile.name,
                error=f"{profile.name}: missing {', '.join(missing)}",
                failure_kind=DownloadFailureKind.RUNTIME.value,
                checked_profiles=(profile.name,),
            )

        self._current_profile_id = profile.id
        self._current_profile_name = profile.name
        self._set_accelerated(False)
        self._emit_progress("Summoning target")
        result = self._download_with_profile(profile)
        if self._cancel_requested:
            return self._cancelled_result((profile.name,))
        failure_kind = result.failure_kind
        if not result.success and not result.cancelled:
            classified = classify_download_failure(
                result.error,
                temporary_source=self.request.temporary_source,
            )
            self._last_failure_kind = classified
            failure_kind = failure_kind or classified.value
            if classified in {
                DownloadFailureKind.SESSION,
                DownloadFailureKind.AUTHENTICATION,
                DownloadFailureKind.MEDIA,
                DownloadFailureKind.NETWORK,
                DownloadFailureKind.SOURCE,
            }:
                state = classify_resolution_failure(result.error)
                if classified is DownloadFailureKind.SESSION:
                    state = ResolutionState.SESSION_EXPIRED
                self._last_resolution_state = state
            else:
                # Runtime, filesystem, and post-processing failures are terminal
                # download failures. They must not become source/fallback states.
                self._last_resolution_state = ResolutionState.RUNTIME_FAILURE
        return DownloadResult(
            success=result.success,
            cancelled=result.cancelled,
            profile_id=profile.id,
            profile_name=profile.name,
            title=result.title,
            output_path=result.output_path,
            error=result.error,
            failure_kind=failure_kind,
            checked_profiles=(profile.name,),
            profile_snapshot=profile.to_dict(),
            produced_output=result.produced_output,
            live_stopped=result.live_stopped,
        )

    def _missing_programs(self, profile: DownloadProfile) -> list[str]:
        if profile.handler == "gallery-dl":
            required = ["gallery-dl"]
            if self.request.mode == "audio":
                required.extend(AUDIO_EXTRACTION_PROGRAMS)
            return [name for name in required if not sandbox_program_ready(name)]
        return profile.missing_programs()

    def _preflight_source_needs_refresh(self, result: DownloadResult) -> bool:
        """Retry resolution only when the resolved network source went stale.

        Runtime, filesystem, profile-availability, merge, conversion, and other
        post-resolution failures are terminal here. Re-running source discovery
        would hide the real failure behind a fallback/challenge classification.
        """
        if not self.request.preflight_resolved:
            return False
        kind = classify_download_failure(
            result.error, temporary_source=self.request.temporary_source
        )
        if kind in {
            DownloadFailureKind.RUNTIME,
            DownloadFailureKind.FILESYSTEM,
            DownloadFailureKind.POSTPROCESSING,
            DownloadFailureKind.CANCELLED,
        }:
            return False
        lowered = str(result.error or "").casefold()
        return any(
            token in lowered
            for token in (
                "unsupported url",
                "no suitable extractor",
                "http error 403",
                "status code 403",
                "403 forbidden",
                "signature has expired",
                "token expired",
                "expired token",
                "session expired",
            )
        )

    def _temporary_source_needs_refresh(self, result: DownloadResult) -> bool:
        kind = classify_download_failure(result.error, temporary_source=True)
        if kind in {
            DownloadFailureKind.RUNTIME,
            DownloadFailureKind.FILESYSTEM,
            DownloadFailureKind.POSTPROCESSING,
            DownloadFailureKind.CANCELLED,
        }:
            return False
        if self._temporary_refresh_required or self._last_resolution_state is ResolutionState.SESSION_EXPIRED:
            return True
        return kind is DownloadFailureKind.SESSION

    def _refresh_source(self) -> DownloadResult | None:
        return self._resolve_original_source("Refreshing source")

    def _resolve_original_source(self, stage: str) -> DownloadResult | None:
        if self._cancel_requested:
            return self._cancelled_result()
        self._emit_progress(stage)
        resolver = SourceResolver(
            run_capture=lambda args, timeout=90: self._run_capture(args, timeout=timeout),
            run_capture_split=self._run_resolver_capture,
            cancel_check=lambda: self._cancel_requested,
            which_executable=sandbox_which,
            session_store=self.session_store,
            dynamic_discover_callback=_discover_dynamic_media,
        )
        resolved = resolver.resolve(
            self.profile_store.load(),
            self.request.url,
            self.request.mode,
        )
        if self._cancel_requested or resolved.state is ResolutionState.CANCELLED:
            return self._cancelled_result(resolved.checked_methods)
        if not resolved.success:
            return DownloadResult(
                success=False,
                error=resolved.error or "The media source could not be resolved.",
                checked_profiles=resolved.checked_methods,
            )
        try:
            self._apply_resolved_source(resolved)
        except PlanningError as exc:
            return DownloadResult(
                success=False,
                error=str(exc),
                failure_kind=DownloadFailureKind.MEDIA.value,
                checked_profiles=resolved.checked_methods,
            )
        return None

    def _apply_resolved_source(self, resolved: ResolvedSource) -> None:
        item = select_source_item(resolved, self.request.item_key)
        item.artist_override = self.request.artist_override
        item.filename_override = self.request.filename_override
        if self.profile_store is None:
            self.request = replace(
                self.request,
                is_live=item.is_live,
                resolved_url=item.resolved_url,
                resolver_method=item.resolver_method,
                request_headers=item.request_headers,
                cookie_file=item.cookie_file,
                temporary_source=item.temporary_source,
                has_audio=item.has_audio,
                has_video=item.has_video,
                media_items=item.media_items,
                capability_evidence=item.capability_evidence,
                item_key=item.item_key,
                available_formats=item.available_formats,
            )
            return
        plan = build_execution_plan(
            item,
            self.request.mode,
            self.request.quality,
            self.request.destination,
            self.profile_store.load(),
        )
        self.request = replace(
            self.request,
            url=plan.original_url,
            preferred_profile_id=plan.profile_id,
            preflight_resolved=True,
            force_profile=False,
            profile_snapshot=None,
            is_live=plan.is_live,
            resolved_url=plan.resolved_url,
            resolver_method=item.resolver_method,
            request_headers=plan.request_headers,
            cookie_file=plan.cookie_file,
            temporary_source=item.temporary_source,
            has_audio=item.has_audio,
            has_video=item.has_video,
            media_items=item.media_items,
            capability_evidence=item.capability_evidence,
            item_key=plan.item_key,
            available_formats=plan.available_formats,
            execution_plan=plan,
            artist_override=plan.artist_override,
            filename_override=plan.filename_override,
        )

    def _download_with_profile(self, profile: DownloadProfile) -> DownloadResult:
        if profile.handler == "yt-dlp":
            return self._download_ytdlp(profile)
        if profile.handler == "gallery-dl":
            return self._download_gallery_dl(profile)
        return DownloadResult(success=False, error="Unknown profile handler.")

    def _profile_destination(self, profile: DownloadProfile) -> Path:
        destination = self._staging_root or self.request.destination
        if profile.subfolder:
            destination = destination / profile.subfolder
        if self.request.artist_override:
            destination = destination / _windows_safe_name(
                self.request.artist_override, "Unknown"
            )
        destination.mkdir(parents=True, exist_ok=True)
        return destination

    @staticmethod
    def _unique_publish_path(path: Path) -> Path:
        if not path.exists():
            return path
        stem = path.stem or "Downloaded media"
        suffix = path.suffix
        counter = 1
        while True:
            candidate = path.with_name(f"{stem} ({counter}){suffix}")
            if not candidate.exists():
                return candidate
            counter += 1

    def _publish_completed_output(self, result: DownloadResult) -> DownloadResult:
        root = self._staging_root
        if root is None:
            return replace(
                result,
                success=False,
                output_verified=False,
                output_path="",
                error="Ghostblood lost the item staging workspace before publication.",
                failure_kind=DownloadFailureKind.FILESYSTEM.value,
            )
        staged = Path(result.output_path)
        try:
            staged_resolved = staged.resolve(strict=True)
            relative = staged_resolved.relative_to(root)
        except (OSError, ValueError):
            return replace(
                result,
                success=False,
                output_verified=False,
                output_path="",
                error="The verified output is outside the item staging workspace.",
                failure_kind=DownloadFailureKind.FILESYSTEM.value,
            )
        if not staged_resolved.is_file() or staged_resolved.stat().st_size <= 0:
            return replace(
                result,
                success=False,
                output_verified=False,
                output_path="",
                error="The verified staged output disappeared before publication.",
                failure_kind=DownloadFailureKind.FILESYSTEM.value,
            )

        # One common place for the typed filename, so every route (yt-dlp,
        # gallery-dl, direct, audio extraction) honors it. Already-named
        # outputs are a no-op.
        try:
            renamed = self._apply_filename_override(staged_resolved)
            if renamed != staged_resolved:
                staged_resolved = renamed.resolve(strict=True)
                relative = staged_resolved.relative_to(root)
        except (OSError, ValueError):
            pass

        try:
            with _PUBLISH_LOCK:
                # Reserve the name while holding the lock so two downloads that
                # finish together can never publish to the same path.
                target = self._unique_publish_path(self.request.destination / relative)
                target.parent.mkdir(parents=True, exist_ok=True)
                with open(target, "xb"):
                    pass
        except OSError as exc:
            return replace(
                result,
                success=False,
                output_verified=False,
                output_path="",
                error=f"Ghostblood verified the media but could not publish it: {exc}",
                failure_kind=DownloadFailureKind.FILESYSTEM.value,
            )
        try:
            try:
                os.replace(staged_resolved, target)
            except OSError as exc:
                if exc.errno != errno.EXDEV:
                    raise
                temporary = target.with_name(
                    f".{target.name}.ghostblood-publish-{uuid.uuid4().hex}.tmp"
                )
                try:
                    shutil.copy2(staged_resolved, temporary)
                    os.replace(temporary, target)
                    staged_resolved.unlink(missing_ok=True)
                finally:
                    temporary.unlink(missing_ok=True)
        except OSError as exc:
            try:
                if target.is_file() and target.stat().st_size == 0:
                    target.unlink()
            except OSError:
                pass
            return replace(
                result,
                success=False,
                output_verified=False,
                output_path="",
                error=f"Ghostblood verified the media but could not publish it: {exc}",
                failure_kind=DownloadFailureKind.FILESYSTEM.value,
            )
        self._published_output = target
        return replace(result, output_path=str(target), output_verified=True)

    def _apply_filename_override(self, output: Path) -> Path:
        requested = str(self.request.filename_override or "").strip()
        if not requested or not output.exists() or not output.is_file():
            return output
        stem = _filename_override_stem(requested, output_suffix=output.suffix)
        target = output.with_name(f"{stem}{output.suffix}")
        if target == output:
            return output
        if target.exists():
            suffix = output.suffix.lstrip(".") or "bin"
            target = _unique_path(output.parent, stem, suffix)
        shutil.move(str(output), str(target))
        return target

    def _emit_ytdlp_transfer_progress(
        self,
        state: dict[str, Any],
        stage: str,
        *,
        percent: float | None = None,
        downloaded_bytes: int | None = None,
        total_bytes: int | None = None,
        speed_bytes: float | None = None,
        eta_seconds: int | None = None,
        filename: str = "",
    ) -> None:
        """Coalesce yt-dlp's chunk-level progress into a UI-safe cadence."""

        raw_percent = percent
        if percent is not None:
            percent = max(0.0, min(100.0, float(percent)))
            # A transfer reaching 100% is not the same as the whole download
            # being complete. Keep one percent in reserve for merge/extract/
            # move/reconciliation work, and publish 100 only after final output.
            if not self.request.is_live:
                percent = min(99.0, percent)

        now = time.monotonic()
        last_emit = float(state.get("last_ytdlp_progress_emit", 0.0) or 0.0)
        last_percent = state.get("last_ytdlp_percent")
        last_raw = state.get("last_ytdlp_raw_percent")
        first = not bool(state.get("ytdlp_progress_reported"))
        completion_edge = (
            raw_percent is not None
            and float(raw_percent) >= 100.0
            and (last_raw is None or float(last_raw) < 100.0)
        )
        meaningful_delta = (
            percent is not None
            and last_percent is not None
            and abs(float(percent) - float(last_percent)) >= 1.0
        )
        should_emit = first or completion_edge or meaningful_delta or (now - last_emit) >= 0.10
        if not should_emit:
            return

        self._emit_progress(
            stage,
            percent=percent,
            downloaded_bytes=downloaded_bytes,
            total_bytes=total_bytes,
            speed_bytes=speed_bytes,
            eta_seconds=eta_seconds,
            filename=filename,
        )
        state["last_ytdlp_progress_emit"] = now
        state["last_ytdlp_percent"] = percent
        state["last_ytdlp_raw_percent"] = raw_percent
        state["ytdlp_progress_reported"] = True

    @staticmethod
    def _ytdlp_postprocess_stage(line: str) -> str:
        text = str(line or "").casefold()
        if "[merger]" in text or "merging formats" in text:
            return "Merging video and audio"
        if "[extractaudio]" in text or "extracting audio" in text:
            return "Extracting audio"
        if any(marker in text for marker in ("[videoconvertor]", "[videoremuxer]", "converting video", "remuxing video")):
            return "Converting video"
        if any(marker in text for marker in ("[audioconvert]", "[convertaudio]", "converting audio")):
            return "Converting audio"
        if any(
            marker in text
            for marker in (
                "[fixup",
                "[metadata]",
                "[embedthumbnail]",
                "[embedsubtitle]",
                "[subtitlesconvertor]",
                "[movefiles]",
                "deleting original file",
            )
        ):
            return "Finalizing media"
        return ""

    def _parse_ytdlp_line(
        self,
        line: str,
        state: dict[str, Any],
    ) -> None:
        if line.startswith("__GHOSTBLOOD_TITLE__:"):
            state["title"] = line.partition(":")[2].strip()
            return
        if line.startswith("__GHOSTBLOOD_FORMAT__:"):
            payload = line.partition(":")[2]
            vcodec, _separator, acodec = payload.partition("|")
            vcodec = vcodec.strip().lower()
            acodec = acodec.strip().lower()
            if self.request.mode == "audio":
                state["download_stage"] = (
                    "Downloading audio" if vcodec in {"", "none", "null"} else "Downloading media"
                )
            else:
                state["download_stage"] = "Downloading video"
            return
        if line.startswith("__GHOSTBLOOD_PROTOCOL__:"):
            protocol = line.partition(":")[2].strip().lower()
            state["protocol"] = protocol
            fragmented = any(
                marker in protocol
                for marker in ("m3u8", "dash", "http_dash_segments", "ism")
            )
            self._set_accelerated(fragmented)
            return
        if line.startswith("__GHOSTBLOOD_FILE__:"):
            state["output_path"] = line.partition(":")[2].strip()
            if state["output_path"]:
                reported = Path(state["output_path"])
                if reported not in self._reported_output_paths:
                    self._reported_output_paths.append(reported)
            self._emit_progress(
                "Finalizing output",
                percent=99.0,
                filename=Path(state["output_path"]).name if state["output_path"] else "",
            )
            return
        if line.startswith("__GHOSTBLOOD_PROGRESS__:"):
            payload = line.partition(":")[2]
            fields = payload.split("|", 6)
            fields.extend([""] * (7 - len(fields)))
            percent = _clean_number(fields[0])
            downloaded = _clean_int(fields[1])
            total = _clean_int(fields[2]) or _clean_int(fields[3])
            if percent is None and downloaded is not None and total:
                percent = (downloaded / total) * 100.0
            speed = _clean_number(fields[4])
            eta = _clean_int(fields[5])
            filename = fields[6].strip()
            if self.request.is_live:
                self._emit_recording_progress(
                    downloaded_bytes=downloaded,
                    speed_bytes=speed,
                    filename=filename,
                )
                return
            download_stage = state.get("download_stage", self._default_download_stage())
            self._emit_ytdlp_transfer_progress(
                state,
                download_stage,
                percent=percent,
                downloaded_bytes=downloaded,
                total_bytes=total,
                speed_bytes=speed,
                eta_seconds=eta,
                filename=filename,
            )
            return

        postprocess_stage = self._ytdlp_postprocess_stage(line)
        if postprocess_stage:
            self._emit_progress(postprocess_stage)
            return

        # Compatibility with standard yt-dlp output and local mock tools.
        match = re.search(r"\[download\]\s+([0-9.]+)%", line)
        if match:
            if self.request.is_live:
                self._emit_recording_progress()
                return
            self._emit_ytdlp_transfer_progress(
                state,
                state.get("download_stage", self._default_download_stage()),
                percent=float(match.group(1)),
            )

    def _download_ytdlp(self, profile: DownloadProfile) -> DownloadResult:
        executable = sandbox_which("yt-dlp")
        if executable is None:
            return DownloadResult(success=False, error="yt-dlp is not installed in the Ghostblood sandbox. Restart Ghostblood to retry setup.", failure_kind=DownloadFailureKind.RUNTIME.value)
        # Deno and FFmpeg are optional: without them yt-dlp still downloads
        # single-file formats from sites that do not need a JavaScript runtime.
        has_ffmpeg = sandbox_program_ready("ffmpeg") and sandbox_program_ready("ffprobe")
        if self.request.mode == "audio" and not self.request.is_live and not has_ffmpeg:
            return DownloadResult(
                success=False,
                error=(
                    "Audio-only downloads need FFmpeg, which is not installed. "
                    "Install the optional tools from the Ghostblood tools notice "
                    "(or restart Ghostblood and choose Install)."
                ),
                failure_kind=DownloadFailureKind.RUNTIME.value,
            )

        destination = self._profile_destination(profile)
        # Keep the existing template for ordinary downloads and add a timestamp
        # only to live recordings so repeated captures never collide.
        if self.request.filename_override:
            custom_stem = _filename_override_stem(
                self.request.filename_override
            ).replace("%", "%%")
            output_template = (
                f"{custom_stem}.%(ext)s"
                if self.request.artist_override
                else f"%(uploader|Unknown)s/{custom_stem}.%(ext)s"
            )
        elif self.request.artist_override:
            output_template = (
                "%(title)s [%(id)s] [%(epoch)s].%(ext)s"
                if self.request.is_live
                else "%(title)s [%(id)s].%(ext)s"
            )
        else:
            output_template = (
                "%(uploader|Unknown)s/%(title)s [%(id)s] [%(epoch)s].%(ext)s"
                if self.request.is_live
                else "%(uploader|Unknown)s/%(title)s [%(id)s].%(ext)s"
            )
        plan = self.request.execution_plan
        format_selector = (
            plan.selector
            if plan is not None
            else _format_selector(self.request.mode, self.request.quality, self.request.is_live)
        )
        if not has_ffmpeg and self.request.mode == "video" and not self.request.is_live:
            # No FFmpeg means no merging of separate video and audio streams.
            format_selector = (
                "worst[ext=mp4]/worst"
                if self.request.quality == "Lowest"
                else "best[ext=mp4]/best"
            )
        args = [
            executable,
            *ytdlp_runtime_args(),
            "--no-playlist",
            "--newline",
            "--no-colors",
            "--windows-filenames",
            "-P",
            str(destination),
            "-o",
            output_template,
            "-f",
            format_selector,
            "-S",
            plan.sort if plan is not None else _quality_sort(self.request.mode, self.request.quality),
            "--progress",
            "--progress-template",
            "download:__GHOSTBLOOD_PROGRESS__:%(progress._percent_str)s|%(progress.downloaded_bytes)s|%(progress.total_bytes)s|%(progress.total_bytes_estimate)s|%(progress.speed)s|%(progress.eta)s|%(info.title)s",
            "--print",
            "before_dl:__GHOSTBLOOD_TITLE__:%(title)s",
            "--print",
            "before_dl:__GHOSTBLOOD_FORMAT__:%(vcodec)s|%(acodec)s",
            "--print",
            "before_dl:__GHOSTBLOOD_PROTOCOL__:%(protocol)s",
            "--print",
            "after_move:__GHOSTBLOOD_FILE__:%(filepath)s",
        ]

        if self.request.acceleration_enabled and self.request.acceleration_connections > 1:
            args.extend(["--concurrent-fragments", str(self.request.acceleration_connections)])

        if self.request.is_live:
            # Write directly to the destination so a graceful Stop leaves a
            # playable capture even when the live source has no natural end.
            args.extend(["--no-part", "--hls-use-mpegts"])

        processing = plan.processing if plan is not None else (
            (("extract_audio",) if self.request.mode == "audio" and not self.request.is_live else ())
            if self.request.mode == "audio"
            else ("merge_mp4",)
        )
        if not has_ffmpeg:
            processing = tuple(
                step for step in processing if step not in {"extract_audio", "merge_mp4"}
            )
        audio_format = self._effective_audio_format(has_ffmpeg) if self.request.mode == "audio" else "original"
        if "extract_audio" in processing:
            if audio_format in AUDIO_FORMAT_TARGETS:
                # yt-dlp copies instead of re-encoding when the source already
                # is this codec (AAC for M4A), so nothing is lost twice.
                args.extend([
                    "-x", "--audio-format", audio_format,
                    "--audio-quality", audio_bitrate(self.request.quality).upper(),
                    "--embed-metadata",
                ])
                if audio_format == "mp3":
                    args.extend(["--postprocessor-args", "Metadata+ffmpeg_o:-id3v2_version 3"])
            else:
                args.extend(["-x", "--audio-format", "best"])
        if "merge_mp4" in processing:
            args.extend(["--merge-output-format", "mp4"])

        args.extend(self._ytdlp_request_context_args())
        args.append(self._download_target_url())
        state = {
            "title": "",
            "output_path": "",
            "download_stage": self._default_download_stage(),
            "protocol": "",
        }
        clock_stop = threading.Event()
        clock_thread: threading.Thread | None = None
        started = time.monotonic()
        self._live_started_at = started if self.request.is_live else None
        if self.request.is_live:
            self._emit_progress("Recording", elapsed_seconds=0)

            def emit_recording_clock() -> None:
                while not clock_stop.wait(1.0):
                    if self._cancel_requested or self._stop_requested:
                        continue
                    self._emit_progress(
                        "Recording",
                        elapsed_seconds=max(0, int(time.monotonic() - started)),
                        filename=state.get("title", ""),
                    )

            clock_thread = threading.Thread(
                target=emit_recording_clock,
                name="GhostbloodLiveClock",
                daemon=True,
            )
            clock_thread.start()

        try:
            self._live_recording_active = self.request.is_live
            if not self.request.is_live:
                self._emit_progress("Locating media")
            code, lines = self._run_process(
                args,
                line_callback=lambda line: self._parse_ytdlp_line(line, state),
                idle_timeout=_PROCESS_IDLE_TIMEOUT,
                idle_callback=lambda _seconds: self._emit_progress("Waiting for media response"),
            )
            balanced = ACCELERATION_LEVELS["Balanced"]
            if (
                code != 0
                and not self.request.is_live
                and not self._cancel_requested
                and "--concurrent-fragments" in args
                and self.request.acceleration_connections > balanced
                and looks_throttled("\n".join(lines[-40:]))
            ):
                # Fast or Maximum was refused (HTTP 429 or resets): try this
                # item once more at Balanced so a strict site still works.
                position = args.index("--concurrent-fragments") + 1
                args[position] = str(balanced)
                self._retry_note = "Site limited parallel pieces; retried at Balanced."
                self._emit_progress("Retrying at Balanced")
                code, lines = self._run_process(
                    args,
                    line_callback=lambda line: self._parse_ytdlp_line(line, state),
                    idle_timeout=_PROCESS_IDLE_TIMEOUT,
                    idle_callback=lambda _seconds: self._emit_progress("Waiting for media response"),
                )
        finally:
            self._live_recording_active = False
            clock_stop.set()
            self._live_started_at = None
            if clock_thread is not None and clock_thread.is_alive():
                clock_thread.join(timeout=2)
        if self._cancel_requested:
            return self._cancelled_result()
        if self.request.is_live:
            output = Path(state["output_path"]) if state["output_path"] else None
            if output is None or not output.exists():
                output = _new_output_file(destination, set())
            if output is not None and output.exists() and output.stat().st_size > 0:
                self._emit_progress(
                    "Finalizing",
                    percent=100.0,
                    filename=output.name,
                    elapsed_seconds=max(0, int(time.monotonic() - started)),
                )
                note = self._audio_format_note
                if self.request.mode == "audio" and audio_format in AUDIO_FORMAT_TARGETS:
                    output, note = self._convert_live_audio(output, audio_format)
                return DownloadResult(
                    success=True,
                    title=state["title"] or output.stem or "Live recording",
                    output_path=str(output),
                    live_stopped=bool(self._stop_requested),
                    note=note,
                )
        notes = " ".join(n for n in (self._retry_note, self._audio_format_note) if n)
        if code != 0:
            last = primary_error(lines, "yt-dlp failed")
            return DownloadResult(success=False, error=last, note=notes)

        return DownloadResult(
            success=True,
            title=state["title"] or Path(state["output_path"]).stem or "Downloaded media",
            output_path=state["output_path"],
            note=notes,
        )

    _audio_format_note = ""
    _retry_note = ""

    def _effective_audio_format(self, has_ffmpeg: bool) -> str:
        """The Audio Format to produce, or "original" when it cannot be made."""
        target = normalize_audio_format(self.request.audio_format)
        self._audio_format_note = ""
        if target not in AUDIO_FORMAT_TARGETS:
            return "original"
        label = AUDIO_FORMAT_LABELS.get(target, target)
        ffmpeg = sandbox_which("ffmpeg") if has_ffmpeg else None
        if not ffmpeg:
            self._audio_format_note = "Audio Format needs FFmpeg; saved in the original format."
            return "original"
        if not audio_format_supported(target, available_encoders(ffmpeg)):
            self._audio_format_note = (
                f"This FFmpeg cannot make {label}; saved in the original format."
            )
            return "original"
        return target

    def _convert_live_audio(self, recording: Path, target: str) -> tuple[Path, str]:
        """Convert a finished live audio recording; keep it if that fails."""
        result = extract_audio(
            recording,
            recording.parent,
            run_process=self._run_process,
            is_cancelled=lambda: self._cancel_requested,
            progress_callback=lambda stage, percent, filename: self._emit_progress(
                stage, percent=percent, filename=filename,
            ),
            target=target,
            quality=self.request.quality,
        )
        converted = Path(result.output_path) if result.success and result.output_path else None
        if converted is None or not converted.is_file() or converted.stat().st_size <= 0:
            if converted is not None:
                try:
                    converted.unlink(missing_ok=True)
                except OSError:
                    pass
            label = AUDIO_FORMAT_LABELS.get(target, target)
            return recording, f"The recording could not be converted to {label}; kept the original."
        try:
            recording.unlink()
        except OSError:
            pass
        return converted, ""

    def _parse_generic_progress(self, line: str, stage: str) -> None:
        """Compatibility parser for human-oriented downloader output."""
        matches = re.findall(r"(?<![0-9.])([0-9]{1,3}(?:\.[0-9]+)?)%", line)
        if not matches:
            return
        percent = max(0.0, min(100.0, float(matches[-1])))
        self._emit_progress(stage, percent=percent)

    def _parse_gallery_progress(
        self,
        line: str,
        stage: str,
        state: dict[str, Any],
    ) -> None:
        """Consume Ghostblood's newline-delimited gallery-dl progress records."""

        cleaned = str(line or "").strip()
        if cleaned.startswith(_GALLERY_START_PREFIX):
            path = cleaned[len(_GALLERY_START_PREFIX):].strip()
            state["filename"] = Path(path).name if path else ""
            state["started"] = True
            # gallery-dl has selected the destination file, but bytes have not
            # necessarily arrived yet. Keep the status honest until a real
            # transfer-progress record reports downloaded bytes.
            self._emit_progress("Connecting to media", filename=state["filename"])
            return

        if cleaned.startswith(_GALLERY_PROGRESS_PREFIX):
            payload = cleaned[len(_GALLERY_PROGRESS_PREFIX):]
            fields = payload.split("|", 3)
            fields.extend([""] * (4 - len(fields)))
            percent = _clean_number(fields[0])
            downloaded = _gallery_formatted_bytes(fields[1])
            total = _gallery_formatted_bytes(fields[2])
            speed = _gallery_formatted_bytes(fields[3])
            if percent is None and downloaded is not None and total:
                percent = (downloaded / total) * 100.0
            if percent is not None:
                percent = max(0.0, min(100.0, percent))

            transfer_started = bool((downloaded or 0) > 0 or (percent or 0.0) > 0.0)
            emitted_stage = stage if transfer_started else "Connecting to media"
            now = time.monotonic()
            last_emit = float(state.get("last_progress_emit", 0.0) or 0.0)
            last_percent = state.get("last_percent")
            percent_key = round(percent, 1) if percent is not None else None
            # gallery-dl can report once per received chunk. Throttle UI signals
            # to a responsive cadence while always allowing the first transfer
            # event and completion through.
            should_emit = (
                not state.get("transfer_reported")
                or percent_key == 100.0
                or (now - last_emit) >= 0.08
                or (percent_key is not None and last_percent is not None and percent_key - float(last_percent) >= 1.0)
            )
            if should_emit:
                self._emit_progress(
                    emitted_stage,
                    percent=percent,
                    downloaded_bytes=downloaded,
                    total_bytes=total,
                    speed_bytes=float(speed) if speed is not None else None,
                    filename=str(state.get("filename", "")),
                )
                state["last_progress_emit"] = now
                state["last_percent"] = percent_key
                if transfer_started:
                    state["transfer_reported"] = True
            return

        if cleaned.startswith(_GALLERY_PROGRESS_UNKNOWN_PREFIX):
            payload = cleaned[len(_GALLERY_PROGRESS_UNKNOWN_PREFIX):]
            fields = payload.split("|", 1)
            fields.extend([""] * (2 - len(fields)))
            downloaded = _gallery_formatted_bytes(fields[0])
            speed = _gallery_formatted_bytes(fields[1])
            transfer_started = bool((downloaded or 0) > 0)
            emitted_stage = stage if transfer_started else "Connecting to media"
            now = time.monotonic()
            last_emit = float(state.get("last_progress_emit", 0.0) or 0.0)
            if not state.get("transfer_reported") or (now - last_emit) >= 0.12:
                self._emit_progress(
                    emitted_stage,
                    downloaded_bytes=downloaded,
                    speed_bytes=float(speed) if speed is not None else None,
                    filename=str(state.get("filename", "")),
                )
                state["last_progress_emit"] = now
                if transfer_started:
                    state["transfer_reported"] = True
            return

        if cleaned.startswith(_GALLERY_SUCCESS_PREFIX):
            path = cleaned[len(_GALLERY_SUCCESS_PREFIX):].strip()
            if path:
                state["filename"] = Path(path).name
            return

        if cleaned.startswith(_GALLERY_SKIP_PREFIX):
            return

        # Older gallery-dl versions or user-local configurations may still
        # produce the standard percentage line. Keep that path as a fallback.
        self._parse_generic_progress(cleaned, stage)

    def _reconcile_completed_output(self, result: DownloadResult) -> DownloadResult:
        """Resolve one exact final file inside this item's private workspace.

        Downloader-reported final paths are authoritative when they exist and are
        valid. A workspace scan is only a compatibility fallback for handlers that
        cannot report their final path, and it succeeds only when exactly one
        plausible media file remains. Ghostblood never scans the user destination
        to guess which file belongs to the current item.
        """
        root = self._staging_root
        if root is None:
            return replace(
                result,
                success=False,
                output_path="",
                error="Ghostblood could not locate the item staging workspace.",
                failure_kind=DownloadFailureKind.FILESYSTEM.value,
            )

        media_suffixes = _MEDIA_FILENAME_SUFFIXES
        incomplete_suffixes = (".part", ".ytdl", ".tmp", ".temp")

        def valid_workspace_file(path: Path, *, reported: bool) -> Path | None:
            try:
                resolved = path.resolve(strict=True)
                resolved.relative_to(root)
                if not resolved.is_file() or resolved.stat().st_size <= 0:
                    return None
            except (OSError, ValueError):
                return None
            if resolved.name.casefold().endswith(incomplete_suffixes):
                return None
            if not reported and resolved.suffix.casefold() not in media_suffixes:
                return None
            return resolved

        reported_paths: list[Path] = []
        raw_output = str(result.output_path or "").strip()
        if raw_output:
            path = Path(raw_output)
            if path not in reported_paths:
                reported_paths.append(path)
        for path in self._reported_output_paths:
            if path not in reported_paths:
                reported_paths.append(path)

        # yt-dlp's after_move record is the final processing output. Prefer the
        # most recent valid reported path without ranking sibling files.
        for path in reversed(reported_paths):
            output = valid_workspace_file(path, reported=True)
            if output is not None:
                return replace(
                    result,
                    title=result.title or output.stem or "Downloaded media",
                    output_path=str(output),
                )

        candidates: list[Path] = []
        try:
            for path in root.rglob("*"):
                output = valid_workspace_file(path, reported=False)
                if output is not None:
                    candidates.append(output)
        except OSError:
            candidates = []

        unique = list(dict.fromkeys(candidates))
        if len(unique) == 1:
            output = unique[0]
            return replace(
                result,
                title=result.title or output.stem or "Downloaded media",
                output_path=str(output),
            )

        if len(unique) > 1:
            error = (
                "The downloader finished, but it did not identify one exact final "
                "media file in the item staging workspace. Nothing was published."
            )
        else:
            error = (
                "The downloader finished, but no valid final media file was found "
                "in the item staging workspace. Nothing was published."
            )
        return replace(
            result,
            success=False,
            output_path="",
            error=error,
            failure_kind=DownloadFailureKind.FILESYSTEM.value,
        )

    def _download_gallery_dl(self, profile: DownloadProfile) -> DownloadResult:
        # gallery-dl-owned sources must stay inside gallery-dl's request and
        # extractor context. The old segmented acceleration path re-resolved a
        # direct URL and downloaded it outside the handler, which recreated the
        # same authority bug as the gallery-dl -> yt-dlp handoff. yt-dlp keeps
        # its own native fragment concurrency; gallery-dl execution remains
        # handler-owned unless a resolver explicitly plans another executor.
        return self._download_gallery_dl_standard(profile)

    def _extract_downloaded_audio(
        self,
        media_file: Path,
        destination: Path,
    ) -> DownloadResult:
        result = extract_audio(
            media_file,
            destination,
            run_process=self._run_process,
            is_cancelled=lambda: self._cancel_requested,
            progress_callback=lambda stage, percent, filename: self._emit_progress(
                stage,
                percent=percent,
                filename=filename,
            ),
            target=self._effective_audio_format(True),
            quality=self.request.quality,
        )
        if result.cancelled:
            return self._cancelled_result()
        if not result.success:
            return DownloadResult(success=False, error=result.error)

        output = self._apply_filename_override(Path(result.output_path))
        return DownloadResult(
            success=True,
            title=output.stem,
            output_path=str(output),
            note=self._audio_format_note,
        )

    def _download_gallery_dl_standard(self, profile: DownloadProfile) -> DownloadResult:
        gallery_dl = sandbox_which("gallery-dl")
        if gallery_dl is None:
            return DownloadResult(success=False, error="gallery-dl is not installed.", failure_kind=DownloadFailureKind.RUNTIME.value)

        destination = self._profile_destination(profile)
        output_mode = _gallery_output_mode_option()

        def gallery_args(target: Path) -> list[str]:
            return [
                gallery_dl,
                "--no-input",
                "--config-ignore",  # GB-014: never read the user's own gallery-dl config
                *self._gallery_cookie_args(),
                "-D",
                str(target),
                "--windows-filenames",
                "-o",
                "downloader.progress=0.0",
                "-o",
                f"output.mode={output_mode}",
                "-o",
                "output.ansi=false",
                "-o",
                "output.shorten=false",
                "-o",
                'output.stdout={"line_buffering":true,"write_through":true}',
                "-o",
                'output.stderr={"line_buffering":true,"write_through":true}',
                *self._gallery_item_selection_args(),
                self._download_target_url(),
            ]

        if self.request.mode == "video":
            before = _file_snapshot(destination)
            stage = "Downloading video"
            state: dict[str, Any] = {"filename": "", "started": False}
            # gallery-dl may still be resolving the extractor and final media
            # URL here. Do not claim a download until its output.start event.
            self._emit_progress("Locating media")
            code, lines = self._run_process(
                gallery_args(destination),
                line_callback=lambda line: self._parse_gallery_progress(
                    line, stage, state
                ),
                idle_timeout=_PROCESS_IDLE_TIMEOUT,
                idle_callback=lambda _seconds: self._emit_progress("Waiting for media response"),
            )
            if self._cancel_requested:
                return self._cancelled_result()
            if code != 0:
                last = primary_error(lines, "gallery-dl failed")
                return DownloadResult(success=False, error=last)
            # Handler-backed gallery execution may legitimately hide its
            # direct media URL until download time. Do not choose a newest or
            # largest file here. Leave final-file identity to the shared staging
            # reconciler, which succeeds only when one plausible media file
            # remains.
            self._emit_progress(
                "Finalizing",
                percent=100.0,
                filename=state.get("filename", ""),
            )
            return DownloadResult(
                success=True,
                title="Downloaded media",
                output_path="",
            )

        with tempfile.TemporaryDirectory(prefix="ghostblood-gallery-dl-") as temp_name:
            temp_dir = Path(temp_name)
            stage = "Downloading source media"
            state: dict[str, Any] = {"filename": "", "started": False}
            self._emit_progress("Locating source media")
            code, lines = self._run_process(
                gallery_args(temp_dir),
                line_callback=lambda line: self._parse_gallery_progress(
                    line, stage, state
                ),
                idle_timeout=_PROCESS_IDLE_TIMEOUT,
                idle_callback=lambda _seconds: self._emit_progress("Waiting for media response"),
            )
            if self._cancel_requested:
                return self._cancelled_result()
            if code != 0:
                last = primary_error(lines, "gallery-dl failed")
                return DownloadResult(success=False, error=last)

            media_files = [
                path for path in temp_dir.rglob("*")
                if path.is_file() and path.suffix.casefold() in _MEDIA_FILENAME_SUFFIXES
            ]
            if not media_files:
                return DownloadResult(success=False, error="No media file was downloaded.")
            if len(media_files) != 1:
                return DownloadResult(
                    success=False,
                    error=(
                        "The source produced multiple media files. Ghostblood "
                        "cannot choose one safely."
                    ),
                    failure_kind=DownloadFailureKind.MEDIA.value,
                )

            return self._extract_downloaded_audio(media_files[0], destination)

    def _cleanup_cancelled_download(self) -> None:
        # Every in-progress artifact belongs to this worker's private staging
        # workspace. Cancellation therefore never has to infer which files in
        # the user's destination are safe to delete.
        if not self._keep_partial:
            self._cleanup_staging_workspace()



class SourceInspector(QThread):
    status_changed = Signal(str)
    finished_result = Signal(object)

    # Playlist entries are inspected this many at a time.
    _PARALLEL_INSPECTIONS = 4

    def __init__(
        self,
        profile_store: ProfileStore,
        url: str,
        mode: str,
        parent=None,
        session_store: SiteSessionStore | None = None,
    ) -> None:
        super().__init__(parent)
        self.profile_store = profile_store
        self.url = url
        self.mode = mode
        # Inspections can run side by side, so every live process is tracked and
        # cancel() reaches all of them.
        self._active_processes: set[subprocess.Popen[str]] = set()
        self._process_lock = threading.Lock()
        self._cancel_requested = False
        self.session_store = session_store

    def run(self) -> None:
        try:
            result = self._inspect()
        except Exception as exc:
            result = ResolvedSource(
                success=False,
                state=ResolutionState.SOURCE_FAILED,
                original_url=self.url,
                error=str(exc),
            )
        self.finished_result.emit(result)

    @staticmethod
    def _terminate_process(process: subprocess.Popen[str]) -> None:
        if process.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            else:
                os.killpg(os.getpgid(process.pid), signal.SIGTERM)
        except Exception:
            try:
                process.terminate()
            except Exception:
                pass

    def cancel(self) -> None:
        self._cancel_requested = True
        with self._process_lock:
            processes = list(self._active_processes)

        def stop() -> None:
            for process in processes:
                self._terminate_process(process)

        # GB-020: taskkill can take a while; never on the GUI thread.
        threading.Thread(target=stop, name="inspect-stop", daemon=True).start()

    def _run_capture(
        self, args: list[str], timeout: int = 90, *, split_stderr: bool = False
    ) -> tuple[int, str] | tuple[int, str, str]:
        if self._cancel_requested:
            return (130, "", "") if split_stderr else (130, "")
        creationflags = 0
        start_new_session = False
        if os.name == "nt":
            creationflags |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
            creationflags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            start_new_session = True
        process = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE if split_stderr else subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
            start_new_session=start_new_session,
        )
        with self._process_lock:
            self._active_processes.add(process)
        try:
            if self._cancel_requested:
                # cancel() ran between the check above and registration.
                self._terminate_process(process)
            stdout, stderr = process.communicate(timeout=timeout)
            if split_stderr:
                return process.returncode, stdout, stderr or ""
            return process.returncode, stdout
        except subprocess.TimeoutExpired:
            # A timeout ends only this command. It is not a user cancellation
            # and must not stop the other inspections.
            self._terminate_process(process)
            try:
                process.communicate(timeout=5)
            except Exception:
                pass
            return (124, "", "") if split_stderr else (124, "")
        finally:
            with self._process_lock:
                self._active_processes.discard(process)

    def _run_capture_split(
        self, args: list[str], timeout: int = 90
    ) -> tuple[int, str, str]:
        result = self._run_capture(args, timeout, split_stderr=True)
        assert len(result) == 3
        return result

    def _resolver(self) -> SourceResolver:
        return SourceResolver(
            run_capture=self._run_capture,
            run_capture_split=self._run_capture_split,
            status_callback=self.status_changed.emit,
            cancel_check=lambda: self._cancel_requested,
            which_executable=sandbox_which,
            session_store=self.session_store,
            dynamic_discover_callback=_discover_dynamic_media,
            max_parallel_inspections=self._PARALLEL_INSPECTIONS,
        )

    def _inspect(self) -> ResolvedSource:
        return self._resolver().resolve(self.profile_store.load(), self.url, self.mode)


class PlayerInspector(SourceInspector):
    """Check one embedded player of a page again (after signing in to its site).

    ``url`` stays the page, so the files found belong to the page and a later
    refresh of the page finds them again; only ``player_url`` is inspected.
    """

    def __init__(
        self,
        profile_store: ProfileStore,
        page_url: str,
        player_url: str,
        mode: str,
        parent=None,
        session_store: SiteSessionStore | None = None,
    ) -> None:
        super().__init__(profile_store, page_url, mode, parent, session_store=session_store)
        self.player_url = player_url

    def _inspect(self) -> ResolvedSource:
        return self._resolver().resolve_player(
            self.profile_store.load(), self.url, self.player_url, self.mode
        )


def _quarantine_corrupt_history(history_file: Path) -> None:
    """Keep an unreadable history file beside the new one instead of losing it."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = history_file.with_name(f"{history_file.stem}.corrupt-{stamp}{history_file.suffix}")
    counter = 1
    while target.exists():
        target = history_file.with_name(
            f"{history_file.stem}.corrupt-{stamp}-{counter}{history_file.suffix}"
        )
        counter += 1
    try:
        history_file.replace(target)
    except OSError:
        pass


def _append_history_record_unlocked(history_file: Path, section: str, record: dict) -> None:
    _append_history_records_unlocked(history_file, section, [record])


def _append_history_records_unlocked(history_file: Path, section: str, records: list[dict]) -> None:
    try:
        data = json.loads(history_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        data = {"completed": [], "cancelled": [], "failed": []}
    except (OSError, ValueError):
        # Undecodable or malformed JSON: set it aside, never overwrite it.
        _quarantine_corrupt_history(history_file)
        data = {"completed": [], "cancelled": [], "failed": []}
    if not isinstance(data, dict):
        _quarantine_corrupt_history(history_file)
        data = {"completed": [], "cancelled": [], "failed": []}
    for key in ("completed", "cancelled", "failed"):
        if not isinstance(data.get(key), list):
            data[key] = []
    if section not in data:
        raise ValueError(f"Unknown history section: {section}")
    data[section].extend(records)
    write_text_atomic(history_file, json.dumps(data, indent=2, ensure_ascii=False) + "\n")  # GB-027


def _update_completed_history_output_unlocked(
    history_file: Path,
    old_output_path: str | Path,
    new_output_path: str | Path,
    *,
    title: str = "",
) -> bool:
    """Update the most recent completed record after a post-download rename."""

    try:
        data = json.loads(history_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(data, dict) or not isinstance(data.get("completed"), list):
        return False

    old_key = os.path.normcase(os.path.normpath(str(old_output_path)))
    changed = False
    for record in reversed(data["completed"]):
        if not isinstance(record, dict):
            continue
        current = str(record.get("output_path", "") or "")
        if os.path.normcase(os.path.normpath(current)) != old_key:
            continue
        record["output_path"] = str(new_output_path)
        cleaned_title = str(title).strip()
        if cleaned_title:
            record["title"] = cleaned_title
        changed = True
        break

    if not changed:
        return False
    try:
        temporary = history_file.with_name(history_file.name + f".{uuid.uuid4().hex}.tmp")
        temporary.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(history_file)
    except OSError:
        return False
    return True


_HISTORY_LOCK = threading.RLock()
_PUBLISH_LOCK = threading.Lock()


def append_history_record(history_file: Path, section: str, record: dict) -> None:
    with _HISTORY_LOCK:
        _append_history_record_unlocked(history_file, section, record)


def append_history_records(history_file: Path, section: str, records: list[dict]) -> None:
    """Several records in one read-modify-write (GB-025)."""
    if not records:
        return
    with _HISTORY_LOCK:
        _append_history_records_unlocked(history_file, section, records)


def update_completed_history_output(
    history_file: Path,
    old_output_path: str | Path,
    new_output_path: str | Path,
    *,
    title: str = "",
) -> bool:
    """Update the most recent completed record after a post-download rename."""
    with _HISTORY_LOCK:
        return _update_completed_history_output_unlocked(
            history_file, old_output_path, new_output_path, title=title
        )


def clear_history_file(history_file: Path) -> None:
    with _HISTORY_LOCK:
        _clear_history_file_unlocked(history_file)


def read_history(history_file: Path) -> dict[str, list[dict]]:
    try:
        data = json.loads(history_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = {}
    output: dict[str, list[dict]] = {}
    for key in ("completed", "cancelled", "failed"):
        value = data.get(key, []) if isinstance(data, dict) else []
        output[key] = value if isinstance(value, list) else []
    return output


def _clear_history_file_unlocked(history_file: Path) -> None:
    temporary = history_file.with_name(history_file.name + f".{uuid.uuid4().hex}.tmp")
    temporary.write_text(
        json.dumps({"completed": [], "cancelled": [], "failed": []}, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(history_file)


def export_history_file(history_file: Path, output_file: Path) -> int:
    data = read_history(history_file)
    total = sum(len(records) for records in data.values())
    if total == 0:
        return 0
    payload = {
        "application": "Ghostblood",
        "exported_at": _now_iso(),
        "completed": data["completed"],
        "cancelled": data["cancelled"],
        "failed": data["failed"],
    }
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return total


def _base_history_record(request: DownloadRequest, result: DownloadResult) -> dict:
    return {
        "url": request.url,
        "mode": request.mode,
        "profile": result.profile_name,
        "profile_id": result.profile_id,
        "quality": request.quality,
        "destination": str(request.destination),
        "output_path": result.output_path,
        "output_verified": result.output_verified,
        "output_contract": {"mode": request.output_contract.mode,
                            "quality": request.output_contract.quality,
                            "quality_policy": request.output_contract.quality_policy,
                            "container_policy": request.output_contract.container_policy},
        "requested_output": {
            "media_type": request.output_contract.mode,
            "quality": request.output_contract.quality,
            "quality_policy": request.output_contract.quality_policy,
            "container_policy": request.output_contract.container_policy,
        },
        "produced_output": dict(result.produced_output or {}),
        "live_stopped": bool(result.live_stopped),
        "source_type": request.source_type,
        "queue_name": request.queue_name,
        "queue_index": request.queue_index,
        "queue_total": request.queue_total,
        "profile_snapshot": result.profile_snapshot or {},
        "is_live": request.is_live,
        "resolver_method": request.resolver_method,
        "temporary_source": request.temporary_source,
        "has_audio": request.has_audio, "has_video": request.has_video,
        "capability_evidence": list(request.capability_evidence),
        "item_key": request.item_key,
        "execution_plan": request.execution_plan.history_summary() if request.execution_plan is not None else {},
    }


def history_record(request: DownloadRequest, result: DownloadResult) -> dict:
    record = _base_history_record(request, result)
    record.update(
        title=result.title or "Untitled download",
        completed_at=_now_iso(),
    )
    return record


def cancelled_history_record(request: DownloadRequest, result: DownloadResult) -> dict:
    record = _base_history_record(request, result)
    record.update(
        title=result.title or "Cancelled download",
        checked_profiles=list(result.checked_profiles),
        status="Cancelled",
        cancelled_at=_now_iso(),
    )
    return record


def failed_history_record(request: DownloadRequest, result: DownloadResult) -> dict:
    record = _base_history_record(request, result)
    record.pop("output_path", None)
    record.update(
        title=result.title or "Failed download",
        error=result.error,
        failure_kind=result.failure_kind,
        checked_profiles=list(result.checked_profiles),
        status="Failed",
        failed_at=_now_iso(),
    )
    return record
