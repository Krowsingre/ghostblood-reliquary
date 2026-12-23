from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .dependency_contract import assess_dependency_version
from .update_transaction import (
    active_update_root,
    last_known_good_copy,
    RecoveryOutcome,
    recover_interrupted_update,
)


_RUNTIME_ENV = "GHOSTBLOOD_RUNTIME_ROOT"
_PROFILE_NAMES = ("yt-dlp", "gallery-dl")
_TOOL_NAMES = ("deno", "ffmpeg", "ffprobe")


def sandbox_root(app_data: Path | str) -> Path:
    """Return Ghostblood's single private media-runtime root."""
    return Path(app_data) / "runtime"


def sandbox_profiles_root(app_data: Path | str) -> Path:
    return sandbox_root(app_data) / "profiles"


def sandbox_tools_root(app_data: Path | str) -> Path:
    return sandbox_root(app_data) / "tools"


def sandbox_profile_dir(app_data: Path | str, handler: str) -> Path:
    return sandbox_profiles_root(app_data) / str(handler).strip().lower()


def sandbox_profile_executable(app_data: Path | str, handler: str) -> Path:
    normalized = str(handler).strip().lower()
    suffix = ".exe" if os.name == "nt" else ""
    return sandbox_profile_dir(app_data, normalized) / f"{normalized}{suffix}"


def sandbox_tool_executable(app_data: Path | str, name: str) -> Path:
    normalized = str(name).strip().lower()
    suffix = ".exe" if os.name == "nt" else ""
    return sandbox_tools_root(app_data) / f"{normalized}{suffix}"


def _configured_root() -> Path | None:
    raw = os.environ.get(_RUNTIME_ENV, "").strip()
    return Path(raw) if raw else None


def _candidate_from_root(root: Path, name: str) -> Path | None:
    normalized = str(name or "").strip().lower()
    if normalized.endswith(".exe"):
        normalized = normalized[:-4]
    if normalized in _PROFILE_NAMES:
        candidate = root / "profiles" / normalized / (
            f"{normalized}.exe" if os.name == "nt" else normalized
        )
    elif normalized in _TOOL_NAMES:
        candidate = root / "tools" / (
            f"{normalized}.exe" if os.name == "nt" else normalized
        )
    else:
        return None
    return candidate if candidate.is_file() else None


def sandbox_which(name: str, *, app_data: Path | str | None = None) -> str | None:
    """Resolve a Ghostblood media executable only from the private sandbox.

    There is deliberately no system-PATH fallback. Source launches and packaged
    launches use exactly the same runtime directory and lookup rules.
    """
    root = sandbox_root(app_data) if app_data is not None else _configured_root()
    if root is None:
        return None
    candidate = _candidate_from_root(root, name)
    return str(candidate) if candidate is not None else None




def sandbox_ready_which(
    name: str,
    *,
    app_data: Path | str | None = None,
    timeout: float = 8.0,
) -> str | None:
    """Resolve an executable only when it satisfies this build's contract.

    Management code uses ``sandbox_which`` to inspect or replace even an old
    private executable. Media execution uses this function so a below-minimum
    binary can never be selected merely because its file still exists.
    """
    resolved = sandbox_which(name, app_data=app_data)
    if not resolved:
        return None
    return (
        resolved
        if _program_compatible(Path(resolved), name, timeout=timeout)
        else None
    )


def private_deno_path(app_data: Path | str | None = None) -> Path | None:
    resolved = sandbox_ready_which("deno", app_data=app_data)
    return Path(resolved) if resolved else None


def private_ffmpeg_dir(app_data: Path | str | None = None) -> Path | None:
    ffmpeg = sandbox_ready_which("ffmpeg", app_data=app_data)
    ffprobe = sandbox_ready_which("ffprobe", app_data=app_data)
    if not ffmpeg or not ffprobe:
        return None
    return Path(ffmpeg).parent


def ytdlp_js_runtime_args() -> list[str]:
    """Build explicit yt-dlp arguments for Ghostblood's private Deno runtime."""
    deno = private_deno_path()
    if deno is None:
        return []
    return ["--js-runtimes", f"deno:{deno}"]


def ytdlp_runtime_args() -> list[str]:
    """Return all private runtime arguments required by Ghostblood's yt-dlp."""
    # Ignore any yt-dlp.conf on the machine (it can silently change output or
    # add flags), and retry flaky networks instead of failing on the first blip.
    args = [
        "--ignore-config",
        "--retries", "10",
        "--fragment-retries", "10",
        "--socket-timeout", "30",
    ]
    args.extend(ytdlp_js_runtime_args())
    ffmpeg_dir = private_ffmpeg_dir()
    if ffmpeg_dir is not None:
        args.extend(["--ffmpeg-location", str(ffmpeg_dir)])
    return args


def _version_argument(name: str) -> str:
    return "-version" if str(name).strip().lower() in {"ffmpeg", "ffprobe"} else "--version"


# A tool's reported version only changes when its file changes, so a successful
# probe is remembered while the file's identity (path, size, timestamps, inode)
# is unchanged. Starting yt-dlp, FFmpeg and the others just to read a version is
# slow, and it used to happen dozens of times per launch.
_VERSION_CACHE: dict[tuple[str, int, int, int, int, str], str] = {}
_VERSION_CACHE_LOCK = threading.Lock()


def _version_cache_key(
    executable: Path, argument: str
) -> tuple[str, int, int, int, int, str] | None:
    try:
        info = Path(executable).stat()
    except OSError:
        return None
    return (
        str(executable),
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
        info.st_ino,
        argument,
    )


# GB-023: a probe that failed is not repeated for a short while. The key holds
# the file's size, mtime and inode, so installing or replacing the tool makes a
# new key and is probed at once. Simultaneous probes of one key run once.
_NEGATIVE_TTL_SECONDS = 30.0
_FAILED_PROBES: dict[tuple, float] = {}
_PROBES_IN_FLIGHT: dict[tuple, threading.Event] = {}


def _probe_version(
    executable: Path,
    argument: str = "--version",
    timeout: float = 8.0,
    *,
    fresh: bool = False,
) -> str:
    """``fresh`` (an explicit retry by the person) skips the failure cache."""
    key = _version_cache_key(executable, argument)
    if key is None:
        return _probe_version_uncached(executable, argument, timeout)
    while True:
        with _VERSION_CACHE_LOCK:
            cached = _VERSION_CACHE.get(key)
            if cached:
                return cached
            failed_at = _FAILED_PROBES.get(key)
            if failed_at is not None and not fresh and time.monotonic() - failed_at < _NEGATIVE_TTL_SECONDS:
                return ""
            waiting = _PROBES_IN_FLIGHT.get(key)
            if waiting is None:
                mine = _PROBES_IN_FLIGHT[key] = threading.Event()
                break
        waiting.wait(timeout + 1.0)
        fresh = False  # the other probe's answer counts
        with _VERSION_CACHE_LOCK:
            if key in _VERSION_CACHE or key in _FAILED_PROBES:
                continue
        return _probe_version_uncached(executable, argument, timeout)
    try:
        version = _probe_version_uncached(executable, argument, timeout)
        with _VERSION_CACHE_LOCK:
            if version:
                _VERSION_CACHE[key] = version
                _FAILED_PROBES.pop(key, None)
            else:
                _FAILED_PROBES[key] = time.monotonic()
        return version
    finally:
        with _VERSION_CACHE_LOCK:
            _PROBES_IN_FLIGHT.pop(key, None)
        mine.set()


def _probe_version_uncached(
    executable: Path,
    argument: str = "--version",
    timeout: float = 8.0,
) -> str:
    try:
        completed = subprocess.run(
            [str(executable), argument],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0),
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if completed.returncode != 0:
        return ""
    return next((line.strip() for line in completed.stdout.splitlines() if line.strip()), "")


def _run_version(
    executable: Path,
    argument: str = "--version",
    timeout: float = 8.0,
) -> bool:
    return bool(_probe_version(executable, argument, timeout=timeout))


def _program_compatible(executable: Path, name: str, *, timeout: float = 8.0) -> bool:
    raw_version = _probe_version(executable, _version_argument(name), timeout=timeout)
    if not raw_version:
        return False
    try:
        return assess_dependency_version(name, raw_version).compatible
    except ValueError:
        return True


def sandbox_program_ready(
    name: str,
    *,
    app_data: Path | str | None = None,
    timeout: float = 8.0,
) -> bool:
    """Return True only when a private sandbox program satisfies this build's contract."""
    return sandbox_ready_which(name, app_data=app_data, timeout=timeout) is not None


def sandbox_storage_error(app_data: Path | str) -> str:
    """Return a readable error when the sandbox cannot be safely written.

    The probe is intentionally contained inside Ghostblood's own runtime folder
    and is removed before returning. It catches permissions, read-only storage,
    and path creation failures before a network install begins.
    """
    root = sandbox_root(app_data)
    try:
        root.mkdir(parents=True, exist_ok=True)
        fd, raw_path = tempfile.mkstemp(prefix=".write-probe-", dir=str(root))
        os.close(fd)
        probe = Path(raw_path)
        replacement = probe.with_suffix(".ok")
        probe.write_bytes(b"ghostblood-runtime-write-probe")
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
        return f"Ghostblood cannot write to its private runtime folder: {exc}"
    return ""


def _previous_path(final: Path) -> Path:
    return final.with_name(f"{final.stem}.previous{final.suffix}")


def _recover_executable(final: Path, name: str, app_data: Path | str) -> bool:
    """Recover a verified executable from the nearest known-good state."""
    previous = _previous_path(final)
    final_ok = final.is_file() and _program_compatible(final, name)
    previous_ok = previous.is_file() and _program_compatible(previous, name)
    if final_ok:
        return False

    recovery_source: Path | None = previous if previous_ok else None
    if recovery_source is None:
        candidate = last_known_good_copy(app_data, final)
        if candidate is not None and _program_compatible(candidate, name):
            recovery_source = candidate
    if recovery_source is None:
        return False

    try:
        final.unlink(missing_ok=True)
        if recovery_source == previous:
            os.replace(previous, final)
        else:
            shutil.copy2(recovery_source, final)
        return True
    except OSError:
        return False


def _warm_version_cache(app_data: Path | str) -> None:
    """Probe every installed tool at once so later lookups are instant.

    Each probe starts a separate program, so running them side by side costs
    about as long as the slowest one instead of the sum of all five.
    """
    installed = [
        (sandbox_profile_executable(app_data, handler), handler)
        for handler in _PROFILE_NAMES
    ] + [(sandbox_tool_executable(app_data, tool), tool) for tool in _TOOL_NAMES]
    installed = [(path, name) for path, name in installed if path.is_file()]
    if len(installed) < 2:
        return
    with ThreadPoolExecutor(max_workers=len(installed)) as pool:
        list(pool.map(lambda item: _program_compatible(item[0], item[1]), installed))


def recover_interrupted_runtime(app_data: Path | str) -> tuple[Path, ...]:
    """Repair safe remnants from interrupted sandbox updates.

    This runs before every active lookup is published. It restores a verified
    `.previous` executable when the active copy is missing or invalid and removes
    only well-known staging/temp artifacts that can never be active media tools.
    """
    root = sandbox_root(app_data)
    profiles_root = sandbox_profiles_root(app_data)
    tools_root = sandbox_tools_root(app_data)
    recovered: list[Path] = []
    root.mkdir(parents=True, exist_ok=True)
    profiles_root.mkdir(parents=True, exist_ok=True)
    tools_root.mkdir(parents=True, exist_ok=True)

    _warm_version_cache(app_data)

    for handler in _PROFILE_NAMES:
        final = sandbox_profile_executable(app_data, handler)
        if _recover_executable(final, handler, app_data):
            recovered.append(final)
        directory = final.parent
        if directory.is_dir():
            for candidate in directory.iterdir():
                name = candidate.name
                if candidate.is_file() and (
                    name.startswith(f".{handler}-")
                    or name == "metadata.tmp"
                ):
                    try:
                        candidate.unlink()
                    except OSError:
                        pass

    for tool in _TOOL_NAMES:
        final = sandbox_tool_executable(app_data, tool)
        if _recover_executable(final, tool, app_data):
            recovered.append(final)

    for candidate in root.iterdir():
        if candidate.is_dir() and candidate.name.startswith(".runtime-setup-"):
            shutil.rmtree(candidate, ignore_errors=True)

    metadata_tmp = tools_root / "metadata.tmp"
    try:
        metadata_tmp.unlink(missing_ok=True)
    except OSError:
        pass
    return tuple(recovered)


_LAST_RECOVERY: RecoveryOutcome = RecoveryOutcome.NO_RECOVERY_REQUIRED


def last_recovery_outcome() -> RecoveryOutcome:
    """What the last runtime configuration found (RP-009)."""
    return _LAST_RECOVERY


def runtime_mutation_blocked(app_data: Path | str | None = None) -> bool:
    """True while an interrupted update still needs recovery or cleanup."""
    if not _LAST_RECOVERY.allows_mutation:
        return True
    return app_data is not None and active_update_root(app_data).exists()


def configure_sandbox_runtime(app_data: Path | str) -> Path:
    """Initialize and publish Ghostblood's only media-runtime root.

    Startup touches only the current application-data sandbox. It never scans,
    imports, or executes older handler-update folders, previous application
    installations, packaged media-runtime directories, or the operating-system
    PATH. Safe interrupted-activation recovery is retained because it belongs to
    the current transactional runtime rather than migration compatibility.
    """
    # Never publish a runtime whose state recovery could not establish. A
    # committed update whose journal cleanup is still pending is a known good
    # state: it is published, but new runtime updates stay blocked (RP-009).
    global _LAST_RECOVERY
    outcome = recover_interrupted_update(app_data)
    _LAST_RECOVERY = outcome
    if not outcome.runtime_usable:
        raise RuntimeError(
            "Ghostblood could not safely recover an interrupted update transaction "
            f"({outcome.value}); the recovery files were kept."
        )
    root = sandbox_root(app_data)
    (root / "profiles").mkdir(parents=True, exist_ok=True)
    (root / "tools").mkdir(parents=True, exist_ok=True)
    recover_interrupted_runtime(app_data)
    os.environ[_RUNTIME_ENV] = str(root.resolve())
    return root


def sandbox_runtime_health(app_data: Path | str) -> dict[str, bool]:
    """Return the executable presence/health contract for the private sandbox."""
    app_data = Path(app_data)
    checks: dict[str, bool] = {}
    for name in (*_PROFILE_NAMES, *_TOOL_NAMES):
        checks[name] = sandbox_program_ready(name, app_data=app_data)
    return checks
