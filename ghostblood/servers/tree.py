from __future__ import annotations

import posixpath
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..nearby.server import unique_path
from .base import Cancelled, RemoteEntry, RemoteError, RemoteSession, UnknownOutcome, join
from .publish import PublishConflict, operation_id, publish_replace, publish_unique, publish_upload, temp_name

OVERWRITE, SKIP, RENAME, NEWER = "overwrite", "skip", "rename", "newer"
CONFLICT_RULES = (OVERWRITE, SKIP, RENAME, NEWER)
Report = Callable[[str, int, int], None]  # current name, bytes done overall, bytes total overall


@dataclass
class Summary:
    done: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    # Item-level evidence for uploads: (local file, remote path it was written to).
    sent: list[tuple[Path, str]] = field(default_factory=list)
    # Partials that were already as big as the server file: kept, nothing transferred.
    already: list[str] = field(default_factory=list)
    # Left alone because something changed since it was planned (GB-005, GB-006).
    conflicts: list[tuple[str, str]] = field(default_factory=list)
    # Finished, but with something the person should know (a leftover backup, say).
    warnings: list[str] = field(default_factory=list)
    # Saved, but the server gave no size to check it against (sync downloads).
    unverified: list[str] = field(default_factory=list)


def _unique_remote(name: str, taken: set[str]) -> str:
    if name not in taken:
        return name
    stem, dot, ext = name.rpartition(".")
    if not dot or not stem:
        stem, ext = name, ""
    else:
        ext = "." + ext
    n = 1
    while f"{stem} ({n}){ext}" in taken:
        n += 1
    return f"{stem} ({n}){ext}"


def walk_remote(session: RemoteSession, path: str, is_dir: bool, base: Path) -> list[tuple[str, Path, int]]:
    """Every file below a remote path as (remote path, local target, size)."""
    if not is_dir:
        return [(path, base / posixpath.basename(path), session.size(path) or 0)]  # size only for progress
    out: list[tuple[str, Path, int]] = []
    root = base / posixpath.basename(path.rstrip("/"))
    stack = [(path, root)]
    while stack:
        current, target = stack.pop()
        for entry in session.listdir(current):
            if entry.is_dir:
                stack.append((join(current, entry.name), target / entry.name))
            else:
                out.append((join(current, entry.name), target / entry.name, entry.size or 0))
    return out


def download_paths(session: RemoteSession, items: list[tuple[str, bool]], dest: Path, *,
                   conflict: str = RENAME, report: Report | None = None,
                   cancel: threading.Event | None = None) -> Summary:
    cancel = cancel or threading.Event()
    summary = Summary()
    plan: list[tuple[str, Path, int]] = []
    for path, is_dir in items:
        try:
            plan.extend(walk_remote(session, path, is_dir, Path(dest)))
        except RemoteError as exc:
            summary.failed.append((path, str(exc)))
    total = sum(size for _, _, size in plan)
    finished = 0
    for remote, target, size in plan:
        if cancel.is_set():
            raise Cancelled("Cancelled.")
        name = posixpath.basename(remote)
        replace = False
        if target.exists():
            if conflict == SKIP:
                summary.skipped.append(name)
                finished += size
                continue
            if conflict == NEWER:
                remote_mtime = _remote_mtime(session, remote)
                if remote_mtime and target.stat().st_mtime >= remote_mtime:
                    summary.skipped.append(name)
                    finished += size
                    continue
                replace = True
            elif conflict == RENAME:
                target = unique_path(target)
            else:
                replace = True  # OVERWRITE: the person chose it
        base = finished

        def progress(done: int, _t: int, name=name, base=base) -> None:
            if report:
                report(name, base + done, total)

        try:
            # Downloads go to a partial file first, so a stopped transfer can
            # resume and a failed one never leaves a broken file under the real name.
            partial = target.with_name(target.name + ".ghostblood-part")
            status = session.download(remote, partial, progress, cancel, resume=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            # Rename never replaces a file that appeared meanwhile; overwrite
            # and newer replace only because the person asked for that.
            (publish_replace if replace else publish_unique)(partial, target)
            summary.done.append(name)
            if status == "already-complete":
                summary.already.append(name)
        except Cancelled:
            raise
        except RemoteError as exc:
            summary.failed.append((name, str(exc)))
        except OSError as exc:
            summary.failed.append((name, f"Could not save {name}: {exc}"))
        finished += size
    return summary


def _remote_mtime(session: RemoteSession, path: str) -> float:
    parent, name = posixpath.split(path)
    try:
        for entry in session.listdir(parent or "/"):
            if entry.name == name:
                return entry.modified
    except RemoteError:
        pass
    return 0.0


def upload_paths(session: RemoteSession, paths: list[Path], dest: str, *, conflict: str = RENAME,
                 report: Report | None = None, cancel: threading.Event | None = None) -> Summary:
    cancel = cancel or threading.Event()
    summary = Summary()
    plan: list[tuple[Path, str, str]] = []  # local, remote directory, remote name
    dirs: list[str] = []
    for root in map(Path, paths):
        if root.is_dir():
            top = join(dest, root.name)
            dirs.append(top)
            for folder, subdirs, files in _walk(root):
                remote_dir = join(top, folder.relative_to(root).as_posix()) if folder != root else top
                if folder != root:
                    dirs.append(remote_dir)
                plan.extend((folder / f, remote_dir, f) for f in files)
        elif root.is_file():
            plan.append((root, dest, root.name))
    for directory in dirs:
        try:
            session.mkdir(directory)
        except RemoteError as exc:
            summary.failed.append((directory, str(exc)))
    total = sum(p.stat().st_size for p, _, _ in plan)
    finished = 0
    listings: dict[str, dict[str, object]] = {}
    for local, remote_dir, name in plan:
        if cancel.is_set():
            raise Cancelled("Cancelled.")
        size = local.stat().st_size
        if remote_dir not in listings:
            try:
                listings[remote_dir] = {e.name: e for e in session.listdir(remote_dir)}
            except RemoteError:
                listings[remote_dir] = None  # unknown, never "nothing there" (RP-005)
        existing = listings[remote_dir]
        if existing is None:
            summary.failed.append((name, f"Could not see what is already in {remote_dir}, so {name} was not sent."))
            finished += size
            continue
        target_name = name
        replace = False
        if name in existing:
            if conflict == SKIP:
                summary.skipped.append(name)
                finished += size
                continue
            if conflict == NEWER and existing[name].modified >= local.stat().st_mtime:  # type: ignore[attr-defined]
                summary.skipped.append(name)
                finished += size
                continue
            if conflict == RENAME:
                target_name = _unique_remote(name, set(existing))
            else:
                replace = True  # OVERWRITE, or NEWER with a newer local file
        base = finished

        def progress(done: int, _t: int, name=name, base=base) -> None:
            if report:
                report(name, base + done, total)

        try:
            target = join(remote_dir, target_name)
            warning = upload_file(session, local, target, replace=replace, progress=progress, cancel=cancel)
            existing[target_name] = RemoteEntry(target_name, False)
            summary.done.append(name)
            summary.sent.append((local, target))
            if warning:
                summary.warnings.append(warning)
        except Cancelled:
            raise
        except PublishConflict as exc:
            summary.conflicts.append((name, str(exc)))
        except RemoteError as exc:
            summary.failed.append((name, str(exc)))
        except OSError as exc:
            summary.failed.append((name, f"Could not read {name}: {exc}"))
        finished += size
    return summary


def _local_state(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_size, info.st_mtime_ns


def upload_file(session: RemoteSession, local: Path, target: str, *, replace: bool,
                progress=None, cancel: threading.Event | None = None, expected=None) -> str:
    """GB-006: upload to an owned temp next to the target, then publish per 4.6.

    The target is never written in place, so a failed or cancelled upload leaves
    the existing file untouched. Returns a warning ("" when none).
    """
    folder, name = posixpath.split(target)
    op = operation_id()
    temp = join(folder, temp_name(name, op))
    before = _local_state(Path(local))
    try:
        session.upload(Path(local), temp, progress, cancel)  # removes its temp on cancel
    except Cancelled:
        raise
    except RemoteError:
        try:
            session.remove(temp)  # ours, and the real target was never touched
        except RemoteError:
            pass
        raise
    try:
        changed = _local_state(Path(local)) != before
    except OSError:
        changed = True
    if changed:
        try:
            session.remove(temp)
        except RemoteError:
            pass
        raise PublishConflict(f"{name} changed on this computer during the upload, so it was not put in place.")
    return publish_upload(session, temp, target, replace=replace, op=op, expected=expected)


def _walk(root: Path):
    for folder in sorted([root, *[p for p in root.rglob("*") if p.is_dir()]]):
        files = sorted(p.name for p in folder.iterdir() if p.is_file())
        yield folder, [], files
