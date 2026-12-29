from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import (
    QEvent, QEasingCurve, QObject, QPoint, QPropertyAnimation, QRect, QRectF, QSettings, Qt,
    QThread, QTimer, QUrl, Signal
)
from PySide6.QtGui import (
    QColor, QCloseEvent, QCursor, QDesktopServices, QKeyEvent, QKeySequence, QMouseEvent,
    QPainter, QPainterPath, QShortcut
)
from PySide6.QtWidgets import (
    QApplication, QDialog, QGraphicsDropShadowEffect, QMenu, QMessageBox, QStackedWidget, QToolTip, QWidget
)

from . import tool_downloads
from .operation_registry import PREVIEW_SET, TOOL_REPLACE_SET
from .acceleration import ACCELERATION_LEVELS, DEFAULT_ACCELERATION_LEVEL
from .config import APP_NAME, APP_VERSION, WINDOW
from .pages import ApplicationConfirmationExtender, HomePage
from .preferences import PreferencesPage
from .video_player import MediaPlayerPage
from .chrome import BodySurface, NavigationPanel, TitleBar
from .paths import AppPaths
from .diagnostics import MAX_LOG_BYTES, redact_text
from .preview import PreviewPage
from .preview_stream import PreviewResolution, PreviewResolver, PreviewStreamProxy
from .profiles import ProfileStore, SUPPORTED_HANDLERS, is_probable_url
from .profile_updates import (
    ProfileInstallProgress,
    ProfileRelease,
    ProfileUpdateCheckWorker,
    ProfileUpdateInstallWorker,
    ProfileUpdateSnapshot,
)
from .runtime_tools import configure_sandbox_runtime, sandbox_program_ready
from .runtime_setup import (
    BundledRefreshWorker,
    RuntimeHealthWorker,
    RuntimeInstallProgress,
    RuntimeInstallResult,
    RuntimeInstallWorker,
    SetupRetryWorker,
    TolerantSetupResult,
)
from .site_sessions import SiteSessionStore
from .downloader import DownloadRequest, DownloadWorker, SourceInspector
from .download_queue import QueueItem, QueueRun
from .unlocks import ALL_UNLOCK_BITS, COOLDOWN_UNLOCK_BIT, MUSIC_UNLOCK_BIT
from .future_features import FUNCTIONS
from .sigil_rail import SigilRail
from .themes import build_palette, build_stylesheet, ghostblood_tokens
from .download_controller import DownloadWorkflowMixin
try:
    from .transfer_controller import TransferController
    from .server_controller import ServerController
    from . import server_dialogs

    TRANSFER_IMPORT_ERROR = ""
except ImportError as _transfer_import_error:  # a package added for Transfer is not installed yet
    TransferController = ServerController = server_dialogs = None  # type: ignore[assignment,misc]
    TRANSFER_IMPORT_ERROR = str(_transfer_import_error)
from .send_after_download import SendAfterDownloadMixin
from .tool_status import ToolStatusWorker


# Passwords are represented only by one-way hashes. Persistent settings store
# a five-bit solved-slot mask and never store submitted password text.
_PASSWORD_HASH_TO_SLOT = {
    "2972f9afb85ba78fdc5aa4970eef30ddecc4ed690bdef28dcfdb494543b6f401": 0,
    "baf1f24970f312d4c98cd8138be1a8312817532fcd3d4b30a9feafe6789f864d": 1,
    "f32ef6676b5c12d3ba63b199882bb4aefccdc8fcbcc3cc03cb7b61e3bbad2c07": 2,
    "dc9e2473ef83ef8432d0e75ac64fb9586eb6f8e9877c4fe4f310268cd40d89d3": 3,
    "2f2f99cd103de02e159db82823371626586bf7055ac98a089d3f653ea1595d63": 4,
    "cefb083485bfc3bc504a4eb2dfa6ea21521e90ff8d9bab0ae299bc9357b89c0a": 5,
}
_ALL_PASSWORD_SLOTS = ALL_UNLOCK_BITS
_PASSCODE_COOLDOWN_SECONDS = 5 * 60
_DEV_ENABLE_COMMAND = "DEVon"
_DEV_DISABLE_COMMAND = "DEVoff"
_PROFILE_UPDATE_COMMAND = "update"
_FUNCTIONAL_SECRET_BITS = (MUSIC_UNLOCK_BIT, COOLDOWN_UNLOCK_BIT)
_PASSWORD_SLOT_LABELS = {
    0: "Media Player",
    2: "Preview (now built in)",
    5: "keylock disengaged.",
}
_PASSWORD_SLOT_LABELS.update(
    {
        feature.unlock_bit.bit_length() - 1: feature.label
        for feature in FUNCTIONS
    }
)

_ORPHANED_UPDATE_WORKERS: list = []


class AppUpdateWorker(QThread):
    """Runs the Update on Startup check and download off the interface thread."""

    finished_result = Signal(str)

    def __init__(self, app_data: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._app_data = Path(app_data)
        self._stop = False
        self.error = ""

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        from . import app_update

        try:
            version = app_update.check_and_stage(self._app_data, lambda: self._stop)
        except Exception as exc:  # network, disk or a bad release: try again next start
            self.error = str(exc) or exc.__class__.__name__
            version = ""
        self.finished_result.emit(version)


class ManualAppUpdateWorker(QThread):
    """Check for Updates in Preferences: check now and stage a newer version."""

    finished_result = Signal(str, str)

    def __init__(self, app_data: Path, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._app_data = Path(app_data)
        self._stop = False
        self.error = ""

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        from . import app_update

        try:
            outcome, version = app_update.manual_check(self._app_data, lambda: self._stop)
        except Exception as exc:  # network, disk or a bad release
            self.error = str(exc) or exc.__class__.__name__
            outcome, version = "failed", ""
        self.finished_result.emit(outcome, version)


class GhostbloodWindow(SendAfterDownloadMixin, DownloadWorkflowMixin, QWidget):
    def __init__(
        self,
        paths: AppPaths,
        settings: QSettings,
        ready_handlers: set[str] | None = None,
        startup_progress: Callable[[int], None] | None = None,
    ) -> None:
        super().__init__()

        def report_startup(value: int) -> None:
            if startup_progress is not None:
                startup_progress(int(value))

        report_startup(94)
        self.paths = paths
        self.appearance_tokens = ghostblood_tokens()
        self.settings = settings
        if not self.settings.contains("appearance/background_motion"):
            self.settings.setValue("appearance/background_motion", True)
        if not self.settings.contains("downloads/ask_quality"):
            self.settings.setValue("downloads/ask_quality", True)
        if not self.settings.contains("downloads/validate_completed"):
            self.settings.setValue("downloads/validate_completed", True)
        if not self.settings.contains("startup/start_minimized"):
            self.settings.setValue("startup/start_minimized", False)
        # Update on Startup: on unless the person turned it off.
        if not self.settings.contains("updates/auto_check"):
            self.settings.setValue("updates/auto_check", True)
        # Preview is always available, never plays on during a download, and
        # stops when it closes. These used to be preferences.
        for retired in (
            "preview/enabled",
            "preview/continue_during_download",
            "preview/use_download_quality",
            "preview/stop_on_close",
            "preview/resume_on_open",
            "preview/stop_on_retract",
            "preview/resume_on_reopen",
            # Written on every start by older versions and never read.
            "downloads/ask_overwrite",
            "downloads/default_type",
            "history/enabled",
            "preview/clear_on_close",
        ):
            self.settings.remove(retired)
        # Acceleration is one dropdown (Off/Balanced/Fast/Maximum). The old
        # switch being off becomes Off; then the switch's key is retired.
        if self.settings.contains("downloads/acceleration_enabled"):
            if not self.settings.value("downloads/acceleration_enabled", True, type=bool):
                self.settings.setValue("downloads/acceleration_level", "Off")
            self.settings.remove("downloads/acceleration_enabled")
        saved_acceleration_level = str(
            self.settings.value("downloads/acceleration_level", DEFAULT_ACCELERATION_LEVEL)
        )
        if saved_acceleration_level not in ACCELERATION_LEVELS:
            self.settings.setValue("downloads/acceleration_level", DEFAULT_ACCELERATION_LEVEL)
        self.profile_store = ProfileStore(self.paths.profiles / "profiles.json")
        # Recover profile records only when a profile executable already exists
        # in Ghostblood's private sandbox. A genuinely fresh install remains at
        # zero profiles until Initial Setup installs them.
        for handler in SUPPORTED_HANDLERS:
            handler_ready = (
                handler in ready_handlers
                if ready_handlers is not None
                else sandbox_program_ready(handler)
            )
            if handler_ready:
                self.profile_store.ensure_handler(handler)
        report_startup(95)
        self.site_session_store = SiteSessionStore(self.paths.site_sessions)
        self.download_worker: DownloadWorker | None = None
        self._parallel_plan = None
        self._parallel_workers: dict[int, DownloadWorker] = {}
        self._parallel_requests: dict[int, DownloadRequest] = {}
        self._parallel_progress: dict[int, object] = {}
        self._parallel_stops: dict[int, str] = {}
        self._parallel_finishing = False
        self.source_inspector: SourceInspector | None = None
        self._inspection_urls: list[str] = []
        self._inspection_index = 0
        self._inspection_items: list[QueueItem] = []
        self._inspection_profiles: list[str] = []
        self._inspection_titles: list[str] = []
        self._inspection_notes: list[str] = []
        self.active_request: DownloadRequest | None = None
        self._pending_history_request: DownloadRequest | None = None
        self._pending_queue_items: list[QueueItem] = []
        self._pending_queue_name = "Download Queue"
        self._pending_download_quality = ""
        self._pending_download_mode = "audio"
        self.queue_run: QueueRun | None = None
        self.preview_worker: PreviewResolver | None = None
        self.preview_stream_proxy: PreviewStreamProxy | None = None
        self._preview_items: list[tuple[str, str]] = []
        self._preview_index = 0
        self._preview_queue_quality = "Highest"
        self._preview_context = "home"
        self._preview_media_mode = "video"
        self._preview_overrides: dict[str, str] = {}
        self._preview_token = 0
        self._preview_start_ms = 0
        self._snatch: dict | None = None
        self._tab_focus_step: str | None = None
        self._escape_quit_deadline = 0.0
        self._force_quit_requested = False
        self._unlock_mask = self._restored_unlock_mask()

        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        # Frameless: Ghostblood draws its own title bar. Do not add the
        # minimize or maximize button hints here: on Windows they bring back
        # the system title bar and border above Ghostblood's own.
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Window
            | Qt.WindowType.CustomizeWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setMouseTracking(True)

        # Interface Scale is gone: the interface is always drawn at its native
        # size and the window is resized like any other app. Windows display
        # scaling still applies, because Qt handles high-DPI itself. The old
        # saved value is dropped so it can never come back.
        self.scale_factor = 1.0
        self.settings.remove("window/scale")
        self._pages_needing_layout: set[int] = set()
        self._confirmation_animation: QPropertyAnimation | None = None
        self._confirmation_active = False
        self._confirmation_transitioning = False
        self._confirmation_action = ""
        self._quit_confirmed = False
        self._runtime_health_worker: RuntimeHealthWorker | None = None
        self._runtime_install_worker: RuntimeInstallWorker | None = None
        self._setup_retry_worker: SetupRetryWorker | None = None
        self._setup_missing: tuple[str, ...] = ()
        self._profile_update_check_worker: ProfileUpdateCheckWorker | None = None
        self._profile_update_install_worker: ProfileUpdateInstallWorker | None = None
        self._profile_update_snapshots: dict[str, ProfileUpdateSnapshot] = {}
        self._profile_update_order: list[str] = []
        self._profile_update_index = 0
        self._profile_update_selections: dict[str, ProfileRelease] = {}
        self._profile_update_phase = ""
        self._page_base_height = WINDOW.base_height
        self.setMinimumSize(*self._minimum_window_size())
        self.resize(*self._minimum_window_size())

        self.frame = QWidget(self)
        self.frame.setObjectName("GhostbloodFrame")
        self.frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.frame.setMouseTracking(True)
        # The resize cursor is set on the window itself, in its thin outer
        # margin. The frame keeps the ordinary arrow so the whole interface
        # does not inherit a resize cursor.
        self.frame.setCursor(Qt.CursorShape.ArrowCursor)
        frame_shadow = QGraphicsDropShadowEffect(self.frame)
        frame_shadow.setBlurRadius(18)
        frame_shadow.setOffset(0, 3)
        frame_shadow.setColor(QColor(55, 50, 46, 52))
        self.frame.setGraphicsEffect(frame_shadow)

        self.body = BodySurface(self.frame)
        self.body.setObjectName("BodySurface")
        self.body.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._ghostblood_background_path = self.paths.packaged_data / "ghostblood-home-background.png"
        self._ghostblood_preferences_background_path = (
            self.paths.packaged_data
            / "preferences"
            / "backgrounds"
            / "preferences_background_parchment.png"
        )
        self.body.configure_background(self._ghostblood_background_path)
        self.body.set_motion_enabled(
            self.settings.value("appearance/background_motion", True, type=bool)
        )

        self.title_bar = TitleBar(self)

        self.navigation_reveal = QWidget(self.frame)
        self.navigation_reveal.setObjectName("NavigationReveal")
        self.navigation_reveal.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.navigation_reveal.setAutoFillBackground(False)
        self.navigation_reveal.hide()

        self._build_navigation_menu()
        self._navigation_close_timer = QTimer(self)
        self._navigation_close_timer.setSingleShot(True)
        self._navigation_close_timer.setInterval(180)
        self._navigation_close_timer.timeout.connect(
            self._close_navigation_if_pointer_outside
        )

        self.page_stack = QStackedWidget(self.body)
        self.page_stack.setObjectName("PageStack")

        report_startup(96)
        self.pages: dict[str, QWidget] = {
            "home": HomePage(
                self.start_download,
                self.cancel_download,
                self.preview_from_home,
            ),
            "preferences": PreferencesPage(
                settings,
                self.handle_history_action,
                self.paths.history / "download-history.json",
                self.quick_redownload,
                self.custom_redownload,
                self._cache_status,
                self.set_background_motion,
                self.show_home,
                self.site_session_store.signed_in_sites,
            ),
            "preview": PreviewPage(),
            "player": MediaPlayerPage(
                self.show_home,
                lambda: self.show_page("player"),
            ),
        }
        report_startup(97)
        self.pages["preferences"].tool_status_requested.connect(self._refresh_tool_status)  # type: ignore[attr-defined]
        self.pages["preferences"].app_update_check_requested.connect(self.check_for_app_update)  # type: ignore[attr-defined]
        self.pages["preferences"].app_update_install_requested.connect(self.install_staged_app_update)  # type: ignore[attr-defined]
        self.pages["home"].configure_visual_assets(self.paths.packaged_data)  # type: ignore[attr-defined]
        self.pages["home"].mini_music_player.error_message.connect(self._show_music_error)  # type: ignore[attr-defined]
        self.pages["home"].password_submitted.connect(self._handle_password_submission)  # type: ignore[attr-defined]
        self.pages["home"].password_timed_out.connect(self._handle_password_timeout)  # type: ignore[attr-defined]
        self.pages["home"].set_functional_secret_bits(_FUNCTIONAL_SECRET_BITS)  # type: ignore[attr-defined]
        self.pages["home"].music_visibility_changed.connect(  # type: ignore[attr-defined]
            lambda _visible: self.navigation_panel.sync_unlock_actions()
        )
        self.pages["home"].download_quality_selected.connect(  # type: ignore[attr-defined]
            self._download_quality_selected
        )
        self.pages["home"].download_location_selected.connect(  # type: ignore[attr-defined]
            self._download_location_selected
        )
        self.pages["home"].download_step_cancelled.connect(  # type: ignore[attr-defined]
            self._cancel_inline_download_setup
        )
        self.pages["home"].download_step_preview_requested.connect(  # type: ignore[attr-defined]
            self.preview_from_download_step
        )
        self.pages["home"].download_completion_action.connect(  # type: ignore[attr-defined]
            self._handle_download_complete_action
        )
        home_page = self.pages["home"]
        home_page.sign_in_submitted.connect(self._sign_in_submitted)  # type: ignore[attr-defined]
        home_page.sign_in_code_submitted.connect(self._sign_in_code_submitted)  # type: ignore[attr-defined]
        home_page.sign_in_browser_requested.connect(self._sign_in_use_browser)  # type: ignore[attr-defined]
        home_page.sign_in_cookie_file_requested.connect(self._sign_in_choose_cookie_file)  # type: ignore[attr-defined]
        home_page.parallel_row_action.connect(self._parallel_row_action)  # type: ignore[attr-defined]
        home_page.parallel_cancel_all.connect(self._parallel_cancel_all)  # type: ignore[attr-defined]
        self._connect_transfer(home_page)
        home_page.sign_in_cancelled.connect(self._sign_in_cancelled)  # type: ignore[attr-defined]
        self.pages["home"].download_completion_rename.connect(  # type: ignore[attr-defined]
            self._handle_download_complete_rename
        )
        self._install_sigil_rail(home_page)
        self.pages["home"].set_unlock_mask(self._unlock_mask)  # type: ignore[attr-defined]
        self._sync_preview_availability()
        self.pages["preferences"].set_unlock_mask(self._effective_unlock_mask())  # type: ignore[attr-defined]
        self.pages["preferences"].configure_visual_assets(self.paths.packaged_data)  # type: ignore[attr-defined]
        self.pages["player"].configure_visual_assets(self.paths.packaged_data)  # type: ignore[attr-defined]
        self.pages["preview"].configure_visual_assets(self.paths.packaged_data)  # type: ignore[attr-defined]
        report_startup(99)
        for page in self.pages.values():
            self.page_stack.addWidget(page)

        self.app_confirmation = ApplicationConfirmationExtender(self.frame)
        self.app_confirmation.set_texture(
            self.paths.packaged_data / "ghostblood-dark-stone.png",
            self.paths.packaged_data / "ghostblood-red-stone.png",
        )
        self.app_confirmation.action_selected.connect(
            self._application_confirmation_action_selected
        )
        self.app_confirmation.hide()

        self.message_log_file = self.paths.logs / "message-log.txt"
        self.message_log_file.touch(exist_ok=True)
        self.pages["home"].message_logged.connect(self._append_message_log)  # type: ignore[attr-defined]

        self.preview_page = self.pages["preview"]
        self.preview_page.prepare_requested.connect(self.prepare_preview)  # type: ignore[attr-defined]
        self.preview_page.download_requested.connect(self._download_from_preview)  # type: ignore[attr-defined]
        self.preview_page.item_requested.connect(self._preview_item_requested)  # type: ignore[attr-defined]
        self.preview_page.snatch_sign_in_requested.connect(self._snatch_sign_in)  # type: ignore[attr-defined]
        self.preview_page.quality_requested.connect(self._preview_quality_requested)  # type: ignore[attr-defined]
        self.preview_page.close_requested.connect(self._close_preview_page)  # type: ignore[attr-defined]
        self.preview_page.expand_requested.connect(lambda: self.show_page("preview"))
        self.preview_page.diagnostic.connect(self._log_preview_diagnostic)
        self.preview_page.error_reported.connect(self._append_message_log)  # type: ignore[attr-defined]

        self._current_page_id = "home"
        self._previous_page_id = "home"
        self._navigation_selection = ""
        self.page_stack.setCurrentWidget(self.pages["home"])

        self._apply_appearance()
        self._apply_scale()
        self._center_on_screen()
        self._install_mouse_tracking(self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self.navigation_panel.sync_font()
        self.navigation_panel.sync_password_action()
        report_startup(99)

    def sync_ready_handlers(self, ready_handlers: set[str] | tuple[str, ...] | list[str]) -> None:
        """Refresh the live window after startup establishes sandbox profiles."""
        ready = {str(handler).strip().lower() for handler in ready_handlers}
        for handler in SUPPORTED_HANDLERS:
            if handler in ready:
                self.profile_store.ensure_handler(handler)

    def prepare_launch_overlay(self) -> None:
        """Leave the real Home background alive while launch UI owns the frame."""
        home = self.pages.get("home")
        if home is not None:
            home.prepare_launch_handoff()  # type: ignore[attr-defined]
        self.page_stack.hide()
        self.title_bar.hide()
        self.navigation_reveal.hide()
        self.navigation_panel.hide()
        self.app_confirmation.hide()
        self.body.show()
        self.body.lower()

    def reveal_launch_handoff_chrome(self) -> None:
        """Reveal Home chrome beneath the launch overlay without replacing body."""
        self.page_stack.show()
        self.title_bar.show()
        self.title_bar.raise_()
        home = self.pages.get("home")
        if home is not None:
            home.refresh_launch_handoff_targets()  # type: ignore[attr-defined]

    def _build_navigation_menu(self) -> None:
        self.navigation_panel = NavigationPanel(self)



    def _navigation_title_safe_contains(self, global_pos: QPoint) -> bool:
        title_top_left = self.title_bar.mapToGlobal(QPoint(0, 0))
        safe_width = max(0, self.title_bar.divider.x())
        safe_rect = QRect(
            title_top_left.x(),
            title_top_left.y(),
            safe_width,
            self.title_bar.height(),
        )
        return safe_rect.contains(global_pos)

    def _navigation_contains(self, global_pos: QPoint) -> bool:
        return self._navigation_title_safe_contains(
            global_pos
        ) or self.navigation_panel.contains_global_point(global_pos)

    def _cancel_navigation_close(self) -> None:
        if hasattr(self, "_navigation_close_timer"):
            self._navigation_close_timer.stop()

    def _schedule_navigation_close(self) -> None:
        if (
            hasattr(self, "_navigation_close_timer")
            and hasattr(self, "navigation_panel")
            and self.navigation_panel._open
        ):
            self._navigation_close_timer.start()

    def _set_player_navigation_clearance(self, height: int) -> None:
        player = self.pages.get("player") if hasattr(self, "pages") else None
        if player is None:
            return
        # The composited media player no longer needs a native-surface cutout.
        # Keep this hook so navigation open/close remains source-compatible with
        # the player while the page treats the requested clearance as a no-op.
        if self._current_page_id != "player":
            height = 0
        player.set_navigation_clearance(height)  # type: ignore[attr-defined]

    def _close_navigation_if_pointer_outside(self) -> None:
        if not hasattr(self, "navigation_panel") or not self.navigation_panel._open:
            return
        if self._navigation_contains(QCursor.pos()):
            return
        self.navigation_panel.close_panel()

    def _tab_focus_steps(self) -> list[tuple[str, QWidget]] | None:
        """Return Home's Tab cycle for what is on screen right now.

        Order: address bar, Audio/Video, the action buttons, the mini player,
        then the menu button last. Only controls that are shown and enabled
        take part. ``None`` means the normal Qt focus order applies (other pages,
        and Home states that have their own controls such as the folder picker).
        """
        home = self.pages.get("home")
        if home is None or self._current_page_id != "home":
            return None
        if (
            getattr(home, "_folder_picker_active", False)
            or getattr(home, "_folder_picker_transitioning", False)
            or getattr(home, "_completion_active", False)
            or getattr(home, "_completion_transitioning", False)
            or getattr(home, "_application_confirmation_visible", False)
            or getattr(home, "_launch_handoff_phase", "")
        ):
            return None

        def usable(widget: object) -> bool:
            return (
                isinstance(widget, QWidget)
                and widget.isVisible()
                and widget.isEnabled()
            )

        steps: list[tuple[str, QWidget]] = []
        step_bar = getattr(home, "download_step_bar", None)
        if step_bar is not None and step_bar.isVisible():
            for name, attribute in (
                ("quality", "quality_combo"),
                ("preview", "preview_button"),
                ("cancel", "cancel_button"),
                ("confirm", "confirm_button"),
            ):
                widget = getattr(step_bar, attribute, None)
                if usable(widget):
                    steps.append((name, widget))
        else:
            url_bar = getattr(home, "url_bar", None)
            if usable(url_bar):
                steps.append(("path-bar", url_bar))
            radio_target = getattr(home, "alt_radio_target", lambda: None)()
            if usable(radio_target):
                steps.append(("media-choice", radio_target))
            primary = getattr(home, "download_button", None)
            if usable(primary):
                steps.append(("primary-action", primary))

        mini_player = getattr(home, "mini_music_player", None)
        if usable(mini_player):
            preferred = getattr(mini_player, "play_button", mini_player)
            if usable(preferred):
                steps.append(("mini-music-player", preferred))

        steps.append(("navigation", self.title_bar.menu_button))
        return steps

    def _navigation_buttons(self) -> list[QWidget]:
        panel = self.navigation_panel
        return [
            button
            for button in getattr(panel, "_all_buttons", ())
            if isinstance(button, QWidget) and button.isVisible() and button.isEnabled()
        ]

    def _focus_in_navigation_panel(self) -> bool:
        focus = QApplication.focusWidget()
        panel = self.navigation_panel
        return bool(
            focus is not None and panel._open and (focus is panel or panel.isAncestorOf(focus))
        )

    def _activate_tab_focus_step(self, step_name: str, widget: QWidget) -> None:
        if self.navigation_panel._open or self.navigation_panel.isVisible():
            self.navigation_panel.close_panel()

        # The menu button is only highlighted; Enter opens the menu.
        widget.setFocus(Qt.FocusReason.TabFocusReason)
        if step_name == "path-bar":
            try:
                widget.setCursorPosition(len(widget.text()))
            except AttributeError:
                pass

    def open_navigation_from_keyboard(self) -> None:
        """Enter on the highlighted menu button: open it and select its first item."""
        panel = self.navigation_panel
        panel.open_panel()

        def select_first() -> None:
            buttons = self._navigation_buttons()
            target = buttons[0] if buttons else panel.preferences_button
            target.setFocus(Qt.FocusReason.TabFocusReason)

        QTimer.singleShot(0, select_first)

    def _advance_tab_focus_cycle(self, backward: bool = False) -> bool:
        """Move focus one stop. Returns False if Qt's own order should be used."""
        # Inside the open menu, Tab walks its items; leaving either end closes
        # it and returns to the main cycle.
        if self._focus_in_navigation_panel():
            buttons = self._navigation_buttons()
            focus = QApplication.focusWidget()
            if buttons and focus in buttons:
                position = buttons.index(focus) + (-1 if backward else 1)
                if 0 <= position < len(buttons):
                    buttons[position].setFocus(Qt.FocusReason.TabFocusReason)
                    return True
                self.navigation_panel.close_panel()
                steps = self._tab_focus_steps()
                if not steps:
                    return False
                if not backward:
                    self._focus_nothing()
                    return True
                target = steps[-1]
                self._tab_focus_step = target[0]
                self._activate_tab_focus_step(*target)
                return True

        steps = self._tab_focus_steps()
        if not steps:
            return False
        focus = QApplication.focusWidget()
        index: int | None = None
        for position, (_name, widget) in enumerate(steps):
            if focus is not None and (focus is widget or widget.isAncestorOf(focus)):
                index = position
                break
        if index is None:
            index = len(steps) - 1 if backward else 0
            target = steps[index]
        elif (backward and index == 0) or (not backward and index == len(steps) - 1):
            # One stop past either end is "none": nothing is focused, so the
            # user can Tab off everything before the cycle starts over.
            self._focus_nothing()
            return True
        else:
            target = steps[index + (-1 if backward else 1)]
        self._tab_focus_step = target[0]
        self._activate_tab_focus_step(*target)
        return True

    def _focus_nothing(self) -> None:
        """Leave every control unfocused (the cycle's "none" stop)."""
        self._tab_focus_step = ""
        focus = QApplication.focusWidget()
        if focus is not None:
            focus.clearFocus()
        # Keep the key filter's own window active without a focused child.
        self.activateWindow()

    def focus_home_start(self) -> None:
        """Home opens with nothing focused: the "none" stop in the Tab list."""
        if self.pages.get("home") is None:
            return
        self._focus_nothing()

    # Seconds in which a second Escape press on Home confirms quitting.
    _ESCAPE_QUIT_WINDOW = 1.5

    def _key_event_belongs_to_dialog(self, watched) -> bool:
        """True when a key press is meant for a dialog or pop-up, not the main window.

        The application-wide filter sees every key press in the process. Dialogs,
        message boxes, file pickers and menus keep their own Escape and Tab
        behaviour; the application shortcuts only apply to the main window.
        """
        if (
            QApplication.activeModalWidget() is not None
            or QApplication.activePopupWidget() is not None
        ):
            return True
        # A real key press reaches the filter twice: first on the native window
        # (not a QWidget), then on the focused widget. The active window covers
        # the first sighting and the widget's own window covers the second.
        active = QApplication.activeWindow()
        if active is not None and active is not self and isinstance(active, QDialog):
            return True
        if isinstance(watched, QWidget):
            top_level = watched.window()
            return top_level is not self and isinstance(top_level, QDialog)
        return False

    def force_quit(self) -> None:
        """Stop whatever is running, remove partial files, and close the app.

        Unlike a normal close this does not depend on workers finishing: if a
        background thread does not stop in time, the process is ended anyway
        after the partial files have been removed.
        """
        if self._guard_quit_while_working("close"):
            return
        self._force_quit_requested = True
        self.close()

    def _work_in_progress(self) -> bool:
        """True while a download, recording or queue would be lost by quitting."""
        worker = self.download_worker
        return bool(
            (worker is not None and worker.isRunning())
            or getattr(self, "queue_run", None) is not None
        )

    def _guard_quit_while_working(self, action: str) -> bool:
        """Ask before quitting or restarting over unfinished downloads.

        Returns True when the request was held back for confirmation.
        """
        if self._quit_confirmed or not self._work_in_progress():
            return False
        if self._confirmation_active or self._confirmation_transitioning:
            return True
        self.show_application_confirmation(action)
        restarting = action == "restart"
        self.app_confirmation.configure_confirmation(
            "Restart while downloading?" if restarting else "Quit while downloading?",
            "A download is still running. Leaving now stops it and deletes the partial file.",
            confirm_text="Restart" if restarting else "Quit",
            cancel_text="Keep going",
        )
        return True

    def _quit_on_second_escape(self) -> None:
        """Quit on a second Escape press shortly after the first on Home."""
        now = time.monotonic()
        if now <= self._escape_quit_deadline:
            self._escape_quit_deadline = 0.0
            QToolTip.hideText()
            self.force_quit()
            return
        self._escape_quit_deadline = now + self._ESCAPE_QUIT_WINDOW
        hint = "Press Esc again to quit"
        duration_ms = int(self._ESCAPE_QUIT_WINDOW * 1000)
        home = self.pages.get("home")
        # The hint belongs in Home's existing message area. Only when that area
        # is not on screen (launch handoff) does a tooltip stand in for it.
        launch = getattr(self, "launch_screen", None)
        if launch is not None and launch.isVisible():
            # While the launch screen is up, the hint takes the place of its
            # flavor text for as long as the warning is live.
            launch.show_notice(hint, duration_ms)
        elif home is None or not home.show_transient_status(hint, duration_ms):  # type: ignore[attr-defined]
            QToolTip.showText(
                self.mapToGlobal(self.rect().center()), hint, self, QRect(), duration_ms
            )

    def eventFilter(self, watched, event) -> bool:
        if (
            event.type() in {QEvent.Type.KeyPress, QEvent.Type.KeyRelease}
            and not self._key_event_belongs_to_dialog(watched)
        ):
            try:
                key = event.key()
                is_alt = key == Qt.Key.Key_Alt
                is_tab = key in {Qt.Key.Key_Tab, Qt.Key.Key_Backtab}
            except AttributeError:
                key = None
                is_alt = False
                is_tab = False

            modifiers = (
                event.modifiers()
                if hasattr(event, "modifiers")
                else Qt.KeyboardModifier.NoModifier
            )

            if (
                event.type() == QEvent.Type.KeyPress
                and key != Qt.Key.Key_Escape
                and key not in {Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Meta}
            ):
                self._escape_quit_deadline = 0.0

            if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
                player_page = self.pages.get("player") if hasattr(self, "pages") else None
                plain_key = modifiers == Qt.KeyboardModifier.NoModifier
                # F11 remains the dedicated full-screen player toggle. Escape is
                # intentionally reserved for the application navigation contract
                # below so it always returns non-Home destinations directly Home.
                if (
                    plain_key
                    and key == Qt.Key.Key_F11
                    and player_page is not None
                    and player_page.fullscreen_open  # type: ignore[attr-defined]
                ):
                    player_page.exit_fullscreen()  # type: ignore[attr-defined]
                    return True
                if (
                    plain_key
                    and key == Qt.Key.Key_F11
                    and self._current_page_id == "player"
                    and player_page is not None
                ):
                    player_page.toggle_fullscreen()  # type: ignore[attr-defined]
                    return True

                # Shift+Escape is the one application-level restart command,
                # including while a child editor or player has focus. No
                # Control-based restart shortcut is reserved by Ghostblood. The
                # older developer chord remains only for minimize.
                shift_escape = (
                    key == Qt.Key.Key_Escape
                    and modifiers == Qt.KeyboardModifier.ShiftModifier
                )
                developer_chord = modifiers == (
                    Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.ShiftModifier
                )
                if developer_chord and key == Qt.Key.Key_Z:
                    self.showMinimized()
                    return True
                if shift_escape:
                    # Restart remains immediate; its future transition animation
                    # is tracked separately and must not reintroduce confirmation.
                    self.restart_application()
                    return True

                plain_escape = key == Qt.Key.Key_Escape and modifiers == Qt.KeyboardModifier.NoModifier
                if plain_escape and self._focus_in_navigation_panel():
                    # Escape first backs out of the open menu, onto its button.
                    self.navigation_panel.close_panel()
                    self.title_bar.menu_button.setFocus(Qt.FocusReason.TabFocusReason)
                    return True
                if plain_escape:
                    if (
                        self._confirmation_action == "profile-update"
                        and self._profile_update_phase in {"checking", "installing"}
                        and self._profile_update_active()
                    ):
                        return True
                    if self._current_page_id == "preview" and self.preview_page.fullscreen_open:  # type: ignore[attr-defined]
                        self.preview_page.exit_fullscreen()  # type: ignore[attr-defined]
                        return True
                    if (
                        self._current_page_id == "preview"
                        and self._snatch is not None
                        and not (self._confirmation_active or self._confirmation_transitioning)
                    ):
                        self._close_preview_page()
                        return True
                    if self._current_page_id != "home":
                        if (
                            player_page is not None
                            and player_page.fullscreen_open  # type: ignore[attr-defined]
                        ):
                            player_page.exit_fullscreen()  # type: ignore[attr-defined]
                        if self._confirmation_active or self._confirmation_transitioning:
                            self.hide_application_confirmation(on_finished=self.show_home)
                        else:
                            self.show_home()
                    elif self._confirmation_active or self._confirmation_transitioning:
                        self.hide_application_confirmation()
                    elif self.pages["home"].sign_in_active():  # type: ignore[attr-defined]
                        self.cancel_sign_in()
                    else:
                        # Home Escape quits on a second press within a short
                        # window. The first press only shows a hint, so one
                        # stray key cannot end a running session.
                        self._quit_on_second_escape()
                    return True
            disallowed = (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.ShiftModifier
                | Qt.KeyboardModifier.MetaModifier
            )
            plain_alt = is_alt and not (modifiers & disallowed)
            if (
                plain_alt
                and not event.isAutoRepeat()
                and self._current_page_id == "home"
            ):
                active = event.type() == QEvent.Type.KeyPress
                self.pages["home"].set_alt_preview(active)  # type: ignore[attr-defined]
                return True

            if is_tab and not (
                modifiers
                & (
                    Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.MetaModifier
                )
            ):
                backward = key == Qt.Key.Key_Backtab or bool(
                    modifiers & Qt.KeyboardModifier.ShiftModifier
                )
                launch = getattr(self, "launch_screen", None)
                if launch is not None and launch.isVisible():
                    if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
                        launch.advance_tab(backward)
                    return True
                # Home has its own context-aware cycle; every other page and
                # state keeps Qt's normal focus order.
                if self._tab_focus_steps() is not None or self._focus_in_navigation_panel():
                    if event.type() == QEvent.Type.KeyPress and not event.isAutoRepeat():
                        if not self._advance_tab_focus_cycle(backward):
                            return super().eventFilter(watched, event)
                    return True
        if (
            hasattr(self, "navigation_panel")
            and self.navigation_panel._open
            and event.type()
            in {
                QEvent.Type.MouseMove,
                QEvent.Type.Enter,
                QEvent.Type.Leave,
                QEvent.Type.HoverMove,
            }
        ):
            if self._navigation_contains(QCursor.pos()):
                self._cancel_navigation_close()
            else:
                self._schedule_navigation_close()
        if (
            hasattr(self, "navigation_panel")
            and self.navigation_panel._open
            and event.type() == QEvent.Type.MouseButtonPress
        ):
            if isinstance(watched, QMenu):
                return super().eventFilter(watched, event)
            try:
                global_pos = event.globalPosition().toPoint()
            except AttributeError:
                return super().eventFilter(watched, event)
            if not self._navigation_contains(global_pos):
                self.navigation_panel.close_panel()
        return super().eventFilter(watched, event)

    def unlock_mask(self) -> int:
        return self._unlock_mask

    def _effective_unlock_mask(self) -> int:
        mask = 0
        for bit in _FUNCTIONAL_SECRET_BITS:
            if self._unlock_mask & bit:
                mask |= bit
        return mask

    def feature_unlocked(self, bit: int) -> bool:
        value = int(bit)
        return value in _FUNCTIONAL_SECRET_BITS and bool(self._unlock_mask & value)

    def preview_unlocked(self) -> bool:
        """Preview is a core feature."""
        return True

    def preview_enabled(self) -> bool:
        return True

    def _sync_preview_availability(self) -> None:
        self.pages["home"].set_preview_unlocked(True)  # type: ignore[attr-defined]

    def _restored_unlock_mask(self) -> int:
        try:
            value = int(self.settings.value("secrets/unlock_mask", 0))
        except (TypeError, ValueError):
            value = 0
        return value & _ALL_PASSWORD_SLOTS

    @staticmethod
    def _password_slot(value: str) -> int | None:
        normalized = str(value or "").strip().casefold()
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        return _PASSWORD_HASH_TO_SLOT.get(digest)

    def _passcode_cooldown_active(self) -> bool:
        if self.feature_unlocked(COOLDOWN_UNLOCK_BIT):
            return False
        raw = str(self.settings.value("secrets/cooldown_until_utc", "") or "").strip()
        if not raw:
            return False
        try:
            until = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return False
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) < until.astimezone(timezone.utc)

    def _start_passcode_cooldown(self) -> None:
        if self.feature_unlocked(COOLDOWN_UNLOCK_BIT):
            self.settings.remove("secrets/cooldown_until_utc")
            self.settings.sync()
            return
        until = datetime.now(timezone.utc) + timedelta(
            seconds=_PASSCODE_COOLDOWN_SECONDS
        )
        self.settings.setValue("secrets/cooldown_until_utc", until.isoformat())
        self.settings.sync()

    _UPDATE_QUIT_WAIT_SECONDS = 60.0

    def _close_when_update_ends(self) -> None:
        """Poll (bounded) until the update workers have finished, then close."""
        if getattr(self, "_update_quit_timer", None) is not None:
            return
        deadline = time.monotonic() + self._UPDATE_QUIT_WAIT_SECONDS
        timer = QTimer(self)
        timer.setInterval(200)

        def check() -> None:
            if self._profile_update_active() and time.monotonic() < deadline:
                return
            timer.stop()
            self._update_quit_timer = None
            if self._profile_update_active():
                # Still not finished: close anyway, with the exit watchdog armed.
                self._workers_stuck_after_update = True
                self._force_quit_requested = True
            self.close()

        timer.timeout.connect(check)
        self._update_quit_timer = timer
        timer.start()

    def _tool_replacement_allowed(self) -> bool:
        """With Stricter Task Coordination on, a tool is replaced only while no
        other task holds the runtime. The updates themselves keep their own
        guards (GB-007) in both modes."""
        if not self._own("tool-replace-check", TOOL_REPLACE_SET):
            return False
        self._disown("tool-replace-check")
        return True

    def start_background_tool_refresh(self) -> bool:
        """GB-022: after a first install from the bundled yt-dlp, look for a newer
        one in the background once Home is showing. Never while something is
        downloading; while it runs, new downloads wait (GB-007 guard), so a tool
        is never replaced between a capability check and a worker starting.
        Skipped now means it is tried again at the next start."""
        from .runtime_tools import runtime_mutation_blocked

        if getattr(self, "_background_refresh_worker", None) is not None:
            return False
        if self._operation_active() or self._profile_update_active():
            return False
        if runtime_mutation_blocked(self.paths.app_data):
            return False
        worker = BundledRefreshWorker(self.paths.app_data, self.paths.profiles / "profiles.json", self)
        worker.finished_result.connect(self._background_refresh_finished)
        self._background_refresh_worker = worker
        worker.start()
        return True

    def start_background_app_update(self) -> bool:
        """Update on Startup: look for a newer Ghostblood and stage it for the next start."""
        if not self.settings.value("updates/auto_check", True, type=bool):
            return False
        if getattr(self, "_app_update_worker", None) is not None:
            return False
        worker = AppUpdateWorker(self.paths.app_data, self)
        worker.finished_result.connect(self._app_update_finished)
        self._app_update_worker = worker
        worker.start()
        return True

    def stop_background_app_update(self) -> None:
        worker = getattr(self, "_app_update_worker", None)
        if worker is not None and worker.isRunning():
            worker.stop()
            if not worker.wait(5000):
                # A stalled request can outlast the wait. Keep the thread object
                # alive outside the window so Qt never destroys a running thread.
                worker.setParent(None)
                _ORPHANED_UPDATE_WORKERS.append(worker)

    def check_for_app_update(self) -> bool:
        """Check for Updates in Preferences."""
        if getattr(self, "_manual_update_worker", None) is not None:
            return False
        self.pages["preferences"].set_app_update_state("checking")  # type: ignore[attr-defined]
        worker = ManualAppUpdateWorker(self.paths.app_data, self)
        worker.finished_result.connect(self._manual_app_update_finished)
        self._manual_update_worker = worker
        worker.start()
        return True

    def _manual_app_update_finished(self, outcome: str, version: str) -> None:
        worker = getattr(self, "_manual_update_worker", None)
        self._manual_update_worker = None
        if worker is not None:
            worker.wait(2000)
            if worker.error:
                self._append_message_log(f"Update check failed: {worker.error}")
        if outcome == "staged":
            self._append_message_log(f"Ghostblood {version} is ready to install.")
        self.pages["preferences"].set_app_update_state(outcome, version)  # type: ignore[attr-defined]

    def install_staged_app_update(self) -> None:
        """Restart to Update: swap in the staged version now and start it."""
        from . import app_update

        if self._work_in_progress():
            # Ask first; if the person confirms, the restart installs it.
            self.settings.setValue(app_update.INSTALL_NOW_KEY, True)
            self.settings.sync()
            self._guard_quit_while_working("restart")
            return
        self.settings.sync()
        try:
            version = app_update.apply_staged_update(self.paths.app_data)
        except Exception as exc:
            self._append_message_log(f"Update could not start: {exc}")
            version = None
        if not version:
            self.pages["preferences"].set_app_update_state("failed")  # type: ignore[attr-defined]
            return
        # The helper waits for this process to exit, swaps the folders and
        # opens the new version.
        self._quit_confirmed = True
        QApplication.quit()

    def _app_update_finished(self, version: str) -> None:
        worker = getattr(self, "_app_update_worker", None)
        self._app_update_worker = None
        if worker is not None:
            worker.wait(2000)
        if version:
            self._append_message_log(
                f"Ghostblood {version} is ready. It installs the next time Ghostblood starts."
            )

    def _background_refresh_finished(self, ready: object) -> None:
        worker = getattr(self, "_background_refresh_worker", None)
        self._background_refresh_worker = None
        if worker is not None:
            worker.wait(2000)
        if isinstance(ready, (set, tuple, list)):
            self.sync_ready_handlers(set(ready))

    def _profile_update_active(self) -> bool:
        background = getattr(self, "_background_refresh_worker", None)
        if background is not None and background.isRunning():
            return True
        return bool(
            (self._runtime_health_worker is not None and self._runtime_health_worker.isRunning())
            or (self._runtime_install_worker is not None and self._runtime_install_worker.isRunning())
            or (self._setup_retry_worker is not None and self._setup_retry_worker.isRunning())
            or (
                self._profile_update_check_worker is not None
                and self._profile_update_check_worker.isRunning()
            )
            or (
                self._profile_update_install_worker is not None
                and self._profile_update_install_worker.isRunning()
            )
        )

    def begin_password_entry(self) -> bool:
        if (
            self._operation_active()
            or self._profile_update_active()
            or self._passcode_cooldown_active()
        ):
            return False
        self.show_home()
        home = self.pages["home"]
        entered = home.enter_password_mode(self._unlock_mask)  # type: ignore[attr-defined]
        if not entered:
            return False
        self._tab_focus_step = None
        return True

    def _handle_password_timeout(self) -> None:
        home = self.pages["home"]
        if not home.is_password_mode():  # type: ignore[attr-defined]
            return
        self._start_passcode_cooldown()
        home.cancel_password_mode()  # type: ignore[attr-defined]
        self._tab_focus_step = None

    def _apply_developer_secret_state(self, unlocked: bool) -> None:
        self._unlock_mask = _ALL_PASSWORD_SLOTS if unlocked else 0
        self.settings.setValue("secrets/unlock_mask", self._unlock_mask)
        # Developer commands must remain immediately reversible. Do not leave
        # DEVoff trapped behind the ordinary failed-passcode cooldown.
        self.settings.remove("secrets/cooldown_until_utc")
        self.settings.sync()

        home = self.pages["home"]
        home.set_unlock_mask(self._unlock_mask)  # type: ignore[attr-defined]
        if not unlocked:
            home.set_music_player_visible(False)  # type: ignore[attr-defined]
        self.pages["preferences"].set_unlock_mask(self._effective_unlock_mask())  # type: ignore[attr-defined]
        self.navigation_panel.sync_password_action()
        self.navigation_panel.sync_unlock_actions()

        home.show_passcode_result(  # type: ignore[attr-defined]
            self._unlock_mask,
            accepted=True,
            already_entered=False,
            feature_label=(
                "all secrets unlocked." if unlocked else "all secrets locked."
            ),
            on_complete=self.navigation_panel.sync_unlock_actions,
        )
        self._tab_focus_step = None

    def _handle_password_submission(self, value: str) -> None:
        developer_command = str(value or "").strip()
        if developer_command.casefold() == _PROFILE_UPDATE_COMMAND:
            home = self.pages["home"]
            home.exit_password_mode()  # type: ignore[attr-defined]
            self._tab_focus_step = None
            QTimer.singleShot(320, self._begin_profile_update_check)
            return
        if developer_command == _DEV_ENABLE_COMMAND:
            self._apply_developer_secret_state(True)
            return
        if developer_command == _DEV_DISABLE_COMMAND:
            self._apply_developer_secret_state(False)
            return

        slot = self._password_slot(value)
        accepted = slot is not None
        newly_unlocked = False
        if accepted and slot is not None:
            updated = self._unlock_mask | (1 << slot)
            newly_unlocked = updated != self._unlock_mask
            if newly_unlocked:
                self._unlock_mask = updated
                self.settings.setValue("secrets/unlock_mask", self._unlock_mask)
                self.settings.sync()

        if self.feature_unlocked(COOLDOWN_UNLOCK_BIT):
            self.settings.remove("secrets/cooldown_until_utc")
            self.settings.sync()
        else:
            self._start_passcode_cooldown()
        home = self.pages["home"]
        home.set_unlock_mask(self._unlock_mask)  # type: ignore[attr-defined]
        self.pages["preferences"].set_unlock_mask(self._effective_unlock_mask())  # type: ignore[attr-defined]

        reveal_music = bool(newly_unlocked and slot == 0)
        if reveal_music:
            home.set_music_player_visible(False)  # type: ignore[attr-defined]

        self.navigation_panel.sync_password_action()
        self.navigation_panel.sync_unlock_actions()

        def complete() -> None:
            if reveal_music:
                home.reveal_music_player_animated()  # type: ignore[attr-defined]
            self.navigation_panel.sync_unlock_actions()

        home.show_passcode_result(  # type: ignore[attr-defined]
            self._unlock_mask,
            accepted=accepted,
            already_entered=bool(accepted and not newly_unlocked),
            feature_label=_PASSWORD_SLOT_LABELS.get(slot, "Secret") if accepted else "",
            on_complete=complete,
        )
        self._tab_focus_step = None

    def _reset_profile_update_flow(self) -> None:
        self._profile_update_snapshots = {}
        self._profile_update_order = []
        self._profile_update_index = 0
        self._profile_update_selections = {}
        self._profile_update_phase = ""

    def _show_profile_update_surface(self, configure) -> None:
        if not self._confirmation_active and not self._confirmation_transitioning:
            self.show_application_confirmation("profile-update")
        self._confirmation_action = "profile-update"
        configure()
        self.app_confirmation.apply_scale(self.scale_factor)
        self.app_confirmation.raise_()
        self.title_bar.raise_()

    def _show_profile_update_notice(self, heading: str, message: str) -> None:
        self._profile_update_phase = "notice"
        self._show_profile_update_surface(
            lambda: self.app_confirmation.configure_notice(heading, message)
        )

    def _runtime_recovery_blocks_update(self) -> bool:
        """RP-009: no new runtime change while an earlier update is not fully recovered."""
        from .runtime_tools import runtime_mutation_blocked

        if not runtime_mutation_blocked(self.paths.app_data):
            return False
        self._show_profile_update_notice(
            "Update unavailable",
            "An earlier tool update did not finish cleanly and its recovery files are still "
            "there. Restart Ghostblood; if this stays, the recovery folder in Ghostblood's "
            "app data needs a look before tools can be updated.",
        )
        return True

    def _begin_profile_update_check(self) -> None:
        if self._runtime_recovery_blocks_update():
            return
        if self._operation_active() or not self._tool_replacement_allowed():
            self._show_profile_update_notice(
                "Profile update unavailable",
                "Finish the active media operation before checking profile updates.",
            )
            return
        if self._profile_update_active():
            return

        self._reset_profile_update_flow()
        self._profile_update_phase = "runtime-checking"
        self._show_profile_update_surface(
            lambda: self.app_confirmation.configure_status(
                "Checking Ghostblood sandbox",
                "Verifying Ghostblood's private Deno, FFmpeg, and FFprobe runtime...",
            )
        )
        worker = RuntimeHealthWorker(self.paths.app_data, self)
        worker.completed.connect(self._runtime_health_completed)
        self._runtime_health_worker = worker
        worker.start()

    def _runtime_health_completed(self, missing: object) -> None:
        worker = self._runtime_health_worker
        self._runtime_health_worker = None
        if worker is not None:
            worker.deleteLater()
        values = tuple(str(item) for item in (missing if isinstance(missing, (tuple, list)) else ()))
        if values:
            self._profile_update_phase = "runtime-confirm"
            names = ", ".join(values)
            self._show_profile_update_surface(
                lambda: self.app_confirmation.configure_confirmation(
                    "Complete Ghostblood sandbox?",
                    f"Required private runtime components are missing, invalid, or incompatible: {names}. Repair them before checking profiles.",
                    confirm_text="Repair",
                    cancel_text="Cancel",
                )
            )
            return
        self._start_profile_channel_check()

    def offer_setup_retry(self, result: TolerantSetupResult) -> None:
        """Tell the user which first-run tools are missing; Retry or Continue.

        Home is already usable. Continue simply dismisses the notice.
        """
        failures = tuple(getattr(result, "failures", ()) or ())
        if not failures or self._profile_update_active() or self._operation_active():
            return
        self._setup_missing = tuple(item.component for item in failures)
        self._reset_profile_update_flow()
        self._profile_update_phase = "setup-offer"
        core_ready = bool(getattr(result, "core_ready", False))
        heading = "Optional tools available" if core_ready else "Downloads are not ready"
        self._show_profile_update_surface(
            lambda: self.app_confirmation.configure_confirmation(
                heading,
                result.notice(),
                confirm_text="Install" if core_ready else "Retry",
                cancel_text="Not now" if core_ready else "Continue",
            )
        )

    def _refresh_tool_status(self) -> None:
        worker = getattr(self, "_tool_status_worker", None)
        if worker is not None and worker.isRunning():
            return
        worker = ToolStatusWorker(self)
        worker.completed.connect(
            lambda rows: self.pages["preferences"].set_tool_status(rows)  # type: ignore[attr-defined]
        )
        worker.finished.connect(worker.deleteLater)
        self._tool_status_worker = worker
        worker.start()

    def _install_single_tool(self, key: str) -> None:
        if self._runtime_recovery_blocks_update():
            return
        if self._operation_active() or self._profile_update_active() or not self._tool_replacement_allowed():
            self._show_profile_update_notice(
                "Install unavailable",
                "Finish the active operation before installing a tool.",
            )
            return
        self._setup_missing = (key,)
        self._start_setup_retry()

    def _start_setup_retry(self) -> None:
        if self._setup_retry_worker is not None and self._setup_retry_worker.isRunning():
            return
        self._profile_update_phase = "setup-installing"
        self._show_profile_update_surface(
            lambda: self.app_confirmation.configure_progress(
                "Installing tools",
                "Preparing downloads...",
                None,
            )
        )
        worker = SetupRetryWorker(
            self.paths.app_data,
            self.paths.profiles / "profiles.json",
            self._setup_missing,
            self,
        )
        worker.progress.connect(self._setup_retry_progress)
        worker.completed.connect(self._setup_retry_completed)
        self._setup_retry_worker = worker
        worker.start()

    def _setup_retry_progress(self, progress: object) -> None:
        message = str(getattr(progress, "message", "") or "Installing tools...")
        percent = getattr(progress, "percent", None)
        self.app_confirmation.set_progress_status(message, percent)
        self.app_confirmation.raise_()
        self.title_bar.raise_()

    def _setup_retry_completed(self, result: object) -> None:
        worker = self._setup_retry_worker
        self._setup_retry_worker = None
        if worker is not None:
            worker.deleteLater()
        configure_sandbox_runtime(self.paths.app_data)
        ready = getattr(result, "ready_handlers", ())
        self.sync_ready_handlers(ready)
        self._refresh_tool_status()
        failures = tuple(getattr(result, "failures", ()) or ())
        self._setup_missing = tuple(item.component for item in failures)
        if failures:
            self._show_profile_update_notice("Some tools are still missing", result.notice())
        else:
            self._show_profile_update_notice(
                "Tools installed", "Every Ghostblood tool is installed."
            )

    def _start_runtime_repair(self) -> None:
        if self._runtime_install_worker is not None and self._runtime_install_worker.isRunning():
            return
        self._profile_update_phase = "runtime-installing"
        self._show_profile_update_surface(
            lambda: self.app_confirmation.configure_progress(
                "Repairing Ghostblood sandbox",
                "Preparing private runtime downloads...",
                None,
            )
        )
        worker = RuntimeInstallWorker(self.paths.app_data, self)
        worker.progress.connect(self._runtime_install_progress)
        worker.completed.connect(self._runtime_install_completed)
        self._runtime_install_worker = worker
        worker.start()

    def _runtime_install_progress(self, progress: object) -> None:
        if not isinstance(progress, RuntimeInstallProgress):
            return
        component = progress.component or "runtime"
        if progress.stage == "downloading":
            if progress.overall_total_bytes > 0:
                message = (
                    f"Downloading {component}... "
                    f"{self._profile_update_size_text(progress.overall_downloaded_bytes)} of "
                    f"{self._profile_update_size_text(progress.overall_total_bytes)}"
                )
            elif progress.total_bytes > 0:
                message = (
                    f"Downloading {component}... "
                    f"{self._profile_update_size_text(progress.downloaded_bytes)} of "
                    f"{self._profile_update_size_text(progress.total_bytes)}"
                )
            else:
                message = f"Downloading {component}... waiting for a reported file size."
        else:
            message = f"Verifying {component}..."
        self.app_confirmation.set_progress_status(message, progress.percent)
        self.app_confirmation.raise_()
        self.title_bar.raise_()

    def _runtime_install_completed(self, result: object) -> None:
        worker = self._runtime_install_worker
        self._runtime_install_worker = None
        if worker is not None:
            worker.deleteLater()
        configure_sandbox_runtime(self.paths.app_data)
        if not isinstance(result, RuntimeInstallResult) or not result.success:
            message = getattr(result, "message", "The private runtime could not be repaired.")
            self._show_profile_update_notice("Sandbox repair failed", str(message))
            return
        self._start_profile_channel_check()

    def _start_profile_channel_check(self) -> None:
        if self._profile_update_check_worker is not None and self._profile_update_check_worker.isRunning():
            return
        self._profile_update_phase = "checking"
        self._show_profile_update_surface(
            lambda: self.app_confirmation.configure_status(
                "Checking profile updates",
                "Checking yt-dlp and gallery-dl release channels...",
            )
        )
        worker = ProfileUpdateCheckWorker(self.paths.app_data, self)
        worker.completed.connect(self._profile_update_check_completed)
        worker.failed.connect(self._profile_update_check_failed)
        self._profile_update_check_worker = worker
        worker.start()

    def _profile_update_check_failed(self, message: str) -> None:
        worker = self._profile_update_check_worker
        self._profile_update_check_worker = None
        if worker is not None:
            worker.deleteLater()
        self._show_profile_update_notice(
            "Profile update check failed",
            str(message or "The release services could not be reached."),
        )

    def _profile_update_check_completed(self, snapshots: object) -> None:
        worker = self._profile_update_check_worker
        self._profile_update_check_worker = None
        if worker is not None:
            worker.deleteLater()

        values = tuple(
            item for item in (snapshots if isinstance(snapshots, (tuple, list)) else ())
            if isinstance(item, ProfileUpdateSnapshot)
        )
        self._profile_update_snapshots = {item.handler: item for item in values}
        self._profile_update_order = [item.handler for item in values if item.releases]
        self._profile_update_index = 0
        self._profile_update_selections = {}

        if not self._profile_update_order:
            errors = [error for item in values for error in item.errors]
            self._show_profile_update_notice(
                "No profile channels available",
                " ".join(errors) if errors else "No profile release channels could be checked.",
            )
            return
        self._show_next_profile_update_choice()

    @staticmethod
    def _profile_current_description(snapshot: ProfileUpdateSnapshot) -> str:
        current = snapshot.current
        description = f"{current.channel_label} {current.version}".strip()
        if not current.compatible and current.minimum_version:
            description += f" (requires {current.minimum_version}+)"
        return description

    @staticmethod
    def _profile_release_is_current(
        snapshot: ProfileUpdateSnapshot, release: ProfileRelease
    ) -> bool:
        current = snapshot.current
        if not current.compatible:
            return False
        if current.channel != release.channel:
            return False
        if current.release_tag and current.release_tag == release.tag:
            return True
        return bool(
            current.version != "unknown"
            and current.version.lstrip("v") == release.version.lstrip("v")
        )

    def _show_next_profile_update_choice(self) -> None:
        while self._profile_update_index < len(self._profile_update_order):
            handler = self._profile_update_order[self._profile_update_index]
            snapshot = self._profile_update_snapshots.get(handler)
            if snapshot is None or not snapshot.releases:
                self._profile_update_index += 1
                continue

            current = self._profile_current_description(snapshot)
            newest = " | ".join(
                f"{release.channel_label}: {release.version}"
                for release in snapshot.releases
            )
            message = f"Current: {current}. Newest: {newest}."
            if snapshot.errors:
                message += " Some channels could not be checked."

            choices: list[tuple[str, str, bool]] = []
            for release in snapshot.releases:
                is_current = self._profile_release_is_current(snapshot, release)
                same_channel = snapshot.current.channel == release.channel
                label = release.channel_label
                if is_current:
                    label = f"{label} (Current)"
                elif same_channel:
                    label = f"{label} Update"
                choices.append((f"channel:{handler}:{release.channel}", label, not is_current))
            choices.append((f"skip:{handler}", "Skip", True))
            self._profile_update_phase = "choosing"
            self._show_profile_update_surface(
                lambda h=handler, m=message, c=choices: self.app_confirmation.configure_choices(
                    f"Choose {h} channel", m, c
                )
            )
            return

        self._show_profile_update_confirmation()

    def _show_profile_update_confirmation(self) -> None:
        if not self._profile_update_selections:
            self._show_profile_update_notice(
                "Profiles are current",
                "No profile update or channel change was selected.",
            )
            return
        summary = "; ".join(
            f"{handler}: {release.channel_label} {release.version}"
            for handler, release in self._profile_update_selections.items()
        )
        self._profile_update_phase = "confirm"
        self._show_profile_update_surface(
            lambda: self.app_confirmation.configure_confirmation(
                "Update selected profiles?",
                summary,
                confirm_text="Update",
                cancel_text="Cancel",
            )
        )

    def _profile_update_action_selected(self, choice: str) -> None:
        selected = str(choice or "").strip()
        if self._profile_update_phase == "notice":
            self.hide_application_confirmation(on_finished=self._reset_profile_update_flow)
            return
        if self._profile_update_phase in {
            "runtime-checking",
            "runtime-installing",
            "setup-installing",
            "checking",
            "installing",
        }:
            return
        if selected == "cancel":
            if self._profile_update_phase == "setup-offer":
                # "Not now": do not offer the optional tools again for a week.
                try:
                    self.settings.setValue(
                        "setup/optional_snooze_until", int(time.time()) + 7 * 86400
                    )
                except Exception:
                    pass
            self.hide_application_confirmation(on_finished=self._reset_profile_update_flow)
            return

        if self._profile_update_phase == "runtime-confirm" and selected == "confirm":
            self._start_runtime_repair()
            return

        if self._profile_update_phase == "setup-offer" and selected == "confirm":
            self._start_setup_retry()
            return

        if self._profile_update_phase == "choosing":
            if selected.startswith("channel:"):
                _prefix, handler, channel = selected.split(":", 2)
                snapshot = self._profile_update_snapshots.get(handler)
                release = snapshot.release_for(channel) if snapshot is not None else None
                if release is not None:
                    is_current = self._profile_release_is_current(snapshot, release)
                    if not is_current:
                        self._profile_update_selections[handler] = release
            elif selected.startswith("skip:"):
                handler = selected.partition(":")[2]
                self._profile_update_selections.pop(handler, None)
            else:
                return
            self._profile_update_index += 1
            self._show_next_profile_update_choice()
            return

        if self._profile_update_phase == "confirm" and selected == "confirm":
            self._start_profile_update_install()

    def _start_profile_update_install(self) -> None:
        releases = tuple(
            self._profile_update_selections[handler]
            for handler in self._profile_update_order
            if handler in self._profile_update_selections
        )
        if not releases:
            self._show_profile_update_confirmation()
            return
        self._profile_update_phase = "installing"
        summary = ", ".join(
            f"{item.handler} {item.channel_label}" for item in releases
        )
        self._show_profile_update_surface(
            lambda: self.app_confirmation.configure_progress(
                "Updating profiles",
                f"Preparing {summary}...",
                None,
            )
        )
        worker = ProfileUpdateInstallWorker(self.paths.app_data, releases, self)
        worker.progress.connect(self._profile_update_install_progress)
        worker.completed.connect(self._profile_update_install_completed)
        self._profile_update_install_worker = worker
        worker.start()

    @staticmethod
    def _profile_update_size_text(byte_count: int) -> str:
        amount = float(max(0, int(byte_count)))
        for unit in ("B", "KB", "MB", "GB"):
            if amount < 1024.0 or unit == "GB":
                return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
            amount /= 1024.0
        return f"{amount:.1f} GB"

    def _profile_update_install_progress(self, progress: object) -> None:
        if not isinstance(progress, ProfileInstallProgress):
            return
        label = f"{progress.handler} {progress.channel_label}"
        stage = progress.stage.strip().lower()
        if stage == "downloading":
            if progress.overall_total_bytes > 0:
                message = (
                    f"Downloading {label}... "
                    f"{self._profile_update_size_text(progress.overall_downloaded_bytes)} of "
                    f"{self._profile_update_size_text(progress.overall_total_bytes)}"
                )
            elif progress.total_bytes > 0:
                message = (
                    f"Downloading {label}... "
                    f"{self._profile_update_size_text(progress.downloaded_bytes)} of "
                    f"{self._profile_update_size_text(progress.total_bytes)}"
                )
            else:
                message = f"Downloading {label}... waiting for a reported file size."
        elif stage == "verifying":
            message = f"Verifying {label}..."
        else:
            message = f"Activating {label}..."
        self.app_confirmation.set_progress_status(message, progress.percent)
        self.app_confirmation.raise_()
        self.title_bar.raise_()

    def _profile_update_install_completed(self, results: object) -> None:
        worker = self._profile_update_install_worker
        self._profile_update_install_worker = None
        if worker is not None:
            worker.deleteLater()
        configure_sandbox_runtime(self.paths.app_data)

        values = tuple(results if isinstance(results, (tuple, list)) else ())
        successes = [item for item in values if getattr(item, "success", False)]
        failures = [item for item in values if not getattr(item, "success", False)]
        # The worker commits executable activation and the profile registry in
        # the same durable transaction. Do not mutate the registry again here.
        if failures:
            success_text = "; ".join(getattr(item, "message", "") for item in successes)
            failure_text = "; ".join(
                f"{getattr(item, 'handler', 'profile')}: {getattr(item, 'message', 'update failed')}"
                for item in failures
            )
            message = "; ".join(part for part in (success_text, failure_text) if part)
            self._show_profile_update_notice("Profile update incomplete", message)
            return
        message = "; ".join(getattr(item, "message", "") for item in successes)
        self._show_profile_update_notice(
            "Profiles updated",
            message or "The selected profiles were updated successfully.",
        )

    def completed_history_records(self) -> list[dict]:
        history_file = self.paths.history / "download-history.json"
        try:
            data = json.loads(history_file.read_text(encoding="utf-8"))
            completed = data.get("completed", []) if isinstance(data, dict) else []
        except (OSError, json.JSONDecodeError):
            completed = []
        if not isinstance(completed, list):
            return []
        return list(reversed(completed))

    def refresh_recent_menu(self) -> None:
        if hasattr(self, "navigation_panel"):
            self.navigation_panel.refresh_recent()

    def _append_message_log(self, message: str) -> None:
        cleaned = redact_text(" ".join(str(message or "").split()).strip())
        if not cleaned:
            return
        try:
            log_file = self.message_log_file
            log_file.parent.mkdir(parents=True, exist_ok=True)
            try:
                if log_file.stat().st_size > MAX_LOG_BYTES:
                    log_file.replace(log_file.with_name("message-log.1.txt"))
            except FileNotFoundError:
                pass
            stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
            with log_file.open("a", encoding="utf-8") as handle:
                handle.write(f"[{stamp}] {cleaned}\n")
        except OSError:
            pass

    def open_message_log(self) -> None:
        try:
            self.message_log_file.parent.mkdir(parents=True, exist_ok=True)
            self.message_log_file.touch(exist_ok=True)
        except OSError as exc:
            QMessageBox.warning(self, "Message Log", f"{APP_NAME} could not open the message log.\n\n{exc}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.message_log_file)))

    def _post_download_failure(self, detail: str) -> None:
        self._append_message_log(detail)
        self.pages["home"].post_message("Download failed")  # type: ignore[attr-defined]

    def show_page(self, page_id: str, remember: bool = False) -> None:
        requested_page = page_id
        preferences = self.pages.get("preferences")
        if (
            self._current_page_id == "preferences"
            and requested_page not in {"preferences", "downloads"}
            and preferences is not None
        ):
            preferences.commit_edit_session()  # type: ignore[attr-defined]
        # Every destination preserves the approved Reliquary window silhouette.
        self._set_page_base_height(WINDOW.base_height)
        if page_id == "preferences" and preferences is not None:
            preferences.begin_edit_session()  # type: ignore[attr-defined]
            preferences.show_section("general")  # type: ignore[attr-defined]
        if page_id == "downloads" and preferences is not None:
            preferences.show_section("downloads")  # type: ignore[attr-defined]
            page_id = "preferences"
        elif page_id == "guide" and preferences is not None:
            preferences.show_section("info")  # type: ignore[attr-defined]
            preferences.show_guide_info_panel("whats_new")  # type: ignore[attr-defined]
            page_id = "preferences"

        if page_id not in self.pages:
            return
        if self._current_page_id == "home" and page_id != "home":
            self.pages["home"].cancel_password_mode()  # type: ignore[attr-defined]
        if hasattr(self, "navigation_panel") and (self.navigation_panel._open or self.navigation_panel.isVisible()):
            self.navigation_panel.close_panel()
        if self._current_page_id == "player" and page_id != "player":
            player_page = self.pages["player"]
            if not player_page.is_detached():  # type: ignore[attr-defined]
                player_page.unload()  # type: ignore[attr-defined]
        if self._current_page_id == "preview" and page_id != "preview":
            self.preview_page.close_page()  # type: ignore[attr-defined]
            if self._snatch is not None:
                self._decline_snatch(navigate=False)
        if remember:
            self._previous_page_id = self._current_page_id
        self._current_page_id = page_id
        rail = getattr(self, "sigil_rail", None)
        if rail is not None:
            rail.set_page_active(page_id == "home")
        self._sync_body_background_for_page(page_id)
        if requested_page in {"preferences", "downloads", "guide"}:
            self._navigation_selection = requested_page
        elif page_id == "home":
            self._navigation_selection = ""
        page = self.pages[page_id]
        if requested_page == "downloads":
            preferences.refresh_history()  # type: ignore[attr-defined]
        self.page_stack.setCurrentWidget(page)
        if id(page) in self._pages_needing_layout:
            self._layout_page(page)
        if page_id == "preview":
            self.preview_page.open_page()  # type: ignore[attr-defined]
        if hasattr(self, "navigation_panel"):
            self.navigation_panel.sync_unlock_actions()
        if page_id == "home" and self.isVisible():
            QTimer.singleShot(0, self.focus_home_start)

    def show_home(self) -> None:
        self.show_page("home")

    def toggle_home_media_player(self) -> None:
        if not self.feature_unlocked(MUSIC_UNLOCK_BIT):
            return
        self.show_home()
        home = self.pages.get("home")
        if home is None:
            return
        visible = home.toggle_music_player_visibility()  # type: ignore[attr-defined]
        self._navigation_selection = "media-player" if visible else ""
        self.navigation_panel.sync_unlock_actions()
        self._tab_focus_step = None

    def show_previous_page(self) -> None:
        target = self._previous_page_id if self._previous_page_id in self.pages else "home"
        self.show_page(target)







    def _show_music_error(self, message: str) -> None:
        QMessageBox.warning(self, "OST Player", message)


    def _minimum_window_size(self) -> tuple[int, int]:
        """Smallest window size: the size every page was designed for."""
        return (WINDOW.base_width, max(WINDOW.base_height, self._page_base_height))

    def _set_page_base_height(self, base_height: int) -> None:
        """Raise the minimum height for a taller utility page."""
        base_height = max(WINDOW.base_height, int(base_height))
        if base_height == self._page_base_height:
            return
        self._page_base_height = base_height
        self._update_size_limits()
        if self.height() < base_height:
            self.resize(self.width(), base_height)
        self._keep_window_on_screen()

    def _update_size_limits(self) -> None:
        self.setMinimumSize(*self._minimum_window_size())
        self.setMaximumSize(16_777_215, 16_777_215)

    def main_gui_width(self) -> int:
        return max(1, self.frame.width())

    # -- edge resizing ---------------------------------------------------------
    _RESIZE_CORNER = 16

    def fills_screen(self) -> bool:
        """Maximized, or reported as full screen.

        Windows reports a frameless window that covers the whole monitor as
        full screen, which is what a maximized Ghostblood is when the taskbar
        is set to hide. Both are treated as maximized."""
        return bool(
            self.windowState()
            & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen)
        )

    def _window_border(self) -> int:
        """Transparent margin around the frame; it is the resize grip."""
        if self.fills_screen():
            return 0
        return WINDOW.resize_border

    def _resize_allowed(self) -> bool:
        if self.fills_screen() or self.isMinimized():
            return False
        launch = getattr(self, "launch_screen", None)
        try:
            if launch is not None and launch.isVisible():
                return False
        except RuntimeError:
            pass
        return True

    def resize_edges_at(self, pos: QPoint) -> Qt.Edge:
        """Which window edges a point in window coordinates grabs, if any."""
        edges = Qt.Edge(0)
        if not self._resize_allowed():
            return edges
        border = self._window_border()
        if border <= 0:
            return edges
        x, y, w, h = pos.x(), pos.y(), self.width(), self.height()
        if x < 0 or y < 0 or x >= w or y >= h:
            return edges
        inside = QRect(border, border, w - border * 2, h - border * 2)
        if inside.contains(pos):
            return edges
        corner = self._RESIZE_CORNER
        if x < corner:
            edges |= Qt.Edge.LeftEdge
        elif x >= w - corner:
            edges |= Qt.Edge.RightEdge
        if y < corner:
            edges |= Qt.Edge.TopEdge
        elif y >= h - corner:
            edges |= Qt.Edge.BottomEdge
        if edges == Qt.Edge(0):
            # On a straight edge away from the corners.
            if x < border:
                edges = Qt.Edge.LeftEdge
            elif x >= w - border:
                edges = Qt.Edge.RightEdge
            elif y < border:
                edges = Qt.Edge.TopEdge
            else:
                edges = Qt.Edge.BottomEdge
        return edges

    @staticmethod
    def _cursor_for_edges(edges: Qt.Edge) -> Qt.CursorShape | None:
        left = bool(edges & Qt.Edge.LeftEdge)
        right = bool(edges & Qt.Edge.RightEdge)
        top = bool(edges & Qt.Edge.TopEdge)
        bottom = bool(edges & Qt.Edge.BottomEdge)
        if (left and top) or (right and bottom):
            return Qt.CursorShape.SizeFDiagCursor
        if (right and top) or (left and bottom):
            return Qt.CursorShape.SizeBDiagCursor
        if left or right:
            return Qt.CursorShape.SizeHorCursor
        if top or bottom:
            return Qt.CursorShape.SizeVerCursor
        return None

    def _update_resize_cursor(self, pos: QPoint) -> None:
        shape = self._cursor_for_edges(self.resize_edges_at(pos))
        if shape is None:
            self.unsetCursor()
        else:
            self.setCursor(shape)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            edges = self.resize_edges_at(event.position().toPoint())
            if edges != Qt.Edge(0):
                handle = self.windowHandle()
                if handle is not None and handle.startSystemResize(edges):
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if not event.buttons():
            self._update_resize_cursor(event.position().toPoint())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self.unsetCursor()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        # The outer margin is almost fully transparent, but not completely:
        # on Windows a pixel with zero alpha lets clicks fall through to
        # whatever is behind the window, which would make the edge ungrabbable.
        border = self._window_border()
        if border > 0:
            painter = QPainter(self)
            outer = QPainterPath()
            outer.addRect(QRectF(self.rect()))
            inner = QPainterPath()
            inner.addRect(QRectF(self.rect().adjusted(border, border, -border, -border)))
            painter.fillPath(outer.subtracted(inner), QColor(0, 0, 0, 1))
            painter.end()
        super().paintEvent(event)

    def _preview_preferences(self) -> dict[str, bool]:
        # Fixed behaviour: playback ends when Preview closes and does not
        # resume on reopening.
        return {"stop_on_close": True, "resume_on_open": False}

    def _sync_preview_preferences(self) -> None:
        shared = self._preview_preferences()
        self.preview_page.set_preferences(
            stop_on_close=shared["stop_on_close"],
            resume_on_open=shared["resume_on_open"],
            # Preview streams over the same connection, so it never keeps
            # playing while a download runs.
            continue_during_download=False,
            quality=str(self.settings.value("downloads/default_quality", "Highest")),
        )

    def toggle_preview_page(self) -> None:
        if self._current_page_id == "preview":
            self._close_preview_page()
        else:
            self.open_preview_page()


    def open_preview_page(self) -> None:
        if not self.preview_unlocked():
            return
        self._sync_preview_preferences()
        if self._current_page_id != "preview":
            self.show_page("preview", remember=True)

    def preview_from_home(self) -> None:
        self.open_preview_page()
        if self._current_page_id != "preview":
            return
        home = self.pages["home"]
        home.set_alt_preview(False)  # type: ignore[attr-defined]
        urls = home.download_urls()  # type: ignore[attr-defined]
        entries = [(url, url) for url in urls]
        self._begin_preview_session(
            entries,
            self._default_download_quality(),
            "home",
            home.media_mode(),  # type: ignore[attr-defined]
        )

    def _stop_preview_stream(self) -> None:
        proxy = self.preview_stream_proxy
        self.preview_stream_proxy = None
        if proxy is not None:
            proxy.stop()

    def _cancel_preview_worker(self, *, wait: bool = False) -> None:
        self._preview_token += 1
        worker = self.preview_worker
        if worker is not None and worker.isRunning():
            worker.cancel()
            if wait:
                worker.wait(2500)

    def _log_preview_diagnostic(self, message: str) -> None:
        proxy = getattr(self, "preview_stream_proxy", None)
        tail = proxy.ffmpeg_tail() if proxy is not None else ""
        suffix = f" ffmpeg: {tail}" if tail else ""
        self._append_message_log(f"Preview: {message}.{suffix}")

    def _close_preview_page(self) -> None:
        """Back: leave Preview and drop any per-video quality changes."""
        if self._snatch is not None:
            self.preview_page.close_page()  # type: ignore[attr-defined]
            self._decline_snatch()
            return
        self._cancel_preview_worker()
        self._preview_overrides = {}
        self.preview_page.close_page()  # type: ignore[attr-defined]
        if self._current_page_id == "preview":
            self.show_previous_page()

    def _download_from_preview(self) -> None:
        """Download in Preview confirms (or starts) the whole queue from Home."""
        if self._snatch is not None:
            page = self.preview_page
            self._finish_snatch(page.download_all, page.current_index)  # type: ignore[attr-defined]
            return
        names = []
        for title, url in self._preview_items:
            level = self._preview_overrides.get(url)
            if level:
                names.append(f"{title or url}: {level}")
        if names:
            answer = QMessageBox.question(
                self,
                "Confirm Quality Changes",
                "These videos will download at a different quality than the queue:\n\n"
                + "\n".join(names)
                + "\n\nContinue with the download?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Yes,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._cancel_preview_worker(wait=True)
        page = self.preview_page
        if not page._continue_during_download:  # type: ignore[attr-defined]
            self._stop_preview_stream()
            page.clear_media()  # type: ignore[attr-defined]
        self.show_home()
        home = self.pages["home"]
        if home.download_step_active():  # type: ignore[attr-defined]
            page.before_download()  # type: ignore[attr-defined]
            home.download_step_bar.confirm()  # type: ignore[attr-defined]
        else:
            self.start_download()

    def preview_from_download_step(self, quality: str) -> None:
        """Preview the queue being set up, starting at the quality chosen in the step."""
        if not self.preview_enabled():
            return
        self.open_preview_page()
        if self._current_page_id != "preview":
            return
        if self._pending_queue_items:
            entries = [
                (item.title or item.url, item.source_url or item.url)
                for item in self._pending_queue_items
            ]
        else:
            entries = [(url, url) for url in self.pages["home"].download_urls()]  # type: ignore[attr-defined]
        self._begin_preview_session(
            entries,
            quality or self._default_download_quality(),
            "step",
            self._pending_download_mode,
        )

    def _begin_preview_session(
        self,
        entries: list[tuple[str, str]],
        quality: str,
        context: str,
        media_mode: str,
    ) -> None:
        self._cancel_preview_worker()
        self._stop_preview_stream()
        page = self.preview_page
        page.clear_media()  # type: ignore[attr-defined]
        page.set_snatch_mode(False)  # type: ignore[attr-defined]
        self._preview_items = list(entries)
        self._preview_index = 0
        self._preview_queue_quality = quality
        self._preview_context = context
        self._preview_media_mode = media_mode
        self._preview_overrides = {}
        page.set_queue([title for title, _url in entries], 0, quality)  # type: ignore[attr-defined]
        if not entries:
            page.set_error("Paste a complete media URL first.")  # type: ignore[attr-defined]
            return
        if not all(self._preview_url_ok(url) for _title, url in entries):
            page.set_error("Paste a complete media URL first.")  # type: ignore[attr-defined]
            return
        self._prepare_preview_item(0, quality)

    @staticmethod
    def _preview_url_ok(url: str) -> bool:
        return is_probable_url(url)

    def prepare_preview(self, quality: str | None = None) -> None:
        """Resolve the current Preview item again (play pressed with nothing loaded)."""
        if not self._preview_items:
            return
        self._prepare_preview_item(
            self._preview_index, quality or self._preview_queue_quality
        )

    def _prepare_preview_item(
        self, index: int, quality: str | None = None, start_ms: int = 0
    ) -> None:
        if not 0 <= index < len(self._preview_items):
            return
        if self._profile_update_active():
            self.preview_page.set_loading(  # type: ignore[attr-defined]
                False, "Ghostblood is checking or updating its tools. Try again when that finishes."
            )
            return
        self._cancel_preview_worker()
        self._stop_preview_stream()
        self._preview_index = index
        self._preview_start_ms = max(0, int(start_ms))
        page = self.preview_page
        page.clear_media()  # type: ignore[attr-defined]
        page.set_loading(True, "Resolving original source")  # type: ignore[attr-defined]
        _title, url = self._preview_items[index]
        self._launch_preview_resolver(url, quality or self._preview_queue_quality)

    def _launch_preview_resolver(self, url: str, quality: str, source=None) -> None:
        """Start Preview's resolver; with ``source``, play that found file as is."""
        page = self.preview_page
        token = self._preview_token
        resolver = PreviewResolver(
            self.profile_store,
            url,
            self._preview_media_mode,
            quality,
            self,
            session_store=self.site_session_store,
            source=source,
        )
        resolver.status_changed.connect(page.set_progress_text)  # type: ignore[attr-defined]
        resolver.resolved.connect(lambda res, t=token: self._preview_resolved(res, t))
        resolver.failed.connect(lambda msg, t=token: self._preview_failed(msg, t))
        resolver.finished.connect(lambda current=resolver: self._preview_resolver_finished(current))
        resolver.finished.connect(resolver.deleteLater)
        owner = f"preview-{id(resolver)}"
        if not self._own(owner, PREVIEW_SET):
            resolver.deleteLater()
            page.set_progress_text(  # type: ignore[attr-defined]
                "Another task is using what Preview needs (Stricter Task Coordination is on)."
            )
            return
        resolver.finished.connect(lambda owner=owner: self._disown(owner))
        self.preview_worker = resolver
        resolver.start()

    def _preview_item_requested(self, index: int) -> None:
        if not 0 <= index < len(self._preview_items):
            return
        # Every video opens at the queue-wide quality; its own change stays
        # remembered for the download.
        self.preview_page.set_current_item(index)  # type: ignore[attr-defined]
        if self._snatch is not None:
            self._play_snatch_item(index)
            return
        self._prepare_preview_item(index, self._preview_queue_quality)

    def _preview_quality_requested(self, index: int, level: str) -> None:
        if not 0 <= index < len(self._preview_items):
            return
        url = self._preview_items[index][1]
        if level == self._preview_queue_quality:
            self._preview_overrides.pop(url, None)
        else:
            self._preview_overrides[url] = level
        position = self.preview_page.current_position_ms  # type: ignore[attr-defined]
        self._prepare_preview_item(index, level, position)

    def _preview_resolver_finished(self, resolver: PreviewResolver) -> None:
        if self.preview_worker is resolver:
            self.preview_worker = None

    def _preview_resolved(self, resolution: PreviewResolution, token: int | None = None) -> None:
        if token is not None and token != self._preview_token:
            return
        self._stop_preview_stream()
        try:
            proxy = PreviewStreamProxy(resolution)
            stream_url = proxy.start()
        except (OSError, RuntimeError) as exc:
            self.preview_page.set_error(str(exc) or "Preview stream could not be started.")  # type: ignore[attr-defined]
            return
        self.preview_stream_proxy = proxy
        self.preview_page.stream_completed_check = proxy.stream_completed  # type: ignore[attr-defined]
        self.preview_page.set_live(resolution.is_live)  # type: ignore[attr-defined]
        source_url = resolution.source_url.strip()
        if source_url:
            self.pages["home"].set_live_source(source_url, resolution.is_live)  # type: ignore[attr-defined]
        self.preview_page.set_stream(  # type: ignore[attr-defined]
            stream_url,
            resolution.mode,
            duration_s=resolution.duration_s,
            start_ms=self._preview_start_ms,
        )

    def _preview_failed(self, message: str, token: int | None = None) -> None:
        if token is not None and token != self._preview_token:
            return
        self.preview_page.set_error(message or "Preview source could not be resolved.")  # type: ignore[attr-defined]

    def _keep_window_on_screen(self) -> None:
        screen = self.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        x = min(self.x(), available.right() - self.width() + 1)
        y = min(self.y(), available.bottom() - self.height() + 1)
        x = max(available.left(), x)
        y = max(available.top(), y)
        self.move(x, y)

    def _body_background_for_page(self, page_id: str | None = None) -> Path:
        active_page = self._current_page_id if page_id is None else str(page_id)
        if active_page == "preferences":
            return self._ghostblood_preferences_background_path
        return self._ghostblood_background_path

    def _sync_body_background_for_page(self, page_id: str | None = None) -> None:
        self.body.configure_background(self._body_background_for_page(page_id))
        self.body.repaint()

    def _apply_appearance(self) -> None:
        app = QApplication.instance()
        palette = build_palette(self.appearance_tokens)
        if app is not None:
            app.setPalette(palette)
            app.setStyleSheet(build_stylesheet(self.appearance_tokens, self.scale_factor))
        self.setPalette(palette)
        self._sync_body_background_for_page()
        self.update()

    def set_background_motion(self, enabled: bool) -> None:
        enabled = bool(enabled)
        self.settings.setValue("appearance/background_motion", enabled)
        self.settings.sync()
        self.body.set_motion_enabled(enabled)
        self.body.repaint()

    def _apply_scale(self) -> None:
        """Full layout pass, including the application stylesheet."""
        self._layout_for_size(all_pages=True)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(self.appearance_tokens, self.scale_factor))

    def _layout_for_size(self, *, all_pages: bool = False) -> None:
        """Lay the interface out for the window's current size.

        This runs on every step of a live edge resize, so it only moves and
        sizes widgets. It never rebuilds the stylesheet and never takes a
        snapshot, so the interface stays sharp the whole time.
        """
        scale = self.scale_factor
        rail = getattr(self, "sigil_rail", None)
        if rail is not None:
            rail.set_scale(scale)
        border = self._window_border()
        title_height = round(WINDOW.title_bar_height * scale)
        inner_width = max(1, self.width() - border * 2)
        inner_height = max(1, self.height() - border * 2)
        main_inner_width = inner_width

        self.frame.setGeometry(border, border, inner_width, inner_height)
        # Do not apply a binary region mask to the frame. QRegion clips are
        # integer-only and visibly staircase the rounded corners. The body and
        # title bar now render their own antialiased rounded edges instead.
        self.frame.clearMask()
        # A maximized window fills the screen edge to edge, so it has square
        # corners like every other maximized window.
        self.body.set_corner_radius(0 if self.fills_screen() else 14 * scale)
        preferences = self.pages.get("preferences") if hasattr(self, "pages") else None
        surface = getattr(preferences, "preferences_surface", None)
        if surface is not None:
            surface.set_bottom_corner_radius(self.body.corner_radius())
        self.title_bar.apply_scale(scale)
        navigation_height = round(NavigationPanel.BASE_HEIGHT * scale)
        self.navigation_reveal.setGeometry(
            0,
            title_height,
            main_inner_width,
            navigation_height,
        )
        self.navigation_panel.apply_scale(scale)
        if self._current_page_id == "player":
            self._set_player_navigation_clearance(
                navigation_height if self.navigation_panel._open else 0
            )

        body_y = title_height
        # The approved marble image spans the complete window, including beneath
        # the transparent custom title bar. Pages still begin below the title bar.
        self.body.setGeometry(0, 0, main_inner_width, inner_height)
        self.body.lower()
        page_height = max(1, inner_height - body_y)
        self.page_stack.setGeometry(0, body_y, main_inner_width, page_height)

        # Only the page on screen is laid out on each resize step. The others
        # are laid out for the new size when they are next shown.
        current = self.page_stack.currentWidget()
        for page in self.pages.values():
            page.setGeometry(0, 0, main_inner_width, page_height)
            if all_pages or page is current:
                self._layout_page(page)
            else:
                self._pages_needing_layout.add(id(page))

        if hasattr(self, "app_confirmation"):
            if self._confirmation_active or self._confirmation_transitioning:
                self.app_confirmation.set_indicator_anchor_y(
                    self._application_confirmation_radio_center().y()
                )
            if self._confirmation_active and not self._confirmation_transitioning:
                self.app_confirmation.setGeometry(
                    self._application_confirmation_target_geometry()
                )
            self.app_confirmation.apply_scale(scale)
            if self.app_confirmation.isVisible():
                self.app_confirmation.raise_()

        if self.navigation_reveal.isVisible():
            self.navigation_reveal.raise_()
            self.navigation_panel.raise_()
        self.title_bar.raise_()

    def _layout_page(self, page: QWidget) -> None:
        self._pages_needing_layout.discard(id(page))
        apply_scale = getattr(page, "apply_scale", None)
        if callable(apply_scale):
            apply_scale(self.scale_factor)

    def resizeEvent(self, event) -> None:
        if hasattr(self, "navigation_panel") and self.navigation_panel.isVisible():
            self.navigation_panel.close_panel()
        if hasattr(self, "pages"):
            self._layout_for_size()
            launch = getattr(self, "launch_screen", None)
            try:
                if launch is not None and launch.isVisible():
                    launch.sync_to_host()
            except RuntimeError:
                pass
        super().resizeEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_F11:
            if self._current_page_id == "preview":
                self.preview_page.toggle_fullscreen()  # type: ignore[attr-defined]
            elif self._current_page_id == "player":
                self.pages["player"].toggle_fullscreen()  # type: ignore[attr-defined]
            event.accept()
            return
        super().keyPressEvent(event)

    def changeEvent(self, event) -> None:
        # Maximize is allowed like in any normal app. A full-screen state is
        # never undone here: Windows reports a maximized frameless window as
        # full screen when the taskbar hides, and undoing it is what made
        # Maximize snap straight back.
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "pages"):
            self._layout_for_size()
            self.title_bar.sync_window_state()
            self.update()
        minimized = bool(self.windowState() & Qt.WindowState.WindowMinimized)
        if hasattr(self, "navigation_panel") and minimized and self.navigation_panel.isVisible():
            self.navigation_panel.close_panel()
        super().changeEvent(event)

    def _install_mouse_tracking(self, widget: QWidget) -> None:
        widget.setMouseTracking(True)
        for child in widget.findChildren(QWidget):
            child.setMouseTracking(True)

    def _center_on_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        x = available.x() + (available.width() - self.width()) // 2
        y = available.y() + (available.height() - self.height()) // 2
        self.move(x, y)

    def _application_confirmation_radio_center(self) -> QPoint:
        home = self.pages.get("home") if hasattr(self, "pages") else None
        if home is not None and hasattr(home, "function_radio_center_in"):
            return home.function_radio_center_in(self.frame)  # type: ignore[attr-defined]
        scale = self.scale_factor
        title_height = round(WINDOW.title_bar_height * scale)
        return QPoint(round(116 * scale), title_height + round(192 * scale))

    def _application_confirmation_target_geometry(self) -> QRect:
        scale = self.scale_factor
        profile_update = self._confirmation_action == "profile-update"
        panel_width = round((540 if profile_update else 500) * scale)
        panel_height = round((154 if profile_update else 136) * scale)
        radio_center = self._application_confirmation_radio_center()
        diameter = max(12, round(16 * scale))
        circle_left = max(1, round(1.5 * scale))
        circle_center_x = circle_left + diameter // 2
        if profile_update:
            # Center the panel itself in the frame. The radio connector is only
            # an anchor for the extender animation and never shifts panel X.
            x = max(0, (self.frame.width() - panel_width) // 2)
        else:
            x = radio_center.x() - circle_center_x
        y = radio_center.y() - panel_height // 2

        # Keep the body on-screen. Profile updates remain horizontally centered;
        # ordinary close/restart confirmations retain their radio-node alignment.
        max_x = max(0, (self.frame.width() if profile_update else self.main_gui_width()) - panel_width)
        x = max(0, min(x, max_x))
        max_y = max(0, self.frame.height() - panel_height)
        y = max(0, min(y, max_y))
        return QRect(x, y, panel_width, panel_height)

    def _application_confirmation_anchor_geometry(self) -> QRect:
        target = self._application_confirmation_target_geometry()
        radio_center = self._application_confirmation_radio_center()
        if self._confirmation_action == "profile-update":
            diameter = max(12, round(16 * self.scale_factor))
            circle_left = max(1, round(1.5 * self.scale_factor))
            return QRect(radio_center.x() - (circle_left + diameter // 2), radio_center.y(), 1, 1)
        return QRect(target.x(), radio_center.y(), 1, 1)

    def show_application_confirmation(self, action: str) -> None:
        raw_action = str(action).strip().lower()
        requested = (
            "profile-update"
            if raw_action == "profile-update"
            else ("restart" if raw_action == "restart" else "close")
        )
        if (
            self._confirmation_action == "profile-update"
            and self._profile_update_phase in {"checking", "installing"}
            and self._profile_update_active()
        ):
            return
        if hasattr(self, "navigation_panel") and (
            self.navigation_panel._open or self.navigation_panel.isVisible()
        ):
            self.navigation_panel.close_panel()
        if self._confirmation_animation is not None:
            self._confirmation_animation.stop()
            self._confirmation_animation.deleteLater()
            self._confirmation_animation = None

        self._confirmation_action = requested
        self._confirmation_active = True
        self._confirmation_transitioning = True
        home = self.pages.get("home") if hasattr(self, "pages") else None
        if home is not None and hasattr(home, "set_application_confirmation_visible"):
            home.set_application_confirmation_visible(True)  # type: ignore[attr-defined]
        if requested == "profile-update":
            self.app_confirmation.configure_status("Checking profile updates", "Preparing update interface...")
        else:
            self.app_confirmation.configure(requested)
        radio_center = self._application_confirmation_radio_center()
        self.app_confirmation.set_indicator_anchor_y(radio_center.y())
        target = self._application_confirmation_target_geometry()
        anchor = self._application_confirmation_anchor_geometry()
        # Lay out the child controls against the final expanded surface first;
        # only the outer geometry collapses to the radio node for animation.
        self.app_confirmation.setGeometry(target)
        self.app_confirmation.apply_scale(self.scale_factor)
        self.app_confirmation.setGeometry(anchor)
        self.app_confirmation.show()
        self.app_confirmation.raise_()
        self.title_bar.raise_()

        animation = QPropertyAnimation(self.app_confirmation, b"geometry", self)
        animation.setDuration(340)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.setStartValue(anchor)
        animation.setEndValue(target)

        def expanded() -> None:
            if self._confirmation_animation is not animation:
                return
            self._confirmation_animation = None
            self._confirmation_transitioning = False
            self.app_confirmation.setGeometry(target)
            self.app_confirmation.apply_scale(self.scale_factor)
            self.app_confirmation.raise_()
            self.title_bar.raise_()
            animation.deleteLater()

        animation.finished.connect(expanded)
        self._confirmation_animation = animation
        animation.start()

    def show_application_notice(self, heading: str, message: str) -> None:
        """Show a dismissible application message through the radio extender."""
        if self._profile_update_active():
            return
        if not self._confirmation_active and not self._confirmation_transitioning:
            self.show_application_confirmation("close")
        self._confirmation_action = "notice"
        self.app_confirmation.configure_notice(str(heading), str(message), button_text="Close")
        self.app_confirmation.apply_scale(self.scale_factor)
        self.app_confirmation.raise_()
        self.title_bar.raise_()

    def hide_application_confirmation(self, on_finished=None) -> None:
        if not self._confirmation_active and not self._confirmation_transitioning:
            if callable(on_finished):
                on_finished()
            return
        if self._confirmation_animation is not None:
            self._confirmation_animation.stop()
            self._confirmation_animation.deleteLater()
            self._confirmation_animation = None

        self._confirmation_transitioning = True
        current = self.app_confirmation.geometry()
        anchor = self._application_confirmation_anchor_geometry()
        self.app_confirmation.show()
        self.app_confirmation.raise_()
        self.title_bar.raise_()

        animation = QPropertyAnimation(self.app_confirmation, b"geometry", self)
        animation.setDuration(260)
        animation.setEasingCurve(QEasingCurve.Type.InCubic)
        animation.setStartValue(current)
        animation.setEndValue(anchor)

        def retracted() -> None:
            if self._confirmation_animation is not animation:
                return
            self._confirmation_animation = None
            self._confirmation_active = False
            self._confirmation_transitioning = False
            self._confirmation_action = ""
            self.app_confirmation.hide()
            home = self.pages.get("home") if hasattr(self, "pages") else None
            if home is not None and hasattr(home, "set_application_confirmation_visible"):
                home.set_application_confirmation_visible(False)  # type: ignore[attr-defined]
            animation.deleteLater()
            if callable(on_finished):
                on_finished()

        animation.finished.connect(retracted)
        self._confirmation_animation = animation
        animation.start()

    def _application_confirmation_action_selected(self, choice: str) -> None:
        if self._confirmation_action == "profile-update":
            self._profile_update_action_selected(choice)
            return
        if self._confirmation_action == "notice":
            self.hide_application_confirmation()
            return
        if str(choice).strip().lower() != "confirm":
            self.hide_application_confirmation()
            return
        action = self._confirmation_action
        self._quit_confirmed = True
        callback = self.restart_application if action == "restart" else self.close
        self.hide_application_confirmation(on_finished=callback)

    def restart_application(self) -> None:
        if self._guard_quit_while_working("restart"):
            return
        self.settings.sync()

        if getattr(sys, "frozen", False):
            command = [sys.executable, *sys.argv[1:]]
        else:
            command = [sys.executable, *sys.argv]

        import subprocess

        subprocess.Popen(command, cwd=os.getcwd())
        QApplication.quit()

    # Longest a worker may take to stop before a force quit ends the process.
    _FORCE_QUIT_EXIT_SECONDS = 10.0
    _WORKER_STOP_WAIT_MS = 4000

    def _install_sigil_rail(self, home_page) -> None:
        """Create the edge rail that replaces the Home mode tabs."""
        raw = str(self.settings.value("secrets/unlock_order", "") or "")
        saved = [part for part in raw.split(",") if part]
        rail = SigilRail(self, home_page.MODES, saved)
        rail.set_textures(
            self.paths.packaged_data / "ghostblood-dark-stone.png",
            self.paths.packaged_data / "ghostblood-red-stone.png",
        )
        self.sigil_rail = rail

        def switch(mode: str) -> None:
            home_page.set_mode(mode)
            rail.set_current(home_page.active_mode())

        rail.mode_requested.connect(switch)
        rail.order_changed.connect(
            lambda order: self.settings.setValue("secrets/unlock_order", ",".join(order))
        )
        home_page.mode_changed.connect(rail.set_current)
        home_page.modes_changed.connect(rail.set_available)
        home_page.modes_changed.connect(lambda _modes: self._refresh_after_label())
        home_page.after_download_requested.connect(self._choose_after_download)
        QShortcut(QKeySequence("Ctrl+Shift+R"), self, activated=rail.toggle)

    def _connect_transfer(self, home_page) -> None:
        self.transfer = None
        self.servers = None
        if TransferController is None:
            # Missing package: everything else keeps working and Transfer explains itself.
            import sys as _sys

            home_page.transfer_panel.set_status(
                f"Transfer needs a package this Python does not have ({TRANSFER_IMPORT_ERROR}). "
                f"Run: \"{_sys.executable}\" -m pip install -r requirements.txt"
            )
            home_page.transfer_panel.set_unavailable(TRANSFER_IMPORT_ERROR)
            return
        controller = TransferController(
            self.settings,
            self.paths.app_data / "nearby",
            Path.home() / "Downloads" / "Ghostblood Received",
            self,
        )
        self.transfer = controller
        panel = home_page.transfer_panel
        panel.set_folder(controller.receive_folder())
        panel.set_receiving(False)
        controller.devices_changed.connect(lambda: panel.set_devices(controller.devices()))
        controller.status_changed.connect(panel.set_status)
        controller.event_logged.connect(self._append_message_log)
        controller.approval_requested.connect(lambda who, what, _fp: (home_page.set_mode("transfer"), panel.show_approval(who, what)))
        controller.item_progress.connect(panel.queue_progress)
        controller.receiving_changed.connect(panel.set_receiving)

        def finished(label: str, ok: bool, message: str) -> None:
            who = label.split(" ", 1)[1] if label.startswith(("To ", "From ")) else label
            panel.queue_finish(who, ok, message)
            panel.set_status(message)

        controller.transfer_finished.connect(finished)
        panel.approval_answered.connect(controller.answer_approval)
        panel.refresh_requested.connect(controller.refresh_devices)
        panel.cancel_requested.connect(controller.cancel_send)
        panel.send_requested.connect(lambda peer, paths: controller.send(peer, paths))
        panel.folder_chosen.connect(
            lambda name: (controller.set_receive_folder(Path(name)), panel.set_folder(Path(name)))
        )

        def toggled(enabled: bool) -> None:
            controller.set_receiving(enabled)

        panel.receiving_toggled.connect(toggled)
        panel.after_download_requested.connect(self._edit_after_download)
        panel.trusted_requested.connect(self._edit_trusted_devices)
        self._connect_servers(home_page, panel, controller)
        home_page.mode_changed.connect(
            lambda mode: controller.start_discovery() if mode == "transfer" else None
        )

    def _connect_servers(self, home_page, panel, nearby) -> None:
        servers = ServerController(self.paths.app_data / "servers", self)
        self.servers = servers
        start = Path(str(self.settings.value("transfer/local_dir", "") or "")) if self.settings.value("transfer/local_dir", "") else Path.home() / "Downloads"
        panel.set_local_dir(start if start.is_dir() else Path.home())
        panel.local_dir_changed.connect(lambda name: self.settings.setValue("transfer/local_dir", name))
        panel.set_recent(list(getattr(self, "_recent_downloads", [])), getattr(self, "_sent_marks", {}))
        servers.background_progress.connect(self._send_progress)
        self.transfer.progress_changed.connect(
            lambda label, done, total: self._send_progress(done, total) if label.startswith("To ") else None
        )
        panel.cancel_requested.connect(self._cancel_active_send)
        panel.set_places(servers.sites.list())
        servers.sites_changed.connect(lambda: panel.set_places(servers.sites.list()))

        def pick_place(place: str) -> None:
            if place == "nearby":
                servers.disconnect_site()
                return
            site = next((s for s in servers.sites.list() if s.id == place), None)
            if site is not None:
                servers.open_site(site)

        def add_server() -> None:
            dialog = server_dialogs.AddServerDialog(servers.vault_available(), self)
            if dialog.exec():
                site, password = dialog.result_site()
                saved = servers.save_site(site, password)
                panel.set_places(servers.sites.list())
                panel.select_place(saved.id)
                servers.open_site(saved)

        def need_password(site, reason: str) -> None:
            dialog = server_dialogs.PasswordDialog(site, reason, servers.vault_available(), self)
            if dialog.exec():
                servers.open_site(site, dialog.password.text(), dialog.remember.isChecked())
            else:
                panel.select_place("nearby")

        def identity(site, error, password: str) -> None:
            if server_dialogs.confirm_identity(self, error):
                if isinstance(error, server_dialogs.ChangedIdentity):
                    servers.replace_identity(error)
                else:
                    servers.trust_identity(error)
                servers.open_site(site, password)
            else:
                panel.select_place("nearby")

        def send_download(entries, conflict: str) -> None:
            folder = panel.local_dir()  # downloads land in the folder shown in the left pane
            servers.download(entries, folder, conflict)

        panel.place_changed.connect(pick_place)
        panel.add_server_requested.connect(add_server)
        panel.remove_server_requested.connect(servers.remove_site)
        panel.disconnect_requested.connect(lambda: (servers.disconnect_site(), panel.select_place("nearby")))
        panel.go_requested.connect(servers.go)
        panel.download_requested.connect(send_download)
        panel.upload_requested.connect(lambda paths, conflict: servers.upload(paths, conflict))
        panel.cancel_requested.connect(servers.cancel)
        panel.refresh_requested.connect(lambda: servers.refresh() if servers.is_connected() else None)
        panel.key_file_requested.connect(self._choose_ssh_key)
        panel.compare_requested.connect(lambda: self._compare_folders(servers, panel))
        servers.listing.connect(panel.set_listing)
        servers.password_needed.connect(need_password)
        servers.identity_question.connect(identity)
        servers.status.connect(panel.set_status)
        operation = {"number": 0}

        def server_progress(label: str, done: int, total: int) -> None:
            site = servers.current_site()
            who = site.name if site is not None else "server"
            where = f"{site.protocol}://{site.host}" if site is not None else ""
            kind, _, name = label.partition(": ")
            panel.queue_progress(
                "from" if kind == "Download" else "to", who, name or kind, done, total,
                where, f"op{operation['number']}",
            )

        servers.progress.connect(server_progress)

        def server_done(ok: bool, message: str) -> None:
            site = servers.current_site()
            panel.queue_finish(site.name if site is not None else "server", ok, message)
            operation["number"] += 1
            panel.set_status(message)
            panel.refresh_local()

        servers.finished.connect(server_done)
        servers.connected.connect(lambda name, _path: panel.set_status(f"Connected to {name}."))
        servers.disconnected.connect(panel.remote_list.clear)

        def incoming(who: str, what: str, _fingerprint: str) -> None:
            panel.select_place("nearby")

        nearby.approval_requested.connect(incoming)

    def _compare_folders(self, servers, panel) -> None:
        if not servers.is_connected() or servers.busy():
            panel.set_status("Connect to a server and wait for transfers to finish first.")
            return
        dialog = server_dialogs.CompareDialog(str(panel.local_dir()), servers.path, self)
        local, remote = dialog.local_dir, dialog.remote_dir
        dialog.compare_requested.connect(lambda by: servers.compare(Path(local), remote, by))
        dialog.sync_requested.connect(lambda actions: servers.sync(Path(local), remote, actions))
        servers.compared.connect(dialog.set_results)
        dialog.finished.connect(lambda _r: servers.compared.disconnect(dialog.set_results))
        dialog.start()
        dialog.open()

    def _choose_ssh_key(self, site_id: str) -> None:
        servers = self.servers
        site = next((s for s in servers.sites.list() if s.id == site_id), None)
        if site is None or site.protocol != "sftp":
            self.pages["home"].transfer_panel.set_status("SSH keys are used with SFTP servers.")  # type: ignore[attr-defined]
            return
        dialog = server_dialogs.KeyFileDialog(site, self)
        if dialog.exec():
            site.key_file = dialog.key_file()
            servers.save_site(site)
            servers.disconnect_site()
            servers.open_site(site)

    def _stop_workers_for_quit(self) -> None:
        """Stop every cancellable worker and wait for its processes to end."""
        servers = getattr(self, "servers", None)
        if servers is not None:
            servers.shutdown()
        transfer = getattr(self, "transfer", None)
        if transfer is not None:
            transfer.shutdown()
        workers = [self.preview_worker, self.source_inspector, self.download_worker]
        workers.extend(self._parallel_workers.values())
        for worker in workers:
            if worker is None:
                continue
            # Nothing may react to a result while the window is going away: no
            # history record, no next queue item, no UI update.
            try:
                worker.blockSignals(True)
            except AttributeError:
                pass
        self.queue_run = None
        if self.preview_worker is not None and self.preview_worker.isRunning():
            self.preview_worker.cancel()
        if self.source_inspector is not None and self.source_inspector.isRunning():
            self.source_inspector.cancel()
        if self.download_worker is not None and self.download_worker.isRunning():
            self.download_worker.stop_process_for_shutdown()
        for worker in list(self._parallel_workers.values()):
            if worker.isRunning():
                worker.stop_process_for_shutdown()
        for worker in workers:
            if worker is not None and worker.isRunning():
                worker.wait(self._WORKER_STOP_WAIT_MS)

    def _remove_temporary_files(self) -> None:
        """Delete staging and temporary files once nothing is writing to them."""
        for _attempt in range(5):
            shutil.rmtree(self.paths.temporary, ignore_errors=True)
            if not self.paths.temporary.exists():
                return
            time.sleep(0.2)  # a just-killed process can hold its files briefly

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._profile_update_active() and not getattr(self, "_workers_stuck_after_update", False):
            # GB-021: ask instead of ignoring the close without a word. Once the
            # person confirms, downloads stop at once; a step that is already
            # installing finishes (it is never interrupted), then the app quits.
            self._force_quit_requested = False
            event.ignore()
            if not self._quit_confirmed:
                if not (self._confirmation_active or self._confirmation_transitioning):
                    self.show_application_confirmation("close")
                    self.app_confirmation.configure_confirmation(
                        "Stop the tools update and quit?",
                        "Ghostblood is downloading or installing its tools. Quitting stops the "
                        "download; an install step that has already started finishes first.",
                        confirm_text="Quit",
                        cancel_text="Keep going",
                    )
                return
            tool_downloads.request_cancel()
            self._close_when_update_ends()
            return
        if not self._force_quit_requested and self._guard_quit_while_working("close"):
            event.ignore()
            return
        if self._force_quit_requested:
            # Last resort: a hung thread must never keep the app alive.
            watchdog = threading.Timer(self._FORCE_QUIT_EXIT_SECONDS, os._exit, args=(0,))
            watchdog.daemon = True
            watchdog.start()
        # The window goes away at once so cleanup never shows "Not responding".
        self.hide()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self.settings.sync()
        signin = getattr(self, "_signin_worker", None)
        if signin is not None:
            signin.cancel()
            signin.wait(4000)
        self.site_session_store.sign_out()
        self.pages["home"].shutdown_music()  # type: ignore[attr-defined]
        self.pages["player"].shutdown()  # type: ignore[attr-defined]
        self.preview_page.shutdown()
        self._stop_workers_for_quit()
        self._stop_preview_stream()
        self._remove_temporary_files()
        super().closeEvent(event)
