"""Putting a finished transfer in place without losing anyone's file.

Local side (4.4): a download lands in a partial file and is then published.
``UniqueName`` never replaces an existing file; ``Replace`` is only used when
the person chose to overwrite.

Remote side (4.6, the owner's middle-ground decision): an upload goes to a
temporary name next to the target and is then renamed into place. Where the
server can replace in one step (SFTP posix-rename) that is used; otherwise the
old file is renamed to a backup, the new one renamed in, and the backup
deleted. There is no journal: if something is interrupted, the leftover files
are listed the next time that folder is opened and are never deleted
automatically.
"""
from __future__ import annotations

import errno
import os
import posixpath
import uuid
from pathlib import Path

from .base import RemoteError, RemoteSession, UnknownOutcome, join

UPLOAD_TEMP = ".ghostblood-up"
UPLOAD_BACKUP = ".ghostblood-old"
LEFTOVER_MARKERS = (UPLOAD_TEMP, UPLOAD_BACKUP)


class PublishConflict(RemoteError):
    """The destination changed, so nothing was replaced."""


def operation_id() -> str:
    return uuid.uuid4().hex[:12]


# -- local ------------------------------------------------------------------
def _numbered(path: Path, n: int) -> Path:
    stem, suffix = path.stem or path.name, path.suffix if path.stem else ""
    return path.with_name(f"{stem} ({n}){suffix}")


def _link_no_replace(source: Path, target: Path) -> bool:
    """Atomically create ``target`` from ``source`` unless it exists. False if it does."""
    if os.name == "nt":
        try:
            os.rename(source, target)  # MoveFileEx without REPLACE_EXISTING: refuses an existing file
            return True
        except FileExistsError:
            return False
    try:
        os.link(source, target)
    except FileExistsError:
        return False
    except OSError as exc:
        if exc.errno not in {errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EXDEV, errno.EMLINK}:
            raise
        # No hard links here (e.g. FAT, some network shares): best effort only.
        if target.exists() or target.is_symlink():
            return False
        os.rename(source, target)
        return True
    source.unlink()
    return True


def publish_unique(partial: Path, target: Path) -> Path:
    """Move a finished partial to ``target`` or the first free "name (n)". Never replaces."""
    candidate, n = Path(target), 0
    while True:
        if _link_no_replace(Path(partial), candidate):
            return candidate
        n += 1
        candidate = _numbered(Path(target), n)


def publish_replace(partial: Path, target: Path) -> Path:
    """The person chose to overwrite: one atomic replace."""
    os.replace(partial, target)
    return Path(target)


# -- remote -----------------------------------------------------------------
def temp_name(name: str, op: str) -> str:
    return f".{name}.{op}{UPLOAD_TEMP}"


def backup_name(name: str, op: str) -> str:
    return f".{name}.{op}{UPLOAD_BACKUP}"


def is_leftover(name: str) -> bool:
    return name.startswith(".") and name.endswith(LEFTOVER_MARKERS)


def publish_upload(session: RemoteSession, temp: str, target: str, *, replace: bool, op: str,
                   expected=None) -> str:
    """Rename an uploaded temp file into place. Returns a warning ("" when none).

    ``replace`` False: the target must still be absent (checked right before the
    rename; SFTP's rename also refuses an existing target, FTP cannot, which is
    the documented race). ``replace`` True: one-step replace when offered,
    otherwise backup, rename in, delete backup.
    Raises PublishConflict when the destination is not as expected, RemoteError
    when a step clearly failed (the old file is then still in place), and
    UnknownOutcome when the server's answer was lost (nothing more is touched).
    """
    folder, name = posixpath.split(target)
    if not replace:
        state = session.stat(target)
        if state.exists is None:
            _drop_temp(session, temp)
            raise PublishConflict(f"Could not check whether {name} already exists, so it was not uploaded.")
        if state.exists:
            _drop_temp(session, temp)
            raise PublishConflict(f"{name} appeared on the server during the upload; it was left alone.")
        try:
            session.rename(temp, target)
        except UnknownOutcome:
            raise
        except RemoteError:
            if session.stat(target).exists:
                _drop_temp(session, temp)
                raise PublishConflict(f"{name} appeared on the server during the upload; it was left alone.")
            _drop_temp(session, temp)
            raise
        return ""

    state = session.stat(target)
    if state.exists is None:
        _drop_temp(session, temp)
        raise PublishConflict(f"Could not check {name} on the server, so it was not replaced.")
    if expected is not None and (
        not state.exists or state.size is None
        or (state.size, state.modified) != (expected.size, expected.modified)
    ):
        _drop_temp(session, temp)
        raise PublishConflict(f"{name} changed on the server since the comparison, so it was left alone.")
    if state.exists is False:
        return publish_upload(session, temp, target, replace=False, op=op)
    if session.atomic_replace(temp, target):
        return ""
    backup = join(folder, backup_name(name, op))
    try:
        session.rename(target, backup)
    except UnknownOutcome:
        raise
    except RemoteError as exc:
        _drop_temp(session, temp)
        raise RemoteError(f"Could not replace {name}: {exc}") from exc
    try:
        session.rename(temp, target)
    except UnknownOutcome as exc:
        raise UnknownOutcome(
            f"The server did not confirm putting the new {name} in place. Nothing more was changed; "
            f"the old file is kept as {posixpath.basename(backup)}."
        ) from exc
    except RemoteError as exc:
        # Clearly refused: put the old file back, but only onto a free name.
        restored = False
        try:
            if session.stat(target).exists is False:
                session.rename(backup, target)
                restored = True
        except RemoteError:  # includes UnknownOutcome: then touch nothing more
            pass
        if restored:
            _drop_temp(session, temp)
            raise RemoteError(f"Could not replace {name}: {exc}. The old file was kept.") from exc
        raise RemoteError(
            f"Could not replace {name}: {exc}. The old file is kept as {posixpath.basename(backup)} "
            f"and the new one as {posixpath.basename(temp)}."
        ) from exc
    try:
        session.remove(backup)
    except RemoteError:
        return f"{name} was replaced, but the old copy {posixpath.basename(backup)} could not be deleted."
    return ""


def _drop_temp(session: RemoteSession, temp: str) -> None:
    try:
        session.remove(temp)
    except RemoteError:
        pass
