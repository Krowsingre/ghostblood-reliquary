from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timedelta, timezone
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import (
    QEvent, QEasingCurve, QPoint, QPropertyAnimation, QRect, QSettings, Qt, QTimer, QUrl
)
from PySide6.QtGui import (
    QColor, QCloseEvent, QCursor, QDesktopServices, QKeyEvent
)
from PySide6.QtWidgets import (
    QApplication, QGraphicsDropShadowEffect, QMenu, QMessageBox, QStackedWidget, QWidget
)

from .acceleration import ACCELERATION_LEVELS
from .config import APP_NAME, APP_VERSION, WINDOW
from .pages import ApplicationConfirmationExtender, HomePage
from .preferences import PreferencesPage
from .video_player import MediaPlayerPage
from .chrome import BodySurface, NavigationPanel, ScaleTransitionOverlay, TitleBar
from .paths import AppPaths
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
    RuntimeHealthWorker,
    RuntimeInstallProgress,
    RuntimeInstallResult,
    RuntimeInstallWorker,
)
from .site_sessions import SiteSessionStore
from .downloader import DownloadRequest, DownloadWorker, SourceInspector
from .download_queue import QueueItem, QueueRun
from .unlocks import ALL_UNLOCK_BITS, COOLDOWN_UNLOCK_BIT, MUSIC_UNLOCK_BIT, PREVIEW_UNLOCK_BIT
from .future_features import FUTURE_FEATURES
from .themes import build_palette, build_stylesheet, ghostblood_tokens
from .download_controller import DownloadWorkflowMixin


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
_FUNCTIONAL_SECRET_BITS = (MUSIC_UNLOCK_BIT, PREVIEW_UNLOCK_BIT, COOLDOWN_UNLOCK_BIT)
_PASSWORD_SLOT_LABELS = {
    0: "Media Player",
    2: "Preview",
    5: "keylock disengaged.",
}
_PASSWORD_SLOT_LABELS.update(
    {
        feature.unlock_bit.bit_length() - 1: feature.label
        for feature in FUTURE_FEATURES
    }
)

class GhostbloodWindow(DownloadWorkflowMixin, QWidget):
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
        # These are fixed application behaviors rather than user preferences.
        self.settings.setValue("downloads/ask_overwrite", True)
        self.settings.setValue("downloads/default_type", "Audio")
        if not self.settings.contains("downloads/acceleration_enabled"):
            self.settings.setValue("downloads/acceleration_enabled", True)
        if not self.settings.contains("appearance/background_motion"):
            self.settings.setValue("appearance/background_motion", True)
        if not self.settings.contains("downloads/ask_quality"):
            self.settings.setValue("downloads/ask_quality", True)
        if not self.settings.contains("downloads/validate_completed"):
            self.settings.setValue("downloads/validate_completed", True)
        if not self.settings.contains("startup/start_minimized"):
            self.settings.setValue("startup/start_minimized", False)
        # Update checking is intentionally unavailable until a release channel exists.
        self.settings.setValue("updates/auto_check", False)
        saved_acceleration_level = str(
            self.settings.value("downloads/acceleration_level", "Balanced")
        )
        if saved_acceleration_level not in ACCELERATION_LEVELS:
            self.settings.setValue("downloads/acceleration_level", "Balanced")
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
        self.source_inspector: SourceInspector | None = None
        self._inspection_urls: list[str] = []
        self._inspection_index = 0
        self._inspection_items: list[QueueItem] = []
        self._inspection_profiles: list[str] = []
        self._inspection_titles: list[str] = []
        self.active_request: DownloadRequest | None = None
        self._pending_history_request: DownloadRequest | None = None
        self._pending_queue_items: list[QueueItem] = []
        self._pending_queue_name = "Download Queue"
        self._pending_download_quality = ""
        self._pending_download_mode = "audio"
        self.queue_run: QueueRun | None = None
        self.preview_worker: PreviewResolver | None = None
        self.preview_stream_proxy: PreviewStreamProxy | None = None
        self._tab_focus_step: str | None = None
        self._unlock_mask = self._restored_unlock_mask()

        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Window
            | Qt.WindowType.CustomizeWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setMouseTracking(True)

        self.scale_factor = self._restored_scale()
        self._scale_animation: QPropertyAnimation | None = None
        self._scale_transition_overlay: ScaleTransitionOverlay | None = None
        self._scale_animation_active = False
        self._pending_interface_scale = self.scale_factor
        self._pending_interface_geometry = QRect()
        self._confirmation_animation: QPropertyAnimation | None = None
        self._confirmation_active = False
        self._confirmation_transitioning = False
        self._confirmation_action = ""
        self._runtime_health_worker: RuntimeHealthWorker | None = None
        self._runtime_install_worker: RuntimeInstallWorker | None = None
        self._profile_update_check_worker: ProfileUpdateCheckWorker | None = None
        self._profile_update_install_worker: ProfileUpdateInstallWorker | None = None
        self._profile_update_snapshots: dict[str, ProfileUpdateSnapshot] = {}
        self._profile_update_order: list[str] = []
        self._profile_update_index = 0
        self._profile_update_selections: dict[str, ProfileRelease] = {}
        self._profile_update_phase = ""
        self._page_base_height = WINDOW.base_height
        width, height = self._size_for_scale(self.scale_factor)
        self.setFixedSize(width, height)

        self.frame = QWidget(self)
        self.frame.setObjectName("GhostbloodFrame")
        self.frame.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.frame.setMouseTracking(True)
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
                self.set_interface_scale,
                self._cache_status,
                self.set_background_motion,
                self.show_home,
            ),
            "preview": PreviewPage(),
            "player": MediaPlayerPage(
                self.show_home,
                lambda: self.show_page("player"),
            ),
        }
        report_startup(97)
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
        self.pages["home"].download_completion_action.connect(  # type: ignore[attr-defined]
            self._handle_download_complete_action
        )
        self.pages["home"].download_completion_rename.connect(  # type: ignore[attr-defined]
            self._handle_download_complete_rename
        )
        self.pages["home"].set_unlock_mask(self._unlock_mask)  # type: ignore[attr-defined]
        self.pages["preferences"].set_unlock_mask(self._effective_unlock_mask())  # type: ignore[attr-defined]
        self.pages["preferences"].configure_visual_assets(self.paths.packaged_data)  # type: ignore[attr-defined]
        self.pages["player"].configure_visual_assets(self.paths.packaged_data)  # type: ignore[attr-defined]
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

        preferences_page = self.pages["preferences"]
        preferences_page.stop_preview_toggle.toggled.connect(  # type: ignore[attr-defined]
            lambda _checked: self._sync_preview_preferences()
        )
        preferences_page.resume_preview_toggle.toggled.connect(  # type: ignore[attr-defined]
            lambda _checked: self._sync_preview_preferences()
        )
        preferences_page.continue_preview_toggle.toggled.connect(  # type: ignore[attr-defined]
            lambda _checked: self._sync_preview_preferences()
        )

        self.preview_page = self.pages["preview"]
        self.preview_page.prepare_requested.connect(self.prepare_preview)  # type: ignore[attr-defined]
        self.preview_page.download_requested.connect(self._download_from_preview)  # type: ignore[attr-defined]
        self.preview_page.close_requested.connect(self._close_preview_page)  # type: ignore[attr-defined]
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

    def _tab_focus_steps(self) -> list[tuple[str, QWidget]]:
        """Return the currently available Tab-navigation cycle."""
        home = self.pages.get("home")
        if home is None or self._current_page_id != "home":
            return [("navigation", self.navigation_panel.menu_bar)]

        steps: list[tuple[str, QWidget]] = [
            ("navigation", self.navigation_panel.menu_bar),
        ]

        url_bar = getattr(home, "url_bar", None)
        if isinstance(url_bar, QWidget) and url_bar.isVisible() and url_bar.isEnabled():
            steps.append(("path-bar", url_bar))

        radio_target = getattr(home, "alt_radio_target", lambda: None)()
        if (
            isinstance(radio_target, QWidget)
            and radio_target.isVisible()
            and radio_target.isEnabled()
        ):
            steps.append(("media-choice", radio_target))

        primary = getattr(home, "download_button", None)
        if isinstance(primary, QWidget) and primary.isVisible() and primary.isEnabled():
            steps.append(("primary-action", primary))

        mini_player = getattr(home, "mini_music_player", None)
        if isinstance(mini_player, QWidget) and mini_player.isVisible() and mini_player.isEnabled():
            preferred = getattr(mini_player, "play_button", mini_player)
            if isinstance(preferred, QWidget):
                steps.append(("mini-music-player", preferred))

        return steps

    def _activate_tab_focus_step(self, step_name: str, widget: QWidget) -> None:
        if step_name == "navigation":
            self.navigation_panel.open_panel()

            def select_navigation() -> None:
                self.navigation_panel.preferences_button.setFocus(
                    Qt.FocusReason.ShortcutFocusReason
                )

            QTimer.singleShot(0, select_navigation)
            return

        if self.navigation_panel._open or self.navigation_panel.isVisible():
            self.navigation_panel.close_panel()

        widget.setFocus(Qt.FocusReason.ShortcutFocusReason)
        if step_name == "path-bar":
            try:
                widget.setCursorPosition(len(widget.text()))
            except AttributeError:
                pass

    def _advance_tab_focus_cycle(self) -> None:
        steps = self._tab_focus_steps()
        if not steps:
            return
        names = [name for name, _widget in steps]
        if self._tab_focus_step in names:
            index = (names.index(self._tab_focus_step) + 1) % len(steps)
        else:
            index = 0
        step_name, widget = steps[index]
        self._tab_focus_step = step_name
        self._activate_tab_focus_step(step_name, widget)

    def eventFilter(self, watched, event) -> bool:
        if event.type() in {QEvent.Type.KeyPress, QEvent.Type.KeyRelease}:
            try:
                key = event.key()
                is_alt = key == Qt.Key.Key_Alt
                is_tab = key == Qt.Key.Key_Tab
            except AttributeError:
                key = None
                is_alt = False
                is_tab = False

            modifiers = (
                event.modifiers()
                if hasattr(event, "modifiers")
                else Qt.KeyboardModifier.NoModifier
            )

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
                if plain_escape:
                    if (
                        self._confirmation_action == "profile-update"
                        and self._profile_update_phase in {"checking", "installing"}
                        and self._profile_update_active()
                    ):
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
                    else:
                        # Home Escape is the direct quit command. Close/restart
                        # motion polish is deferred and must not reintroduce a
                        # confirmation step.
                        self.close()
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

            plain_tab = is_tab and not (
                modifiers
                & (
                    Qt.KeyboardModifier.ControlModifier
                    | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.MetaModifier
                )
            )
            if plain_tab and not event.isAutoRepeat():
                if event.type() == QEvent.Type.KeyPress:
                    self._advance_tab_focus_cycle()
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
        return self.feature_unlocked(PREVIEW_UNLOCK_BIT)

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

    def _profile_update_active(self) -> bool:
        return bool(
            (self._runtime_health_worker is not None and self._runtime_health_worker.isRunning())
            or (self._runtime_install_worker is not None and self._runtime_install_worker.isRunning())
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

    def _begin_profile_update_check(self) -> None:
        if self._operation_active():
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
        if self._profile_update_phase in {"runtime-checking", "runtime-installing", "checking", "installing"}:
            return
        if selected == "cancel":
            self.hide_application_confirmation(on_finished=self._reset_profile_update_flow)
            return

        if self._profile_update_phase == "runtime-confirm" and selected == "confirm":
            self._start_runtime_repair()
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
        cleaned = " ".join(str(message or "").split()).strip()
        if not cleaned:
            return
        try:
            self.message_log_file.parent.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
            with self.message_log_file.open("a", encoding="utf-8") as handle:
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
        if remember:
            self._previous_page_id = self._current_page_id
        self._current_page_id = page_id
        self._sync_body_background_for_page(page_id)
        if requested_page in {"preferences", "downloads", "guide"}:
            self._navigation_selection = requested_page
        elif page_id == "home":
            self._navigation_selection = ""
        page = self.pages[page_id]
        if requested_page == "downloads":
            preferences.refresh_history()  # type: ignore[attr-defined]
        self.page_stack.setCurrentWidget(page)
        if page_id == "preview":
            self.preview_page.open_page()  # type: ignore[attr-defined]
        if hasattr(self, "navigation_panel"):
            self.navigation_panel.sync_unlock_actions()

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


    def _size_for_scale(self, scale: float) -> tuple[int, int]:
        return (
            round(WINDOW.base_width * scale),
            round(self._page_base_height * scale),
        )

    def _set_page_base_height(self, base_height: int) -> None:
        """Resize contextual utility pages without changing interface scale."""
        base_height = max(WINDOW.base_height, int(base_height))
        if base_height == self._page_base_height:
            return
        center = self.geometry().center()
        self._page_base_height = base_height
        width, height = self._size_for_scale(self.scale_factor)
        target = QRect(center.x() - width // 2, center.y() - height // 2, width, height)
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            target.moveLeft(max(available.left(), min(target.left(), available.right() - width + 1)))
            target.moveTop(max(available.top(), min(target.top(), available.bottom() - height + 1)))
        self.setFixedSize(width, height)
        self.setGeometry(target)
        self._apply_scale()
        self._keep_window_on_screen()

    def _update_size_limits(self) -> None:
        self.setFixedSize(*self._size_for_scale(self.scale_factor))


    def main_gui_width(self) -> int:
        border = round(WINDOW.resize_border * self.scale_factor)
        return min(
            self.frame.width(),
            max(1, round(WINDOW.base_width * self.scale_factor) - border * 2),
        )

    def _preview_preferences(self) -> dict[str, bool]:
        stop_on_close = self.settings.value(
            "preview/stop_on_close",
            self.settings.value("preview/stop_on_retract", "true"),
        )
        resume_on_open = self.settings.value(
            "preview/resume_on_open",
            self.settings.value("preview/resume_on_reopen", "false"),
        )
        return {
            "stop_on_close": str(stop_on_close).lower() == "true",
            "resume_on_open": str(resume_on_open).lower() == "true",
        }

    def _sync_preview_preferences(self) -> None:
        shared = self._preview_preferences()
        self.preview_page.set_preferences(
            stop_on_close=shared["stop_on_close"],
            resume_on_open=shared["resume_on_open"],
            continue_during_download=str(
                self.settings.value("preview/continue_during_download", "false")
            ).lower() == "true",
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
        enabled = str(self.settings.value("preview/enabled", "true")).lower() == "true"
        if not enabled:
            QMessageBox.information(
                self,
                "Preview Disabled",
                "Preview is disabled in Preferences.",
            )
            return
        self._sync_preview_preferences()
        if self._current_page_id != "preview":
            self.show_page("preview", remember=True)

    def preview_from_home(self) -> None:
        self.open_preview_page()
        if self._current_page_id != "preview":
            return
        self.pages["home"].set_alt_preview(False)  # type: ignore[attr-defined]
        home = self.pages["home"]
        urls = home.download_urls()  # type: ignore[attr-defined]
        if len(urls) == 1 and is_probable_url(urls[0]):
            self.prepare_preview()

    def _stop_preview_stream(self) -> None:
        proxy = self.preview_stream_proxy
        self.preview_stream_proxy = None
        if proxy is not None:
            proxy.stop()

    def _close_preview_page(self) -> None:
        if self.preview_worker is not None and self.preview_worker.isRunning():
            self.preview_worker.cancel()
        self.preview_page.close_page()  # type: ignore[attr-defined]
        if self._current_page_id == "preview":
            self.show_previous_page()

    def _download_from_preview(self) -> None:
        """Route Preview's Download control through the unified Home workflow."""
        self.start_download()

    def prepare_preview(self) -> None:
        if self.preview_worker is not None and self.preview_worker.isRunning():
            return
        home = self.pages["home"]
        urls = home.download_urls()  # type: ignore[attr-defined]
        if len(urls) != 1:
            self.preview_page.set_error("Preview one URL at a time.")
            return
        url = urls[0]
        if not self._validate_single_url(url):
            self.preview_page.set_error("Paste a complete media URL first.")
            return
        quality = self._choose_download_quality()
        if quality is None:
            return

        self._stop_preview_stream()
        self.preview_page.clear_media()
        self.preview_page.set_loading(True, "Resolving original source")
        resolver = PreviewResolver(
            self.profile_store,
            url,
            home.media_mode(),  # type: ignore[attr-defined]
            quality,
            self,
            session_store=self.site_session_store,
        )
        resolver.status_changed.connect(self.preview_page.set_progress_text)
        resolver.resolved.connect(self._preview_resolved)
        resolver.failed.connect(self._preview_failed)
        resolver.finished.connect(lambda current=resolver: self._preview_resolver_finished(current))
        resolver.finished.connect(resolver.deleteLater)
        self.preview_worker = resolver
        resolver.start()

    def _preview_resolver_finished(self, resolver: PreviewResolver) -> None:
        if self.preview_worker is resolver:
            self.preview_worker = None

    def _preview_resolved(self, resolution: PreviewResolution) -> None:
        self._stop_preview_stream()
        try:
            proxy = PreviewStreamProxy(resolution)
            stream_url = proxy.start()
        except (OSError, RuntimeError) as exc:
            self.preview_page.set_error(str(exc) or "Preview stream could not be started.")
            return
        self.preview_stream_proxy = proxy
        self.preview_page.set_live(resolution.is_live)  # type: ignore[attr-defined]
        source_url = resolution.source_url.strip()
        if source_url:
            self.pages["home"].set_live_source(source_url, resolution.is_live)  # type: ignore[attr-defined]
        self.preview_page.set_stream(stream_url, resolution.mode)

    def _preview_failed(self, message: str) -> None:
        self.preview_page.set_error(message or "Preview source could not be resolved.")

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
        scale = self.scale_factor
        border = round(WINDOW.resize_border * scale)
        title_height = round(WINDOW.title_bar_height * scale)
        inner_width = self.width() - border * 2
        inner_height = self.height() - border * 2
        main_inner_width = round(WINDOW.base_width * scale) - border * 2
        main_inner_width = min(inner_width, max(1, main_inner_width))

        self.frame.setGeometry(border, border, inner_width, inner_height)
        # Do not apply a binary region mask to the frame. QRegion clips are
        # integer-only and visibly staircase the rounded corners. The body and
        # title bar now render their own antialiased rounded edges instead.
        self.frame.clearMask()
        self.body.set_corner_radius(14 * scale)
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

        for page in self.pages.values():
            page.setGeometry(0, 0, main_inner_width, page_height)
            apply_scale = getattr(page, "apply_scale", None)
            if callable(apply_scale):
                apply_scale(scale)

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

        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(build_stylesheet(self.appearance_tokens, scale))

    def resizeEvent(self, event) -> None:
        if self._scale_animation_active:
            overlay = self._scale_transition_overlay
            if overlay is not None:
                overlay.setGeometry(self.rect())
                overlay.raise_()
            super().resizeEvent(event)
            return
        if hasattr(self, "navigation_panel") and self.navigation_panel.isVisible():
            self.navigation_panel.close_panel()
        self._apply_scale()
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
        forbidden = Qt.WindowState.WindowFullScreen | Qt.WindowState.WindowMaximized
        if self.windowState() & forbidden:
            QTimer.singleShot(0, self._restore_from_forbidden_window_state)
        minimized = bool(self.windowState() & Qt.WindowState.WindowMinimized)
        if hasattr(self, "navigation_panel") and minimized and self.navigation_panel.isVisible():
            self.navigation_panel.close_panel()
        super().changeEvent(event)

    def _restore_from_forbidden_window_state(self) -> None:
        if self.windowState() & Qt.WindowState.WindowMinimized:
            return
        self.setWindowState(Qt.WindowState.WindowNoState)
        self._update_size_limits()

    def _install_mouse_tracking(self, widget: QWidget) -> None:
        widget.setMouseTracking(True)
        for child in widget.findChildren(QWidget):
            child.setMouseTracking(True)

    def _restored_scale(self) -> float:
        try:
            value = float(self.settings.value("window/scale", 1.0))
        except (TypeError, ValueError):
            value = 1.0
        return max(WINDOW.min_scale, min(WINDOW.max_scale, value))

    def set_interface_scale(self, scale: float) -> None:
        """Animate one stable window snapshot, then apply the final scale once."""
        scale = max(WINDOW.min_scale, min(WINDOW.max_scale, float(scale)))
        if not self._scale_animation_active and abs(scale - self.scale_factor) < 0.0001:
            return
        if self._scale_animation_active and abs(scale - self._pending_interface_scale) < 0.0001:
            return
        self._start_interface_scale_animation(scale)

    def _target_geometry_for_scale(self, scale: float) -> QRect:
        width, height = self._size_for_scale(scale)
        center = self.geometry().center()
        x = center.x() - width // 2
        y = center.y() - height // 2
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            available = screen.availableGeometry()
            if width >= available.width():
                x = available.left()
            else:
                x = max(available.left(), min(x, available.right() - width + 1))
            if height >= available.height():
                y = available.top()
            else:
                y = max(available.top(), min(y, available.bottom() - height + 1))
        return QRect(x, y, width, height)

    def _start_interface_scale_animation(self, scale: float) -> None:
        if hasattr(self, "navigation_panel") and self.navigation_panel.isVisible():
            self.navigation_panel.close_panel()

        if self._scale_animation is not None:
            self._scale_animation.stop()
            self._scale_animation.deleteLater()
            self._scale_animation = None

        if not self._scale_animation_active:
            overlay = ScaleTransitionOverlay(self)
            overlay.set_snapshot(self.grab())
            overlay.setGeometry(self.rect())
            overlay.show()
            overlay.raise_()
            self._scale_transition_overlay = overlay
            self._scale_animation_active = True
            # Release the fixed-size constraint only for the geometry animation.
            self.setMinimumSize(1, 1)
            self.setMaximumSize(16_777_215, 16_777_215)

        self._pending_interface_scale = scale
        self._pending_interface_geometry = self._target_geometry_for_scale(scale)
        animation = QPropertyAnimation(self, b"geometry", self)
        animation.setDuration(340)
        animation.setStartValue(self.geometry())
        animation.setEndValue(self._pending_interface_geometry)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(
            lambda current=animation: self._finish_interface_scale_animation(current)
        )
        self._scale_animation = animation
        animation.start()

    def _finish_interface_scale_animation(self, animation: QPropertyAnimation) -> None:
        if animation is not self._scale_animation:
            return
        scale = self._pending_interface_scale
        target = self._pending_interface_geometry
        self.scale_factor = scale
        self.settings.setValue("window/scale", scale)
        self.setFixedSize(target.width(), target.height())
        self.setGeometry(target)
        # The expensive geometry and stylesheet pass happens exactly once,
        # while the transition snapshot is still covering the live interface.
        self._apply_scale()
        self._keep_window_on_screen()
        preferences = self.pages.get("preferences")
        if preferences is not None:
            preferences.sync_interface_scale(scale)  # type: ignore[attr-defined]
        self.update()
        QTimer.singleShot(16, lambda current=animation: self._complete_interface_scale_animation(current))

    def _complete_interface_scale_animation(self, animation: QPropertyAnimation) -> None:
        if animation is not self._scale_animation:
            return
        overlay = self._scale_transition_overlay
        if overlay is not None:
            overlay.hide()
            overlay.deleteLater()
        self._scale_transition_overlay = None
        self._scale_animation_active = False
        animation.deleteLater()
        self._scale_animation = None
        self.update()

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
        callback = self.restart_application if action == "restart" else self.close
        self.hide_application_confirmation(on_finished=callback)

    def restart_application(self) -> None:
        self.settings.setValue("window/scale", self.scale_factor)
        self.settings.sync()

        if getattr(sys, "frozen", False):
            command = [sys.executable, *sys.argv[1:]]
        else:
            command = [sys.executable, *sys.argv]

        import subprocess

        subprocess.Popen(command, cwd=os.getcwd())
        QApplication.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._profile_update_active():
            event.ignore()
            return
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self.settings.setValue("window/scale", self.scale_factor)
        self.settings.sync()
        self.pages["home"].shutdown_music()  # type: ignore[attr-defined]
        self.pages["player"].shutdown()  # type: ignore[attr-defined]
        self.preview_page.shutdown()
        if self.preview_worker is not None and self.preview_worker.isRunning():
            self.preview_worker.cancel()
            self.preview_worker.wait(2500)
        self._stop_preview_stream()
        shutil.rmtree(self.paths.temporary, ignore_errors=True)
        if self.source_inspector is not None and self.source_inspector.isRunning():
            self.source_inspector.cancel()
            self.source_inspector.wait(2500)
        if self.download_worker is not None and self.download_worker.isRunning():
            self.download_worker.stop_process_for_shutdown()
            self.download_worker.wait(2500)
        super().closeEvent(event)
