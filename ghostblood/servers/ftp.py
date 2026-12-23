from __future__ import annotations

import ftplib
import hashlib
import re
import ssl
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from .base import AuthFailed, Cancelled, Progress, RemoteEntry, RemoteError, RemoteSession
from .trust import TrustStore

BLOCK = 64 * 1024
_UNIX_LIST = re.compile(
    r"^(?P<perm>[-dlbcps])[rwxsStT-]{9}[+@.]?\s+\d+\s+\S+\s+\S+\s+(?P<size>\d+)\s+"
    r"(?P<date>\w{3}\s+\d+\s+[\d:]+)\s+(?P<name>.+)$"
)


def _parse_modify(value: str) -> float:
    try:
        return datetime.strptime(value[:14], "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return 0.0


class FtpSession(RemoteSession):
    """Plain FTP, or FTPS (explicit TLS) when secure is true."""

    def __init__(self, host: str, port: int, user: str, password: str, *, secure: bool,
                 trust: TrustStore | None = None, timeout: float = 20.0) -> None:
        self.protocol = "ftps" if secure else "ftp"
        self.host, self.port, self.user, self._password = host, port or 21, user or "anonymous", password
        self._secure, self._trust, self._timeout = secure, trust, timeout
        self._ftp: ftplib.FTP | None = None
        self._connect()

    # -- connection ------------------------------------------------------
    def _connect(self) -> None:
        try:
            if self._secure:
                context = ssl.create_default_context()
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE  # identity is decided by the trust store below
                ftp: ftplib.FTP = ftplib.FTP_TLS(context=context, timeout=self._timeout)
                ftp.connect(self.host, self.port)
                ftp.auth()
                der = ftp.sock.getpeercert(True)  # type: ignore[union-attr]
                fingerprint = hashlib.sha256(der).hexdigest()
                if self._trust is not None:
                    self._trust.check(self.host, self.port, "certificate", fingerprint)
                ftp.login(self.user, self._password)
                ftp.prot_p()  # type: ignore[attr-defined]
            else:
                ftp = ftplib.FTP(timeout=self._timeout)
                ftp.connect(self.host, self.port)
                ftp.login(self.user, self._password)
            ftp.voidcmd("TYPE I")
        except ftplib.error_perm as exc:
            raise AuthFailed(f"{self.host} did not accept the user name or password ({exc}).") from exc
        except (OSError, ftplib.Error, EOFError) as exc:
            raise RemoteError(f"Could not connect to {self.host}: {exc}") from exc
        self._ftp = ftp

    def _conn(self) -> ftplib.FTP:
        if self._ftp is None:
            self._connect()
        assert self._ftp is not None
        return self._ftp

    def _drop(self) -> None:
        ftp, self._ftp = self._ftp, None
        if ftp is not None:
            try:
                ftp.close()
            except OSError:
                pass

    def close(self) -> None:
        ftp, self._ftp = self._ftp, None
        if ftp is not None:
            try:
                ftp.quit()
            except (OSError, ftplib.Error, EOFError):
                try:
                    ftp.close()
                except OSError:
                    pass

    # -- browsing --------------------------------------------------------
    def home(self) -> str:
        try:
            return self._conn().pwd() or "/"
        except (OSError, ftplib.Error, EOFError):
            return "/"

    def listdir(self, path: str) -> list[RemoteEntry]:
        ftp = self._conn()
        try:
            entries = []
            for name, facts in ftp.mlsd(path, facts=["type", "size", "modify"]):
                kind = facts.get("type", "")
                if kind in {"cdir", "pdir"} or name in {".", ".."}:
                    continue
                entries.append(RemoteEntry(name, kind == "dir", int(facts.get("size") or 0),
                                           _parse_modify(facts.get("modify", ""))))
            return sorted(entries, key=lambda e: (not e.is_dir, e.name.casefold()))
        except ftplib.error_perm:
            pass  # no MLSD: fall back to the older listing
        except (OSError, ftplib.Error, EOFError) as exc:
            self._drop()
            raise RemoteError(f"Could not list {path}: {exc}") from exc
        lines: list[str] = []
        try:
            ftp.retrlines(f"LIST {path}", lines.append)
        except (OSError, ftplib.Error, EOFError) as exc:
            self._drop()
            raise RemoteError(f"Could not list {path}: {exc}") from exc
        entries = []
        for line in lines:
            match = _UNIX_LIST.match(line.strip())
            if match and match["name"] not in {".", ".."}:
                entries.append(RemoteEntry(match["name"].split(" -> ")[0], match["perm"] == "d", int(match["size"])))
        return sorted(entries, key=lambda e: (not e.is_dir, e.name.casefold()))

    def size(self, path: str) -> int | None:
        """The file's size in bytes, or None when the server cannot say.

        SIZE depends on the transfer type, and every folder listing (LIST, MLSD)
        leaves the connection in text mode (ftplib's retrlines sends TYPE A), so
        binary mode is set again first: some servers refuse SIZE in text mode and
        others report the size after line-ending conversion.
        """
        try:
            ftp = self._conn()
            ftp.voidcmd("TYPE I")
            return ftp.size(path)
        except (OSError, ftplib.Error, EOFError, ValueError):
            return None

    def mkdir(self, path: str) -> None:
        try:
            self._conn().mkd(path)
        except ftplib.error_perm as exc:
            if not self.exists(path):
                raise RemoteError(f"Could not create {path}: {exc}") from exc
        except (OSError, ftplib.Error, EOFError) as exc:
            self._drop()
            raise RemoteError(f"Could not create {path}: {exc}") from exc

    def set_mtime(self, path: str, when: float) -> bool:
        stamp = time.strftime("%Y%m%d%H%M%S", time.gmtime(when))
        try:
            self._conn().voidcmd(f"MFMT {stamp} {path}")
            return True
        except (OSError, ftplib.Error, EOFError):
            return False

    # -- transfer --------------------------------------------------------
    def download(self, remote: str, local: Path, progress: Progress | None = None,
                 cancel: threading.Event | None = None, resume: bool = True) -> None:
        ftp = self._conn()
        known = self.size(remote)  # None: unknown, 0: a genuinely empty file
        total = known or 0
        local = Path(local)
        local.parent.mkdir(parents=True, exist_ok=True)
        has_partial = resume and local.exists()
        existing = local.stat().st_size if has_partial else 0
        if known is not None and has_partial and existing == known:
            if progress:
                progress(total, total)
            return
        if known is not None and existing > known:
            existing = 0  # bigger than the server file (an empty one included): start again
        for rest in ([existing, 0] if existing else [0]):
            done = rest
            try:
                with local.open("ab" if rest else "wb") as handle:
                    if rest:
                        handle.truncate(rest)
                        handle.seek(rest)

                    def write(chunk: bytes) -> None:
                        nonlocal done
                        if cancel is not None and cancel.is_set():
                            raise Cancelled("Cancelled.")
                        handle.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(done, total)

                    ftp.retrbinary(f"RETR {remote}", write, BLOCK, rest=rest or None)
                return
            except Cancelled:
                self._drop()
                raise
            except ftplib.error_perm as exc:
                if rest:
                    continue  # the server refused to resume: start again from zero
                raise RemoteError(f"Could not download {remote}: {exc}") from exc
            except (OSError, ftplib.Error, EOFError) as exc:
                self._drop()
                raise RemoteError(f"Could not download {remote}: {exc}") from exc

    def upload(self, local: Path, remote: str, progress: Progress | None = None,
               cancel: threading.Event | None = None) -> None:
        ftp = self._conn()
        local = Path(local)
        total = local.stat().st_size
        done = 0

        def sent(chunk: bytes) -> None:
            nonlocal done
            if cancel is not None and cancel.is_set():
                raise Cancelled("Cancelled.")
            done += len(chunk)
            if progress:
                progress(done, total)

        try:
            with local.open("rb") as handle:
                ftp.storbinary(f"STOR {remote}", handle, BLOCK, callback=sent)
        except Cancelled:
            self._drop()
            try:
                self._conn().delete(remote)  # do not leave half a file behind
            except (RemoteError, OSError, ftplib.Error, EOFError):
                pass
            raise
        except (OSError, ftplib.Error, EOFError) as exc:
            self._drop()
            raise RemoteError(f"Could not upload {local.name}: {exc}") from exc
