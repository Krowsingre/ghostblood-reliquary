from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol

from .profiles import SUPPORTED_HANDLERS
from .runtime_tools import (
    configure_sandbox_runtime,
    last_recovery_outcome,
    sandbox_program_ready,
    sandbox_storage_error,
)
from .update_transaction import active_update_root


_STALE_TEMP_SECONDS = 24 * 60 * 60
_RUNTIME_TOOLS = ("deno", "ffmpeg", "ffprobe")


class StartupPaths(Protocol):
    app_data: Path
    temporary: Path
    logs: Path
    runtime: Path
    runtime_profiles: Path
    runtime_tools: Path


@dataclass(frozen=True)
class StartupCleanupResult:
    removed_paths: tuple[Path, ...] = ()
    failed_paths: tuple[Path, ...] = ()


@dataclass(frozen=True)
class StartupBootstrapResult:
    ready_handlers: tuple[str, ...]
    available_runtime_tools: tuple[str, ...]
    recovered_update: bool = False
    recovery_outcome: str = "no-recovery-required"
    cleanup: StartupCleanupResult = StartupCleanupResult()
    diagnostic_file: Path | None = None


class StartupBootstrapError(RuntimeError):
    def __init__(self, stage: str, detail: str, *, diagnostic_file: Path | None = None) -> None:
        self.stage = str(stage or "startup").strip() or "startup"
        self.detail = str(detail or "Unknown startup failure").strip() or "Unknown startup failure"
        self.diagnostic_file = diagnostic_file
        super().__init__(f"{self.stage}: {self.detail}")


def _atomic_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, raw_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    os.close(fd)
    temporary = Path(raw_name)
    try:
        temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _write_probe(directory: Path, label: str) -> None:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if not directory.is_dir():
            raise OSError("path is not a directory")
        fd, raw_name = tempfile.mkstemp(prefix=".startup-probe-", dir=str(directory))
        os.close(fd)
        probe = Path(raw_name)
        replacement = probe.with_suffix(".ok")
        probe.write_bytes(b"ghostblood-startup-probe")
        os.replace(probe, replacement)
        replacement.unlink(missing_ok=True)
    except OSError as exc:
        try:
            if "probe" in locals():
                probe.unlink(missing_ok=True)
            if "replacement" in locals():
                replacement.unlink(missing_ok=True)
        except OSError:
            pass
        raise StartupBootstrapError(
            "Storage preparation failed",
            f"Ghostblood cannot safely write to its {label}: {exc}",
        ) from exc


def preflight_startup_storage(paths: StartupPaths) -> None:
    """Prove the writable startup boundary before runtime state is published."""
    _write_probe(Path(paths.app_data), "application-data folder")
    _write_probe(Path(paths.temporary), "temporary-data folder")
    _write_probe(Path(paths.logs), "log folder")

    runtime_error = sandbox_storage_error(paths.app_data)
    if runtime_error:
        raise StartupBootstrapError("Runtime preparation failed", runtime_error)


def _entry_is_stale(path: Path, now: float, stale_after: float) -> bool:
    try:
        return now - path.lstat().st_mtime >= stale_after
    except OSError:
        return False


def _remove_owned_entry(path: Path) -> bool:
    try:
        if path.is_symlink() or path.is_file():
            path.unlink(missing_ok=True)
        elif path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    except OSError:
        return False
    return True


def cleanup_stale_startup_state(
    paths: StartupPaths,
    *,
    now: float | None = None,
    stale_after: float = _STALE_TEMP_SECONDS,
) -> StartupCleanupResult:
    """Remove only stale Ghostblood-owned temporary/staging remnants.

    Fresh files are deliberately preserved. This matters if a second process was
    launched while another Ghostblood instance is still finishing work. The
    active update journal is never touched here; transactional recovery owns it.
    """
    current_time = time.time() if now is None else float(now)
    threshold = max(60.0, float(stale_after))
    candidates: list[Path] = []

    temporary = Path(paths.temporary)
    temporary.mkdir(parents=True, exist_ok=True)
    try:
        candidates.extend(temporary.iterdir())
    except OSError:
        pass

    runtime = Path(paths.runtime)
    if runtime.is_dir():
        try:
            candidates.extend(
                child
                for child in runtime.iterdir()
                if child.name.startswith((".runtime-setup-", ".initial-setup-backup-", ".write-probe-"))
            )
        except OSError:
            pass

    # Atomic metadata/profile writes can leave a .tmp file if the process dies
    # after the real file is safely published. Remove only old, non-authoritative
    # remnants. Current active executable backups and transaction journals are not
    # part of this cleanup contract.
    for root in (Path(paths.runtime_tools), Path(paths.runtime_profiles)):
        if not root.is_dir():
            continue
        try:
            candidates.extend(
                child
                for child in root.rglob("*.tmp")
                if child.is_file() or child.is_symlink()
            )
        except OSError:
            pass

    removed: list[Path] = []
    failed: list[Path] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = os.path.normcase(str(candidate.resolve(strict=False)))
        if key in seen or not _entry_is_stale(candidate, current_time, threshold):
            continue
        seen.add(key)
        if _remove_owned_entry(candidate):
            removed.append(candidate)
        else:
            failed.append(candidate)

    return StartupCleanupResult(tuple(removed), tuple(failed))


def _startup_diagnostic_payload(
    *,
    status: str,
    stage: str,
    detail: str,
    recovered_update: bool,
    cleanup: StartupCleanupResult,
    recovery_outcome: str = "no-recovery-required",
    ready_handlers: tuple[str, ...] = (),
    available_runtime_tools: tuple[str, ...] = (),
) -> dict:
    return {
        "schema_version": 1,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "status": status,
        "stage": stage,
        "detail": detail,
        "recovered_interrupted_update": bool(recovered_update),
        "recovery_outcome": str(recovery_outcome),
        "removed_stale_paths": [str(path) for path in cleanup.removed_paths],
        "cleanup_failures": [str(path) for path in cleanup.failed_paths],
        "ready_handlers": list(ready_handlers),
        "available_runtime_tools": list(available_runtime_tools),
    }


def write_startup_diagnostic(paths: StartupPaths, payload: dict) -> Path | None:
    path = Path(paths.logs) / "startup-last.json"
    try:
        _atomic_json(path, payload)
    except OSError:
        return None
    return path


def perform_startup_bootstrap(
    paths: StartupPaths,
    *,
    progress: Callable[[str, int], None] | None = None,
) -> StartupBootstrapResult:
    """Prepare the current product state before constructing the main window.

    Missing profiles or media tools are valid here because a genuinely fresh
    install intentionally starts empty until Initial Setup runs. Corrupt active
    transaction state, an unwritable application-data boundary, or failure to
    publish the one private runtime are startup-fatal and remain on the launch
    surface instead of exposing Home with uncertain state.
    """
    cleanup = StartupCleanupResult()
    recovered_update = False
    recovery_outcome = "no-recovery-required"

    def report(stage: str, value: int) -> None:
        if progress is not None:
            progress(stage, int(value))

    try:
        report("storage", 5)
        preflight_startup_storage(paths)
        report("cleanup", 10)
        cleanup = cleanup_stale_startup_state(paths)
        report("cleanup", 14)

        report("runtime", 18)
        try:
            configure_sandbox_runtime(paths.app_data)
        except Exception as exc:
            recovery_outcome = last_recovery_outcome().value
            if active_update_root(paths.app_data).is_dir():
                raise StartupBootstrapError(
                    "Update recovery failed",
                    "Ghostblood could not safely restore the interrupted update. The journal was preserved for recovery instead of publishing a potentially mixed runtime.",
                ) from exc
            raise StartupBootstrapError(
                "Runtime preparation failed",
                str(exc) or exc.__class__.__name__,
            ) from exc
        recovery = last_recovery_outcome()
        recovered_update = recovery.restored
        recovery_outcome = recovery.value
        report("runtime", 58)

        ready_handlers: list[str] = []
        handlers = tuple(SUPPORTED_HANDLERS)
        for index, handler in enumerate(handlers, start=1):
            if sandbox_program_ready(handler, app_data=paths.app_data):
                ready_handlers.append(handler)
            report("profiles", 60 + round(10 * index / max(1, len(handlers))))

        # Readiness is contract-aware. A runnable but below-minimum private
        # dependency stays unavailable until Initial Setup repairs it.
        available_runtime_tools = tuple(
            name
            for name in _RUNTIME_TOOLS
            if sandbox_program_ready(name, app_data=paths.app_data)
        )
        report("dependencies", 72)

        payload = _startup_diagnostic_payload(
            status="ready",
            stage="complete",
            detail="Ghostblood startup bootstrap completed.",
            recovered_update=recovered_update,
            recovery_outcome=recovery_outcome,
            cleanup=cleanup,
            ready_handlers=tuple(sorted(ready_handlers)),
            available_runtime_tools=available_runtime_tools,
        )
        diagnostic = write_startup_diagnostic(paths, payload)
        return StartupBootstrapResult(
            ready_handlers=tuple(sorted(ready_handlers)),
            available_runtime_tools=available_runtime_tools,
            recovered_update=recovered_update,
            recovery_outcome=recovery_outcome,
            cleanup=cleanup,
            diagnostic_file=diagnostic,
        )
    except StartupBootstrapError as exc:
        payload = _startup_diagnostic_payload(
            status="failed",
            stage=exc.stage,
            detail=exc.detail,
            recovered_update=recovered_update,
            recovery_outcome=recovery_outcome,
            cleanup=cleanup,
        )
        diagnostic = write_startup_diagnostic(paths, payload)
        raise StartupBootstrapError(exc.stage, exc.detail, diagnostic_file=diagnostic) from exc
    except Exception as exc:
        detail = str(exc) or exc.__class__.__name__
        payload = _startup_diagnostic_payload(
            status="failed",
            stage="Startup bootstrap failed",
            detail=detail,
            recovered_update=recovered_update,
            cleanup=cleanup,
        )
        diagnostic = write_startup_diagnostic(paths, payload)
        raise StartupBootstrapError(
            "Startup bootstrap failed",
            detail,
            diagnostic_file=diagnostic,
        ) from exc
