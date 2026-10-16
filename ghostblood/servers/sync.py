"""Compare a local folder with a server folder, and bring them together.

Nothing here ever deletes a file on either side. Syncing only copies what is
missing or older, so a mistake can cost time but not data.
"""

from __future__ import annotations

import os
import posixpath
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .base import Cancelled, RemoteError, RemoteSession, join
from .tree import Report, Summary

ONLY_LOCAL = "only_local"
ONLY_REMOTE = "only_remote"
LOCAL_NEWER = "local_newer"
REMOTE_NEWER = "remote_newer"
DIFFERENT = "different"  # same date, different size: cannot tell which is right
SAME = "same"

UPLOAD, DOWNLOAD, BOTH = "upload", "download", "both"
BY_TIME, BY_SIZE = "time", "size"
PART_SUFFIX = ".ghostblood-part"
TIME_TOLERANCE = 2.0  # FAT stores two-second times; servers round differently


@dataclass(frozen=True)
class Difference:
    rel: str  # path below the compared folders, always with "/"
    kind: str
    local_size: int = 0
    remote_size: int = 0
    local_mtime: float = 0.0
    remote_mtime: float = 0.0


@dataclass(frozen=True)
class Action:
    op: str  # UPLOAD or DOWNLOAD
    rel: str
    size: int


def scan_local(root: Path) -> dict[str, tuple[int, float]]:
    found: dict[str, tuple[int, float]] = {}
    stack = [Path(root)]
    while stack:
        folder = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink() or entry.name.endswith(PART_SUFFIX):
                    continue
                if entry.is_dir():
                    stack.append(Path(entry.path))
                elif entry.is_file():
                    info = entry.stat()
                    found[Path(entry.path).relative_to(root).as_posix()] = (info.st_size, info.st_mtime)
            except OSError:
                continue
    return found


def scan_remote(session: RemoteSession, root: str, cancel: threading.Event | None = None) -> dict[str, tuple[int, float]]:
    found: dict[str, tuple[int, float]] = {}
    stack = [(root, "")]
    while stack:
        if cancel is not None and cancel.is_set():
            raise Cancelled("Cancelled.")
        folder, prefix = stack.pop()
        for entry in session.listdir(folder):
            rel = f"{prefix}{entry.name}"
            if entry.is_dir:
                stack.append((join(folder, entry.name), rel + "/"))
            else:
                found[rel] = (entry.size, entry.modified)
    return found


def compare_maps(local: dict[str, tuple[int, float]], remote: dict[str, tuple[int, float]],
                 by: str = BY_TIME) -> list[Difference]:
    out: list[Difference] = []
    for rel in sorted(set(local) | set(remote), key=str.casefold):
        if rel not in remote:
            size, mtime = local[rel]
            out.append(Difference(rel, ONLY_LOCAL, local_size=size, local_mtime=mtime))
        elif rel not in local:
            size, mtime = remote[rel]
            out.append(Difference(rel, ONLY_REMOTE, remote_size=size, remote_mtime=mtime))
        else:
            (lsize, lmtime), (rsize, rmtime) = local[rel], remote[rel]
            kind = _classify(lsize, lmtime, rsize, rmtime, by)
            out.append(Difference(rel, kind, lsize, rsize, lmtime, rmtime))
    return out


def _classify(lsize: int, lmtime: float, rsize: int, rmtime: float, by: str) -> str:
    if by == BY_SIZE:
        return SAME if lsize == rsize else DIFFERENT
    gap = lmtime - rmtime
    if abs(gap) <= TIME_TOLERANCE:
        return SAME if lsize == rsize else DIFFERENT
    return LOCAL_NEWER if gap > 0 else REMOTE_NEWER


def compare(session: RemoteSession, local_dir: Path, remote_dir: str, by: str = BY_TIME,
            cancel: threading.Event | None = None) -> list[Difference]:
    return compare_maps(scan_local(Path(local_dir)), scan_remote(session, remote_dir, cancel), by)


def plan_sync(differences: list[Difference], direction: str) -> list[Action]:
    """What to copy. Files that cannot be judged (different, same date) are left for the user."""
    actions: list[Action] = []
    for diff in differences:
        if diff.kind in (ONLY_LOCAL, LOCAL_NEWER) and direction in (UPLOAD, BOTH):
            actions.append(Action(UPLOAD, diff.rel, diff.local_size))
        elif diff.kind in (ONLY_REMOTE, REMOTE_NEWER) and direction in (DOWNLOAD, BOTH):
            actions.append(Action(DOWNLOAD, diff.rel, diff.remote_size))
        elif diff.kind == DIFFERENT and direction == UPLOAD:
            actions.append(Action(UPLOAD, diff.rel, diff.local_size))
        elif diff.kind == DIFFERENT and direction == DOWNLOAD:
            actions.append(Action(DOWNLOAD, diff.rel, diff.remote_size))
    return actions


def _make_remote_dirs(session: RemoteSession, root: str, rel_dir: str, made: set[str]) -> None:
    current = root
    for part in [p for p in rel_dir.split("/") if p]:
        current = join(current, part)
        if current in made:
            continue
        session.mkdir(current)
        made.add(current)


def run_sync(session: RemoteSession, local_dir: Path, remote_dir: str, actions: list[Action], *,
             report: Report | None = None, cancel: threading.Event | None = None,
             on_item: Callable[[str, bool], None] | None = None) -> Summary:
    cancel = cancel or threading.Event()
    summary = Summary()
    total = sum(a.size for a in actions)
    finished = 0
    made: set[str] = set()
    for action in actions:
        if cancel.is_set():
            raise Cancelled("Cancelled.")
        name = posixpath.basename(action.rel)
        local = Path(local_dir).joinpath(*action.rel.split("/"))
        remote = join(remote_dir, action.rel)
        base = finished

        def progress(done: int, _t: int, name=name, base=base) -> None:
            if report:
                report(name, base + done, total)

        try:
            if action.op == UPLOAD:
                _make_remote_dirs(session, remote_dir, posixpath.dirname(action.rel), made)
                session.upload(local, remote, progress, cancel)
                try:
                    session.set_mtime(remote, local.stat().st_mtime)
                except OSError:
                    pass
            else:
                local.parent.mkdir(parents=True, exist_ok=True)
                partial = local.with_name(local.name + PART_SUFFIX)
                session.download(remote, partial, progress, cancel, resume=True)
                partial.replace(local)
                when = _remote_time(session, remote)
                if when:
                    os.utime(local, (when, when))
            summary.done.append(action.rel)
            if on_item:
                on_item(action.rel, True)
        except Cancelled:
            raise
        except (RemoteError, OSError) as exc:
            summary.failed.append((action.rel, str(exc)))
            if on_item:
                on_item(action.rel, False)
        finished += action.size
    return summary


def _remote_time(session: RemoteSession, path: str) -> float:
    parent, name = posixpath.split(path)
    try:
        for entry in session.listdir(parent or "/"):
            if entry.name == name:
                return entry.modified
    except RemoteError:
        pass
    return 0.0


def describe(diff: Difference) -> str:
    return {
        ONLY_LOCAL: "Only on this computer",
        ONLY_REMOTE: "Only on the server",
        LOCAL_NEWER: "Newer on this computer",
        REMOTE_NEWER: "Newer on the server",
        DIFFERENT: "Different size, same date",
        SAME: "Same",
    }[diff.kind]
