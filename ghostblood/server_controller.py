from __future__ import annotations

import queue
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
from .servers.sync import Action, compare as compare_folders, run_sync
from .servers.publish import is_leftover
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
    compared = Signal(list, str, str)  # [Difference], local folder, server folder
    background_progress = Signal(int, int)  # bytes done, bytes total of the running background send
    background_done = Signal(str, bool, str)  # site name, ok, message
    _bg_callback = Signal(object, bool, list, object)

    def __init__(self, folder: Path, parent=None) -> None:
        super().__init__(parent)
        self.sites = SiteStore(Path(folder) / "sites.json")
        self.trust = TrustStore(Path(folder) / "known-servers.json")
        self._session: RemoteSession | None = None
        self._site: SavedSite | None = None
        self.path = "/"
        self._cancel = threading.Event()
        self._cancel_bg = threading.Event()
        self._shutting_down = False
        self._busy = False
        self._lock = threading.Lock()
        self._run_passwords: dict[str, str] = {}  # entered this run only, never written anywhere
        self._bg_jobs: list[tuple] = []
        self._bg_thread: threading.Thread | None = None
        self._bg_running = False
        self._bg_callback.connect(lambda cb, ok, paths, sizes: cb(ok, paths, sizes) if cb else None)
        # 2A: all work on the browsing connection runs one job at a time on one
        # thread, so a listing can never interleave with a transfer on the same
        # session. Each job belongs to a connection generation; a job queued for
        # an older connection is dropped instead of running on the new one.
        self._jobs: queue.Queue = queue.Queue()
        self._generation = 0
        self._worker: threading.Thread | None = None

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
                          on_done: Callable[[bool, list[Path], dict[str, int | None]], None] | None = None) -> None:
        """Upload on a private connection.

        on_done(ok, sent, remote_sizes) runs on the GUI thread. ``sent`` lists only the
        local files whose upload finished without an error (item-level evidence), and
        ``remote_sizes`` maps each of them (as str) to the size the server reports for
        the copy it now holds, or None when the server could not say.
        """
        with self._lock:
            self._bg_jobs.append((site, password, [Path(p) for p in paths], remote_dir, on_done))
            if not self._bg_running:
                self._bg_running = True
                self._bg_thread = threading.Thread(target=self._bg_worker, name="server-send", daemon=True)
                self._bg_thread.start()

    def _bg_worker(self) -> None:
        session: RemoteSession | None = None
        session_site = ""
        try:
            while True:
                with self._lock:
                    if not self._bg_jobs:
                        self._bg_running = False  # decided under the lock, so a job added now starts a new worker
                        return
                    site, password, paths, remote_dir, on_done = self._bg_jobs.pop(0)
                ok, message = True, ""
                sent: list[Path] = []
                sizes: dict[str, int | None] = {}
                if not self._shutting_down:
                    self._cancel_bg.clear()  # a stop only ever applies to the job that was running
                try:
                    if session is None or session_site != site.id:
                        if session is not None:
                            session.close()
                            session = None  # GB-018: a failed connect must not leave a closed one here
                        session = connect(site, password, self.trust)
                        session_site = site.id
                    target = remote_dir or session.home()
                    summary = upload_paths(
                        session, paths, target, conflict=RENAME, cancel=self._cancel_bg,
                        report=lambda _name, done, total: self.background_progress.emit(done, total),
                    )
                    for local, remote in summary.sent:
                        sent.append(local)
                        try:
                            sizes[str(local)] = session.size(remote)
                        except RemoteError:
                            sizes[str(local)] = None
                    if summary.failed or summary.skipped or summary.conflicts:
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
                    if session is not None:
                        try:
                            session.close()
                        except Exception:  # noqa: BLE001
                            pass
                    session = None
                    ok, message = False, str(exc)
                except Exception as exc:  # noqa: BLE001 - a local file error must still report back
                    if session is not None:
                        try:
                            session.close()
                        except Exception:  # noqa: BLE001
                            pass
                    session = None
                    ok, message = False, f"Sending failed: {exc}"
                self.background_done.emit(site.name, ok, message)
                self._bg_callback.emit(on_done, ok, sent, sizes)
        finally:
            with self._lock:
                if self._bg_thread is threading.current_thread():
                    self._bg_running = False  # also covers a worker that died on an error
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
        with self._lock:
            self._generation += 1
            token = self._generation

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
                stale = token != self._generation  # another connect or a disconnect came first
                if not stale:
                    self._session, self._site = session, site
                    self._generation += 1
            if stale:
                session.close()  # GB-018: never leak the earlier connection
                return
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
            self._generation += 1
            self._busy = False  # queued work for that connection is dropped, so nothing would clear it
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
            if self._session is session:
                self.status.emit(str(exc))
            return
        if self._session is not session:
            return  # a result from an older connection
        self.path = path
        self.listing.emit(path, entries)
        leftovers = [e.name for e in entries if is_leftover(e.name)]
        if leftovers:
            # 4.6 step 7: shown, never deleted automatically.
            self.status.emit(
                "Leftover files from an interrupted upload are in this folder: "
                + ", ".join(leftovers[:5]) + (" and more" if len(leftovers) > 5 else "")
                + ". Ghostblood never deletes them by itself; remove them once you have checked them."
            )

    def refresh(self) -> None:
        self.go(self.path)

    def _background(self, fn: Callable[[], None]) -> None:
        with self._lock:
            self._jobs.put((self._generation, fn))
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run_jobs, name="server-work", daemon=True)
                self._worker.start()

    def _run_jobs(self) -> None:
        while True:
            try:
                generation, fn = self._jobs.get(timeout=5.0)
            except queue.Empty:
                with self._lock:
                    if self._jobs.empty():
                        self._worker = None
                        return
                continue
            if generation != self._generation:
                continue  # queued for a connection that is gone
            try:
                fn()
            except Exception as exc:  # noqa: BLE001 - one bad job must not stop the queue
                self.status.emit(f"Server work failed: {exc}")

    # -- transfers -------------------------------------------------------
    def busy(self) -> bool:
        return self._busy

    def _claim(self) -> RemoteSession | None:
        """GB-018: check and take the busy flag in one step."""
        with self._lock:
            session = self._session
            if session is None or self._busy:
                return None
            self._busy = True
            return session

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

    def compare(self, local_dir: Path, remote_dir: str, by: str = "time") -> bool:
        """Look at both folders and report how they differ. Changes nothing."""
        session = self._claim()
        if session is None:
            return False
        self._cancel.clear()
        self.status.emit("Comparing folders...")

        def work() -> None:
            try:
                differences = compare_folders(session, Path(local_dir), remote_dir, by, self._cancel)
            except Cancelled:
                self._busy = False
                self.status.emit("Comparing was cancelled.")
                self.compared.emit([], str(local_dir), remote_dir)
                return
            except RemoteError as exc:
                self._busy = False
                self.status.emit(str(exc))
                self.compared.emit([], str(local_dir), remote_dir)
                return
            except Exception as exc:  # noqa: BLE001 - never leave the page stuck
                self._busy = False
                self.status.emit(f"Could not compare the folders: {exc}")
                self.compared.emit([], str(local_dir), remote_dir)
                return
            self._busy = False
            self.status.emit(f"Compared {len(differences)} files.")
            self.compared.emit(differences, str(local_dir), remote_dir)

        self._background(work)
        return True

    def sync(self, local_dir: Path, remote_dir: str, actions: list[Action]) -> bool:
        """Copy what the chosen actions name. Never deletes anything."""
        return self._transfer("Sync", lambda s, c, r: run_sync(
            s, Path(local_dir), remote_dir, actions, cancel=c, report=r), refresh=True)

    def _transfer(self, label: str, run, refresh: bool = False) -> bool:
        session = self._claim()
        if session is None:
            return False
        self._cancel.clear()

        def report(name: str, done: int, total: int) -> None:
            self.progress.emit(f"{label}: {name}", done, total)

        def work() -> None:
            ok, message = True, ""
            try:
                summary = run(session, self._cancel, report)
                parts = [f"{len(summary.done)} done"]
                if summary.already:
                    parts.append(f"{len(summary.already)} already there (same size, nothing transferred)")
                if summary.unverified:
                    parts.append(f"{len(summary.unverified)} saved without a size check (the server gave no size)")
                if summary.skipped:
                    parts.append(f"{len(summary.skipped)} skipped")
                if summary.conflicts:
                    ok = False
                    parts.append(f"{len(summary.conflicts)} left alone: {summary.conflicts[0][1]}")
                if summary.warnings:
                    parts.append(summary.warnings[0])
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

    def cancel_background(self) -> None:
        """Stop the send that is running in the background (the next one still runs)."""
        self._cancel_bg.set()

    def shutdown(self) -> None:
        self._shutting_down = True
        self._cancel.set()
        self._cancel_bg.set()
        self.disconnect_site()


__all__ = ["ServerController", "CONFLICT_RULES"]
