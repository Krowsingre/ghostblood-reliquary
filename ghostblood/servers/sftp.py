from __future__ import annotations

import base64
import errno
import hashlib
import stat
import threading
from pathlib import Path

import paramiko

from .base import (
    ABSENT, UNKNOWN_STAT, AuthFailed, Cancelled, Progress, RemoteEntry, RemoteError, RemoteSession,
    RemoteStat, UnknownOutcome,
)
from .ftp import _check_size
from .trust import TrustStore

BLOCK = 32 * 1024


def key_fingerprint(key: paramiko.PKey) -> str:
    return "SHA256:" + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip("=")


def _load_key(path: str, passphrase: str | None) -> paramiko.PKey:
    """Read a private key file of any common type (works across paramiko versions)."""
    last: Exception | None = None
    for kind in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
        try:
            return kind.from_private_key_file(path, password=passphrase)
        except paramiko.PasswordRequiredException:
            raise
        except (paramiko.SSHException, ValueError) as exc:
            last = exc
    raise paramiko.SSHException(str(last) if last else "Unsupported key file")


class SftpSession(RemoteSession):
    protocol = "sftp"

    def __init__(self, host: str, port: int, user: str, password: str, *, key_file: str = "",
                 trust: TrustStore | None = None, timeout: float = 20.0) -> None:
        self.host, self.port, self.user = host, port or 22, user
        self._transport: paramiko.Transport | None = None
        self._sftp: paramiko.SFTPClient | None = None
        try:
            transport = paramiko.Transport((host, self.port))
            transport.banner_timeout = timeout
            transport.start_client(timeout=timeout)
            self._transport = transport
            key = transport.get_remote_server_key()
            if trust is not None:
                trust.check(host, self.port, key.get_name(), key_fingerprint(key))
            if key_file:
                try:
                    pkey = _load_key(key_file, password or None)
                except FileNotFoundError as exc:
                    raise RemoteError(f"The key file {key_file} was not found.") from exc
                except paramiko.PasswordRequiredException as exc:
                    raise AuthFailed("The key file is protected. Enter its passphrase.") from exc
                except (paramiko.SSHException, ValueError) as exc:
                    raise AuthFailed(
                        "The key file could not be read. The passphrase may be wrong, or the format is not supported."
                    ) from exc
                transport.auth_publickey(user, pkey)
            else:
                transport.auth_password(user, password)
            self._sftp = paramiko.SFTPClient.from_transport(transport)
        except paramiko.AuthenticationException as exc:
            self.close()
            raise AuthFailed(f"{host} did not accept the sign-in.") from exc
        except RemoteError:
            self.close()
            raise
        except (OSError, paramiko.SSHException, EOFError, ValueError) as exc:
            self.close()
            raise RemoteError(f"Could not connect to {host}: {exc}") from exc

    def _client(self) -> paramiko.SFTPClient:
        if self._sftp is None:
            raise RemoteError("The connection is closed.")
        return self._sftp

    def close(self) -> None:
        sftp, self._sftp = self._sftp, None
        transport, self._transport = self._transport, None
        for item in (sftp, transport):
            try:
                if item is not None:
                    item.close()
            except (OSError, paramiko.SSHException):
                pass

    def home(self) -> str:
        try:
            return self._client().normalize(".")
        except (OSError, paramiko.SSHException):
            return "/"

    def listdir(self, path: str) -> list[RemoteEntry]:
        try:
            items = self._client().listdir_attr(path)
        except (OSError, paramiko.SSHException) as exc:
            raise RemoteError(f"Could not list {path}: {exc}") from exc
        entries = [
            RemoteEntry(
                a.filename, stat.S_ISDIR(a.st_mode or 0),
                None if a.st_size is None else int(a.st_size),
                None if a.st_mtime is None else float(a.st_mtime),
            )
            for a in items
        ]
        return sorted(entries, key=lambda e: (not e.is_dir, e.name.casefold()))

    def size(self, path: str) -> int | None:
        try:
            size = self._client().stat(path).st_size
            return None if size is None else int(size)
        except (OSError, paramiko.SSHException):
            return None

    def stat(self, path: str) -> RemoteStat:
        try:
            info = self._client().stat(path)
        except FileNotFoundError:
            return ABSENT
        except OSError as exc:
            return ABSENT if exc.errno == errno.ENOENT else UNKNOWN_STAT
        except paramiko.SSHException:
            return UNKNOWN_STAT
        return RemoteStat(
            True, stat.S_ISDIR(info.st_mode or 0),
            None if info.st_size is None else int(info.st_size),
            None if info.st_mtime is None else float(info.st_mtime),
        )

    def rename(self, source: str, target: str) -> None:
        """SSH_FXP_RENAME, which refuses to replace an existing target."""
        try:
            self._client().rename(source, target)
        except OSError as exc:
            raise RemoteError(f"Could not rename {source.rsplit('/', 1)[-1]}: {exc}") from exc
        except paramiko.SSHException as exc:
            raise UnknownOutcome(f"The server did not answer the rename: {exc}") from exc

    def remove(self, path: str) -> None:
        try:
            self._client().remove(path)
        except OSError as exc:
            raise RemoteError(f"Could not delete {path.rsplit('/', 1)[-1]}: {exc}") from exc
        except paramiko.SSHException as exc:
            raise UnknownOutcome(f"The server did not answer the delete: {exc}") from exc

    def atomic_replace(self, source: str, target: str) -> bool:
        """posix-rename@openssh.com where offered; False when not (nothing changed)."""
        client = self._client()
        try:
            client.posix_rename(source, target)
            return True
        except OSError:
            # Not offered, or refused: if the temp is still there, nothing happened.
            if self.stat(source).exists:
                return False
            raise UnknownOutcome("The server did not confirm replacing the file.")
        except paramiko.SSHException as exc:
            raise UnknownOutcome(f"The server did not answer the replace: {exc}") from exc

    def mkdir(self, path: str) -> None:
        try:
            self._client().mkdir(path)
        except (OSError, paramiko.SSHException) as exc:
            if not self.exists(path):
                raise RemoteError(f"Could not create {path}: {exc}") from exc

    def set_mtime(self, path: str, when: float) -> bool:
        try:
            self._client().utime(path, (int(when), int(when)))
            return True
        except (OSError, paramiko.SSHException):
            return False

    def download(self, remote: str, local: Path, progress: Progress | None = None,
                 cancel: threading.Event | None = None, resume: bool = True) -> str:
        """Same contract as FtpSession.download (resume, A1 size check)."""
        local = Path(local)
        local.parent.mkdir(parents=True, exist_ok=True)
        known = self.size(remote)  # None: unknown, 0: a genuinely empty file
        total = known or 0
        existing = local.stat().st_size if resume and local.exists() else 0
        if known is not None and existing == known and resume and local.exists():
            if progress:
                progress(total, total)
            return "already-complete"
        if known is not None and existing > known:
            existing = 0  # bigger than the server file (an empty one included): start again
        done = existing
        try:
            with self._client().open(remote, "rb") as source, local.open("ab" if existing else "wb") as out:
                if existing:
                    out.truncate(existing)
                    out.seek(existing)
                    source.seek(existing)
                source.prefetch()
                while True:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled("Cancelled.")
                    chunk = source.read(BLOCK)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
        except (OSError, paramiko.SSHException) as exc:
            raise RemoteError(f"Could not download {remote}: {exc}") from exc
        _check_size(local, known, remote)
        return "downloaded"

    def upload(self, local: Path, remote: str, progress: Progress | None = None,
               cancel: threading.Event | None = None) -> None:
        local = Path(local)
        total = local.stat().st_size
        done = 0
        try:
            with local.open("rb") as source, self._client().open(remote, "wb") as out:
                out.set_pipelined(True)
                while True:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled("Cancelled.")
                    chunk = source.read(BLOCK)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
        except Cancelled:
            try:
                self._client().remove(remote)
            except (OSError, paramiko.SSHException):
                pass
            raise
        except (OSError, paramiko.SSHException) as exc:
            raise RemoteError(f"Could not upload {local.name}: {exc}") from exc
