from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, Signal

from .servers.base import (
    AuthFailed,
    Cancelled,
    ChangedIdentity,
    RemoteEntry,
    RemoteError,
    RemoteSession,
    UnknownIdentity,
    join,
)
from .servers.sites import PasswordVault, SavedSite, SiteStore, connect
from .servers.tree import CONFLICT_RULES, RENAME, download_paths, upload_paths
from .servers.trust import TrustStore


class ServerController(QObject):
    """Connects to saved servers and runs browsing and transfers off the GUI thread."""

    sites_changed = Signal()
    connected = Signal(str, str)  # site name, starting path
    disconnected = Signal()
    listing = Signal(str, list)  # path, [RemoteEntry]
    password_needed = Signal(object, str)  # SavedSite, reason
    identity_question = Signal(object, object, str)  # SavedSite, error, password (kept for the retry)
    status = Signal(str)
    progress = Signal(str, int, int)
    finished = Signal(bool, str)
    background_done = Signal(str, bool, str)  # site name, ok, message
    _bg_callback = Signal(object, bool, list)

    def __init__(self, folder: Path, parent=None) -> None:
        super().__init__(parent)
        self.sites = SiteStore(Path(folder) / "sites.json")
        self.trust = TrustStore(Path(folder) / "known-servers.json")
        self._session: RemoteSession | None = None
        self._site: SavedSite | None = None
        self.path = "/"
        self._cancel = threading.Event()
        self._cancel_bg = threading.Event()
        self._busy = False
        self._lock = threading.Lock()
        self._run_passwords: dict[str, str] = {}  # entered this run only, never written anywhere
        self._bg_jobs: list[tuple] = []
        self._bg_thread: threading.Thread | None = None
        self._bg_callback.connect(lambda cb, ok, paths: cb(ok, paths) if cb else None)

    # -- saved sites -----------------------------------------------------
    def save_site(self, site: SavedSite, password: str | None = None) -> SavedSite:
        saved = self.sites.save(site)
        if password:
            PasswordVault.store(saved.id, password)
        self.sites_changed.emit()
        return saved

    def remove_site(self, site_id: str) -> None:
        if self._site is not None and self._site.id == site_id:
            self.disconnect_site()
        self.sites.remove(site_id)
        self.sites_changed.emit()

    def vault_available(self) -> bool:
        return PasswordVault.available()

    # -- sending from Download (own connection, so browsing is not disturbed) -------
    def credentials_for(self, site: SavedSite) -> str | None:
        """The password to use, "" when none is needed, or None when the person must be asked."""
        if site.key_file or not site.user:
            return self._run_passwords.get(site.id, "")
        return self._run_passwords.get(site.id) or PasswordVault.recall(site.id)

    def remember_for_run(self, site_id: str, password: str) -> None:
        self._run_passwords[site_id] = password

    def upload_background(self, site: SavedSite, password: str, paths: list[Path], remote_dir: str,
                          on_done: Callable[[bool, list[Path]], None] | None = None) -> None:
        with self._lock:
            self._bg_jobs.append((site, password, [Path(p) for p in paths], remote_dir, on_done))
            if self._bg_thread is None or not self._bg_thread.is_alive():
                self._bg_thread = threading.Thread(target=self._bg_worker, name="server-send", daemon=True)
                self._bg_thread.start()

    def _bg_worker(self) -> None:
        session: RemoteSession | None = None
        session_site = ""
        try:
            while True:
                with self._lock:
                    if not self._bg_jobs:
                        return
                    site, password, paths, remote_dir, on_done = self._bg_jobs.pop(0)
                ok, message = True, ""
                try:
                    if session is None or session_site != site.id:
                        if session is not None:
                            session.close()
                        session = connect(site, password, self.trust)
                        session_site = site.id
                    target = remote_dir or session.home()
                    summary = upload_paths(session, paths, target, conflict=RENAME, cancel=self._cancel_bg)
                    if summary.failed or summary.skipped:
                        ok = False
                        message = summary.failed[0][1] if summary.failed else "Some files were skipped."
                    else:
                        message = f"Sent {len(summary.done)} file{'s' if len(summary.done) != 1 else ''} to {site.name}."
                except UnknownIdentity:
                    ok, message = False, f"{site.host} has not been trusted yet. Open it once in Transfer to check its fingerprint."
                except ChangedIdentity as exc:
                    ok, message = False, str(exc)
                except AuthFailed:
                    self._run_passwords.pop(site.id, None)
                    ok, message = False, f"{site.host} did not accept the sign-in."
                except Cancelled:
                    ok, message = False, "Sending was cancelled."
                except RemoteError as exc:
                    session = None
                    ok, message = False, str(exc)
                self.background_done.emit(site.name, ok, message)
                self._bg_callback.emit(on_done, ok, paths if ok else [])
        finally:
            if session is not None:
                session.close()

    # -- connection ------------------------------------------------------
    def is_connected(self) -> bool:
        return self._session is not None

    def current_site(self) -> SavedSite | None:
        return self._site

    def open_site(self, site: SavedSite, password: str | None = None, save_password: bool = False) -> None:
        """Connect. Asks for the password first when none is saved or given."""
        if password is None:
            password = PasswordVault.recall(site.id) if site.id else None
        if password is None and not site.key_file and site.user:
            self.password_needed.emit(site, "")
            return
        self.disconnect_site()
        self.status.emit(f"Connecting to {site.host}...")

        def work() -> None:
            try:
                session = connect(site, password or "", self.trust)
            except UnknownIdentity as exc:
                self.identity_question.emit(site, exc, password or "")
                return
            except ChangedIdentity as exc:
                self.identity_question.emit(site, exc, password or "")
                return
            except AuthFailed as exc:
                self.password_needed.emit(site, str(exc))
                return
            except RemoteError as exc:
                self.status.emit(str(exc))
                return
            if save_password and password and site.id:
                PasswordVault.store(site.id, password)
            with self._lock:
                self._session, self._site = session, site
            self.path = session.home()
            self.connected.emit(site.name, self.path)
            self._list(self.path)

        threading.Thread(target=work, name="server-connect", daemon=True).start()

    def trust_identity(self, error: UnknownIdentity) -> None:
        self.trust.trust(error.host, error.port, error.kind, error.fingerprint)

    def replace_identity(self, error: ChangedIdentity) -> None:
        self.trust.trust(error.host, error.port, error.kind, error.fingerprint)

    def disconnect_site(self) -> None:
        with self._lock:
            session, self._session, self._site = self._session, None, None
        if session is not None:
            self._cancel.set()
            threading.Thread(target=session.close, daemon=True).start()
            self.disconnected.emit()

    # -- browsing --------------------------------------------------------
    def go(self, path: str) -> None:
        self._background(lambda: self._list(path))

    def _list(self, path: str) -> None:
        session = self._session
        if session is None:
            return
        try:
            entries = session.listdir(path)
        except RemoteError as exc:
            self.status.emit(str(exc))
            return
        self.path = path
        self.listing.emit(path, entries)

    def refresh(self) -> None:
        self.go(self.path)

    def _background(self, fn: Callable[[], None]) -> None:
        threading.Thread(target=fn, name="server-work", daemon=True).start()

    # -- transfers -------------------------------------------------------
    def busy(self) -> bool:
        return self._busy

    def cancel(self) -> None:
        self._cancel.set()

    def download(self, entries: list[RemoteEntry], dest: Path, conflict: str = RENAME) -> bool:
        items = [(join(self.path, e.name), e.is_dir) for e in entries]
        return self._transfer("Download", lambda s, c, r: download_paths(
            s, items, dest, conflict=conflict, cancel=c, report=r))

    def upload(self, paths: list[Path], conflict: str = RENAME) -> bool:
        target = self.path
        return self._transfer("Upload", lambda s, c, r: upload_paths(
            s, paths, target, conflict=conflict, cancel=c, report=r), refresh=True)

    def _transfer(self, label: str, run, refresh: bool = False) -> bool:
        session = self._session
        if session is None or self._busy:
            return False
        self._busy = True
        self._cancel.clear()

        def report(name: str, done: int, total: int) -> None:
            self.progress.emit(f"{label}: {name}", done, total)

        def work() -> None:
            ok, message = True, ""
            try:
                summary = run(session, self._cancel, report)
                parts = [f"{len(summary.done)} done"]
                if summary.skipped:
                    parts.append(f"{len(summary.skipped)} skipped")
                if summary.failed:
                    ok = False
                    parts.append(f"{len(summary.failed)} failed: {summary.failed[0][1]}")
                message = f"{label} finished: " + ", ".join(parts) + "."
            except Cancelled:
                ok, message = False, f"{label} cancelled."
            except RemoteError as exc:
                ok, message = False, str(exc)
            except Exception as exc:  # noqa: BLE001 - never leave the page stuck
                ok, message = False, f"{label} failed: {exc}"
            self._busy = False
            self.finished.emit(ok, message)
            if refresh and self._session is not None:
                self._list(self.path)

        self._background(work)
        return True

    def shutdown(self) -> None:
        self._cancel.set()
        self._cancel_bg.set()
        self.disconnect_site()


__all__ = ["ServerController", "CONFLICT_RULES"]
