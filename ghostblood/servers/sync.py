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

from .base import Cancelled, RemoteError, RemoteSession, RemoteStat, join
from .publish import PublishConflict, _link_no_replace, is_leftover
from .tree import Report, Summary, upload_file

ONLY_LOCAL = "only_local"
ONLY_REMOTE = "only_remote"
LOCAL_NEWER = "local_newer"
REMOTE_NEWER = "remote_newer"
DIFFERENT = "different"  # same date, different size: cannot tell which is right
UNKNOWN = "unknown"  # a size or date needed for the comparison was not available
SAME = "same"

UPLOAD, DOWNLOAD, BOTH = "upload", "download", "both"
BY_TIME, BY_SIZE = "time", "size"
PART_SUFFIX = ".ghostblood-part"
TIME_TOLERANCE = 2.0  # FAT stores two-second times; servers round differently


class ScanIncomplete(RemoteError):
    """Part of the local folder could not be read, so no comparison is offered."""


Snapshot = tuple  # (size, mtime) exactly as recorded when comparing; None when absent


@dataclass(frozen=True)
class Difference:
    rel: str  # path below the compared folders, always with "/"
    kind: str
    local_size: int | None = 0
    remote_size: int | None = 0
    local_mtime: float | None = 0.0
    remote_mtime: float | None = 0.0
    mode: str = "time"  # how it was compared (BY_TIME or BY_SIZE), for honest wording
    local_present: bool = True
    remote_present: bool = True


@dataclass(frozen=True)
class Action:
    """One copy to make, with what both sides looked like when it was planned (GB-005)."""

    op: str  # UPLOAD or DOWNLOAD
    rel: str
    size: int
    local_state: Snapshot | None = None   # None: there was no local file
    remote_state: Snapshot | None = None  # None: there was no remote file


def scan_local(root: Path) -> dict[str, tuple[int, float]]:
    found: dict[str, tuple[int, float]] = {}
    stack = [Path(root)]
    while stack:
        folder = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError as exc:
            raise ScanIncomplete(f"Could not read {folder} ({exc}), so the folders were not compared.") from exc
        for entry in entries:
            try:
                if entry.is_symlink() or entry.name.endswith(PART_SUFFIX):
                    continue
                if entry.is_dir():
                    stack.append(Path(entry.path))
                elif entry.is_file():
                    info = entry.stat()
                    found[Path(entry.path).relative_to(root).as_posix()] = (info.st_size, info.st_mtime)
            except FileNotFoundError:
                continue  # removed while scanning: it is simply not there
            except OSError as exc:
                raise ScanIncomplete(f"Could not read {entry.path} ({exc}), so the folders were not compared.") from exc
    return found


def scan_remote(session: RemoteSession, root: str, cancel: threading.Event | None = None) -> dict[str, tuple[int, float]]:
    found: dict[str, tuple[int, float]] = {}
    stack = [(root, "")]
    while stack:
        if cancel is not None and cancel.is_set():
            raise Cancelled("Cancelled.")
        folder, prefix = stack.pop()
        for entry in session.listdir(folder):
            if is_leftover(entry.name):
                continue  # Ghostblood's own upload temp or backup, never a real file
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
            out.append(Difference(rel, ONLY_LOCAL, local_size=size, local_mtime=mtime, mode=by,
                                  remote_present=False))
        elif rel not in local:
            size, mtime = remote[rel]
            out.append(Difference(rel, ONLY_REMOTE, remote_size=size, remote_mtime=mtime, mode=by,
                                  local_present=False))
        else:
            (lsize, lmtime), (rsize, rmtime) = local[rel], remote[rel]
            kind = _classify(lsize, lmtime, rsize, rmtime, by)
            out.append(Difference(rel, kind, lsize, rsize, lmtime, rmtime, mode=by))
    return out


def _classify(lsize, lmtime, rsize, rmtime, by: str) -> str:
    if lsize is None or rsize is None or (by != BY_SIZE and (lmtime is None or rmtime is None)):
        return UNKNOWN  # a missing fact is not a zero (4.1)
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
        local_state = (diff.local_size, diff.local_mtime) if diff.local_present else None
        remote_state = (diff.remote_size, diff.remote_mtime) if diff.remote_present else None

        def make(op: str, size) -> Action:
            return Action(op, diff.rel, int(size or 0), local_state, remote_state)

        if diff.kind in (ONLY_LOCAL, LOCAL_NEWER) and direction in (UPLOAD, BOTH):
            actions.append(make(UPLOAD, diff.local_size))
        elif diff.kind in (ONLY_REMOTE, REMOTE_NEWER) and direction in (DOWNLOAD, BOTH):
            actions.append(make(DOWNLOAD, diff.remote_size))
        elif diff.kind in (DIFFERENT, UNKNOWN) and direction == UPLOAD:
            actions.append(make(UPLOAD, diff.local_size))
        elif diff.kind in (DIFFERENT, UNKNOWN) and direction == DOWNLOAD:
            actions.append(make(DOWNLOAD, diff.remote_size))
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
                _sync_upload(session, local, remote, remote_dir, action, made, summary, progress, cancel)
            else:
                _sync_download(session, local, remote, action, summary, progress, cancel)
            if on_item:
                on_item(action.rel, action.rel in summary.done)
        except Cancelled:
            raise
        except PublishConflict as exc:
            summary.conflicts.append((action.rel, str(exc)))
            if on_item:
                on_item(action.rel, False)
        except (RemoteError, OSError) as exc:
            summary.failed.append((action.rel, str(exc)))
            if on_item:
                on_item(action.rel, False)
        finished += action.size
    return summary


_CHANGED = "{name} changed since the comparison, so it was left alone. Compare again."


def _local_now(path: Path) -> Snapshot | None:
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not path.is_file():
        return ("folder", None)
    return (info.st_size, info.st_mtime)


def _remote_now(state: RemoteStat) -> Snapshot | None:
    if state.exists is None:
        raise PublishConflict("unknown")
    if not state.exists:
        return None
    if state.is_dir:
        return ("folder", None)
    return (state.size, state.modified)


def _same(now: Snapshot | None, then: Snapshot | None) -> bool:
    """Exact recorded values (no 2-second tolerance here, GB-005).

    A fact the server never gives (a LIST-only FTP server has no dates) is
    compared as "still unknown"; a fact that was known and is now missing, or
    the reverse, counts as a change.
    """
    if now is None or then is None:
        return now is None and then is None
    if now[0] is None:
        return False  # the size is always needed
    return tuple(now) == tuple(then)


def _expect_remote(session: RemoteSession, remote: str, then: Snapshot | None, name: str) -> RemoteStat:
    state = session.stat(remote)
    try:
        now = _remote_now(state)
    except PublishConflict:
        raise PublishConflict(f"Could not check {name} on the server, so it was left alone.") from None
    if not _same(now, then):
        raise PublishConflict(_CHANGED.format(name=name))
    return state


def _sync_upload(session, local: Path, remote: str, remote_dir: str, action: Action, made: set[str],
                 summary: Summary, progress, cancel) -> None:
    name = posixpath.basename(action.rel)
    # Source before the transfer, destination before publishing (GB-005).
    if not _same(_local_now(local), action.local_state):
        raise PublishConflict(_CHANGED.format(name=name))
    _make_remote_dirs(session, remote_dir, posixpath.dirname(action.rel), made)
    _expect_remote(session, remote, action.remote_state, name)
    replace = action.remote_state is not None
    expected = RemoteStat(True, False, *action.remote_state) if replace else None
    warning = upload_file(session, local, remote, replace=replace, progress=progress, cancel=cancel,
                          expected=expected)
    try:
        session.set_mtime(remote, local.stat().st_mtime)
    except OSError:
        pass
    summary.done.append(action.rel)
    if warning:
        summary.warnings.append(warning)


def _sync_download(session, local: Path, remote: str, action: Action, summary: Summary, progress, cancel) -> None:
    name = posixpath.basename(action.rel)
    if not _same(_local_now(local), action.local_state):
        raise PublishConflict(_CHANGED.format(name=name))
    source = _expect_remote(session, remote, action.remote_state, name)
    local.parent.mkdir(parents=True, exist_ok=True)
    partial = local.with_name(local.name + PART_SUFFIX)
    session.download(remote, partial, progress, cancel, resume=True)  # A1 size check inside
    when = source.modified
    if when:
        try:
            os.utime(partial, (when, when))  # before publication, so the result compares as same
        except OSError:
            pass
    # Destination right before publication.
    if not _same(_local_now(local), action.local_state):
        raise PublishConflict(_CHANGED.format(name=name))
    if action.local_state is None:
        if not _link_no_replace(partial, local):
            raise PublishConflict(_CHANGED.format(name=name))
    else:
        os.replace(partial, local)  # residual race: a change in this instant is not detected
    if source.size is None:
        summary.unverified.append(action.rel)  # saved, but no size to check it against
    else:
        summary.done.append(action.rel)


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
    """Wording that says only what was compared (RP-013): sizes and dates, never content."""
    by_size = diff.mode == BY_SIZE
    return {
        ONLY_LOCAL: "Only on this computer",
        ONLY_REMOTE: "Only on the server",
        LOCAL_NEWER: "Newer on this computer",
        REMOTE_NEWER: "Newer on the server",
        DIFFERENT: "Different size" if by_size else "Different size, same date",
        UNKNOWN: "Cannot compare (size or date unknown)",
        SAME: "Same size" if by_size else "Same size and date",
    }[diff.kind]
