from __future__ import annotations

import posixpath
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..nearby.server import unique_path
from .base import Cancelled, RemoteError, RemoteSession, join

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
        return [(path, base / posixpath.basename(path), session.size(path) or 0)]
    out: list[tuple[str, Path, int]] = []
    root = base / posixpath.basename(path.rstrip("/"))
    stack = [(path, root)]
    while stack:
        current, target = stack.pop()
        for entry in session.listdir(current):
            if entry.is_dir:
                stack.append((join(current, entry.name), target / entry.name))
            else:
                out.append((join(current, entry.name), target / entry.name, entry.size))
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
            elif conflict == RENAME:
                target = unique_path(target)
        base = finished

        def progress(done: int, _t: int, name=name, base=base) -> None:
            if report:
                report(name, base + done, total)

        try:
            # Downloads go to a partial file first, so a stopped transfer can
            # resume and a failed one never leaves a broken file under the real name.
            partial = target.with_name(target.name + ".ghostblood-part")
            session.download(remote, partial, progress, cancel, resume=True)
            partial.replace(target)
            summary.done.append(name)
        except Cancelled:
            raise
        except RemoteError as exc:
            summary.failed.append((name, str(exc)))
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
                listings[remote_dir] = {}
        existing = listings[remote_dir]
        target_name = name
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
        base = finished

        def progress(done: int, _t: int, name=name, base=base) -> None:
            if report:
                report(name, base + done, total)

        try:
            session.upload(local, join(remote_dir, target_name), progress, cancel)
            summary.done.append(name)
            summary.sent.append((local, join(remote_dir, target_name)))
        except Cancelled:
            raise
        except RemoteError as exc:
            summary.failed.append((name, str(exc)))
        finished += size
    return summary


def _walk(root: Path):
    for folder in sorted([root, *[p for p in root.rglob("*") if p.is_dir()]]):
        files = sorted(p.name for p in folder.iterdir() if p.is_file())
        yield folder, [], files
