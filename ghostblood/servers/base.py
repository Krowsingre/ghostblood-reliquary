from __future__ import annotations

import posixpath
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

Progress = Callable[[int, int], None]  # bytes done, bytes total (0 when unknown)


class RemoteError(RuntimeError):
    """Something went wrong talking to a server. The message is safe to show."""


class Cancelled(RemoteError):
    pass


class AuthFailed(RemoteError):
    pass


class UnknownIdentity(RemoteError):
    """The server's key or certificate has not been trusted yet."""

    def __init__(self, host: str, port: int, kind: str, fingerprint: str) -> None:
        super().__init__(f"{host} has not been seen before. Its {kind} fingerprint is {fingerprint}.")
        self.host, self.port, self.kind, self.fingerprint = host, port, kind, fingerprint


class ChangedIdentity(RemoteError):
    """The server presents a different key than the one trusted before."""

    def __init__(self, host: str, port: int, kind: str, fingerprint: str) -> None:
        super().__init__(
            f"The {kind} of {host} has changed since you last connected. "
            "This can mean someone is intercepting the connection, so Ghostblood stopped."
        )
        self.host, self.port, self.kind, self.fingerprint = host, port, kind, fingerprint


class SizeMismatch(RemoteError):
    """A finished download does not have the size the server reported (A1)."""


class UnknownOutcome(RemoteError):
    """A changing request (rename, delete) was sent but its result is unknown."""


@dataclass(frozen=True)
class RemoteEntry:
    """A listed file or folder. ``size``/``modified`` are None when the server did not say."""

    name: str
    is_dir: bool
    size: int | None = None
    modified: float | None = None


@dataclass(frozen=True)
class RemoteStat:
    """What is at a remote path (4.1). ``exists`` is None when it could not be found out."""

    exists: bool | None
    is_dir: bool = False
    size: int | None = None
    modified: float | None = None

    @property
    def confirmed_absent(self) -> bool:
        return self.exists is False


UNKNOWN_STAT = RemoteStat(None)
ABSENT = RemoteStat(False)


class RemoteSession:
    """One logged-in connection. Methods block, so call them off the GUI thread."""

    protocol = ""
    host = ""

    def home(self) -> str:
        return "/"

    def listdir(self, path: str) -> list[RemoteEntry]:
        raise NotImplementedError

    def size(self, path: str) -> int | None:
        raise NotImplementedError

    def download(self, remote: str, local: Path, progress: Progress | None = None,
                 cancel: threading.Event | None = None, resume: bool = True) -> None:
        raise NotImplementedError

    def upload(self, local: Path, remote: str, progress: Progress | None = None,
               cancel: threading.Event | None = None) -> None:
        raise NotImplementedError

    def mkdir(self, path: str) -> None:
        raise NotImplementedError

    def set_mtime(self, path: str, when: float) -> bool:
        """Best effort: give a remote file the modified time of its local original."""
        return False

    def stat(self, path: str) -> RemoteStat:
        """Look the path up in its parent's listing. A failed listing is unknown, not absent."""
        parent, name = posixpath.split(path.rstrip("/"))
        try:
            entries = self.listdir(parent or "/")
        except RemoteError:
            return UNKNOWN_STAT
        for entry in entries:
            if entry.name == name:
                return RemoteStat(True, entry.is_dir, entry.size, entry.modified)
        return ABSENT

    def rename(self, source: str, target: str) -> None:
        """Rename; must not replace an existing target where the protocol allows refusing."""
        raise NotImplementedError

    def remove(self, path: str) -> None:
        raise NotImplementedError

    def atomic_replace(self, source: str, target: str) -> bool:
        """Replace target with source in one step. False when the server cannot."""
        return False

    def exists(self, path: str) -> bool:
        parent, name = posixpath.split(path.rstrip("/"))
        try:
            return any(e.name == name for e in self.listdir(parent or "/"))
        except RemoteError:
            return False

    def close(self) -> None:
        pass


def join(base: str, name: str) -> str:
    return posixpath.join(base or "/", name)
