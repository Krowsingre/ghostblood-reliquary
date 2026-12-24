"""The window side of updating Ghostblood itself (see app_update.py).

At start (when "Check for Updates" is on) and whenever that switch is turned
on, Ghostblood asks GitHub for its latest release in the background. A newer
one is offered in the title-bar confirmation panel; nothing is downloaded or
installed unless the person chooses Update.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

from . import app_update
from .version import __version__


class AppUpdateCheckWorker(QThread):
    """Emits exactly one result: (newer release or None, error text)."""

    finished_result = Signal(object, str)

    def run(self) -> None:
        try:
            release = app_update.check_for_update()
        except Exception as exc:  # noqa: BLE001 - shown to the person, never fatal
            self.finished_result.emit(None, str(exc) or exc.__class__.__name__)
            return
        self.finished_result.emit(release, "")


class AppUpdateDownloadWorker(QThread):
    """Downloads and checks the installer; emits (path or None, error text)."""

    progress = Signal(int, int)
    finished_result = Signal(object, str)

    def __init__(self, release: app_update.AppRelease, folder: Path, parent=None) -> None:
        super().__init__(parent)
        self.release = release
        self.folder = Path(folder)

    def run(self) -> None:
        try:
            for old in self.folder.glob(app_update.INSTALLER_PREFIX + "*" + app_update.INSTALLER_SUFFIX):
                old.unlink(missing_ok=True)  # installers from earlier updates
            path = app_update.download_installer(
                self.release,
                self.folder,
                lambda done, total: self.progress.emit(int(done), int(total)),
            )
        except Exception as exc:  # noqa: BLE001 - shown to the person
            self.finished_result.emit(None, str(exc) or exc.__class__.__name__)
            return
        self.finished_result.emit(path, "")


class AppUpdateMixin:
    """Mixed into GhostbloodWindow, which provides settings, paths and the
    application confirmation panel."""

    _APP_UPDATE_SETTING = "updates/auto_check"
    _app_update_check_worker: AppUpdateCheckWorker | None = None
    _app_update_download_worker: AppUpdateDownloadWorker | None = None
    _app_update_release: app_update.AppRelease | None = None

    def app_update_busy(self) -> bool:
        return any(
            worker is not None and worker.isRunning()
            for worker in (self._app_update_check_worker, self._app_update_download_worker)
        )

    def start_app_update_check(self, manual: bool = False) -> bool:
        """Look for a newer Ghostblood. ``manual`` also reports "up to date"
        and errors; the start-up check only speaks when there is an update."""
        if self.app_update_busy():
            return False
        if not manual and not self.settings.value(self._APP_UPDATE_SETTING, True, type=bool):
            return False
        worker = AppUpdateCheckWorker()
        worker.finished_result.connect(
            lambda release, error: self._app_update_checked(release, error, manual)
        )
        self._app_update_check_worker = worker
        worker.start()
        return True

    def _app_update_checked(self, release, error: str, manual: bool) -> None:
        worker = self._app_update_check_worker
        self._app_update_check_worker = None
        if worker is not None:
            worker.wait(2000)
        if error:
            if manual:
                self.show_application_notice("Could not check for updates", error)
            return
        if release is None:
            if manual:
                self.show_application_notice(
                    "Ghostblood is up to date",
                    f"You have the latest version, {__version__}.",
                )
            return
        self._app_update_release = release
        if not app_update.can_install_updates():
            if manual:
                self.show_application_notice(
                    f"Ghostblood {release.version} is available",
                    "This copy runs from source, so it does not update itself. "
                    "Update it with git, or install the new version from the "
                    f"release page: {release.page_url}",
                )
            return
        if (
            self._confirmation_active
            or self._confirmation_transitioning
            or self._profile_update_active()
        ):
            return  # never on top of another question; offered again next start
        self.show_application_confirmation("close")
        self._confirmation_action = "app-update"
        self.app_confirmation.configure_confirmation(
            f"Update to Ghostblood {release.version}?",
            f"You have {__version__}. Ghostblood downloads the installer, checks it, "
            "then closes, updates itself and opens again.",
            confirm_text="Update",
            cancel_text="Later",
        )
        self.app_confirmation.apply_scale(self.scale_factor)

    def _app_update_action_selected(self, choice: str) -> None:
        release = self._app_update_release
        if str(choice).strip().lower() != "confirm" or release is None:
            self.hide_application_confirmation()
            return
        if self._operation_active() or self._profile_update_active():
            self._confirmation_action = "notice"
            self.app_confirmation.configure_notice(
                "Finish what is running first",
                "Ghostblood can update once nothing is downloading, sending or "
                "updating its tools. It will offer the update again next time it starts.",
                button_text="Close",
            )
            self.app_confirmation.apply_scale(self.scale_factor)
            return
        self._confirmation_action = "app-update-progress"
        self.app_confirmation.configure_progress(
            f"Updating to Ghostblood {release.version}",
            "Downloading the installer...",
            0.0,
        )
        worker = AppUpdateDownloadWorker(release, Path(self.paths.app_data) / "updates")
        worker.progress.connect(self._app_update_progress)
        worker.finished_result.connect(self._app_update_downloaded)
        self._app_update_download_worker = worker
        worker.start()

    def _app_update_progress(self, done: int, total: int) -> None:
        if self._confirmation_action != "app-update-progress":
            return
        megabytes = done / (1024 * 1024)
        if total > 0:
            self.app_confirmation.set_progress_status(
                f"Downloading the installer... {megabytes:.0f} of {total / (1024 * 1024):.0f} MB",
                min(100.0, 100.0 * done / total),
            )
        else:
            self.app_confirmation.set_progress_status(
                f"Downloading the installer... {megabytes:.0f} MB", None
            )

    def _app_update_downloaded(self, path, error: str) -> None:
        worker = self._app_update_download_worker
        self._app_update_download_worker = None
        if worker is not None:
            worker.wait(2000)
        if error or path is None:
            self._confirmation_action = "notice"
            self.app_confirmation.configure_notice(
                "The update did not download",
                f"{error or 'No installer was saved.'} Ghostblood was not changed.",
                button_text="Close",
            )
            self.app_confirmation.apply_scale(self.scale_factor)
            return
        self.app_confirmation.set_progress_status("Starting the installer...", 100.0)
        try:
            app_update.launch_installer(Path(path))
        except OSError as exc:
            self._confirmation_action = "notice"
            self.app_confirmation.configure_notice(
                "The installer did not start",
                f"{exc}. Ghostblood was not changed.",
                button_text="Close",
            )
            self.app_confirmation.apply_scale(self.scale_factor)
            return
        # The installer waits for Ghostblood to close, replaces it, then opens it.
        self._quit_confirmed = True
        self.hide_application_confirmation(on_finished=self.close)

    def _stop_app_update_workers(self) -> None:
        from . import tool_downloads

        if self._app_update_download_worker is not None and self._app_update_download_worker.isRunning():
            tool_downloads.request_cancel()  # quitting: stop the download at once
        for worker in (self._app_update_check_worker, self._app_update_download_worker):
            if worker is not None and worker.isRunning():
                worker.wait(self._WORKER_STOP_WAIT_MS)
