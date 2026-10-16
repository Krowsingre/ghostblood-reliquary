"""Single-instance lock, crash logging and the support diagnostics bundle."""
from __future__ import annotations

import faulthandler
import sys
import threading
import traceback
import zipfile
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QLockFile

from .diagnostics import environment_line, redact_text
from .version import APP_VERSION

CRASH_LOG_NAME = "crash-log.txt"
_MAX_CRASH_LOG_BYTES = 500_000
_open_crash_file = None


def acquire_single_instance(app_data: Path) -> QLockFile | None:
    """Return the held lock, or None when another Ghostblood already runs."""
    app_data = Path(app_data)
    try:
        app_data.mkdir(parents=True, exist_ok=True)
        lock = QLockFile(str(app_data / "ghostblood.lock"))
        lock.setStaleLockTime(0)  # a lock left by a crashed process is reclaimed
        if lock.tryLock(0):
            return lock
        return None
    except Exception:
        # Never block startup because locking itself is unavailable.
        return _LockUnavailable()  # type: ignore[return-value]


class _LockUnavailable:
    def unlock(self) -> None:
        return None


def install_crash_logging(logs: Path) -> Path:
    """Write uncaught exceptions and hard crashes to ``logs/crash-log.txt``."""
    global _open_crash_file
    logs = Path(logs)
    path = logs / CRASH_LOG_NAME
    try:
        logs.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > _MAX_CRASH_LOG_BYTES:
            path.replace(logs / "crash-log.1.txt")
        _open_crash_file = open(path, "a", encoding="utf-8")
        faulthandler.enable(file=_open_crash_file, all_threads=True)
    except OSError:
        pass

    def record(kind: str, exc_type, exc, tb) -> None:
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        stamp = datetime.now().isoformat(timespec="seconds")
        try:
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(f"[{stamp}] {kind} ({environment_line()})\n{redact_text(text)}\n")
        except OSError:
            pass

    previous = sys.excepthook

    def hook(exc_type, exc, tb) -> None:
        record("Uncaught exception", exc_type, exc, tb)
        previous(exc_type, exc, tb)

    def thread_hook(args) -> None:
        record(f"Uncaught exception in thread {getattr(args.thread, 'name', '?')}",
               args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = hook
    threading.excepthook = thread_hook
    return path


def create_diagnostics_bundle(paths, destination: Path | None = None) -> Path:
    """Zip logs, the startup report and tool versions for support. No cookies."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    destination = Path(destination) if destination else Path(paths.logs) / f"diagnostics-{stamp}.zip"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr(
            "about.txt",
            f"Ghostblood {APP_VERSION}\n{environment_line()}\nCreated {stamp}\n",
        )
        for name in ("message-log.txt", "message-log.1.txt", CRASH_LOG_NAME):
            source = Path(paths.logs) / name
            if source.is_file():
                text = source.read_text(encoding="utf-8", errors="replace")
                bundle.writestr(name, redact_text(text))
        for report in Path(paths.logs).glob("startup-last.json"):
            bundle.writestr(report.name, redact_text(report.read_text(encoding="utf-8", errors="replace")))
        try:
            from .runtime_tools import _probe_version, _version_argument, sandbox_which

            lines = []
            for tool in ("yt-dlp", "ffmpeg", "ffprobe", "deno", "gallery-dl"):
                found = sandbox_which(tool)
                if found:
                    version = _probe_version(Path(found), _version_argument(tool)) or "unknown version"
                else:
                    version = "not installed"
                lines.append(f"{tool}: {version}")
            bundle.writestr("tools.txt", "\n".join(lines) + "\n")
        except Exception as exc:  # the bundle must still be produced
            bundle.writestr("tools.txt", f"Tool versions unavailable: {exc}\n")
    return destination
