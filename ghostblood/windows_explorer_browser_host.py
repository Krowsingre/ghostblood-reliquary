from __future__ import annotations

"""Reusable Qt host for the Windows ``IExplorerBrowser`` shell control.

The host owns the native Windows Explorer surface used by every Ghostblood file-selection
workflow while keeping Ghostblood workflow routing outside this module.
"""

from pathlib import Path
import ctypes
import sys
import weakref
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, Qt, QTimer, Signal
from PySide6.QtWidgets import QSizePolicy, QWidget
from shiboken6 import isValid as is_qt_object_valid

from .windows_explorer_browser import (
    ShellBrowserSnapshot,
    WindowsExplorerBrowserBridge,
    build_search_ms_uri,
    WindowsExplorerBrowserError,
    is_windows_explorer_browser_available,
    normalize_shell_start_path,
)


class _WindowsShellKeyFilter(QAbstractNativeEventFilter):
    """Intercept Ghostblood navigation accelerators while focus is inside Explorer's HWND tree."""

    WM_KEYDOWN = 0x0100
    WM_KEYUP = 0x0101
    WM_SYSKEYDOWN = 0x0104
    WM_SYSKEYUP = 0x0105
    WM_LBUTTONUP = 0x0202
    WM_RBUTTONUP = 0x0205
    VK_MENU = 0x12
    VK_CONTROL = 0x11
    VK_LEFT = 0x25
    VK_UP = 0x26
    VK_RIGHT = 0x27
    VK_ESCAPE = 0x1B
    VK_F3 = 0x72
    VK_F5 = 0x74
    VK_D = 0x44
    VK_F = 0x46
    VK_L = 0x4C

    def __init__(self, host: "WindowsExplorerBrowserHost"):
        super().__init__()
        self._host_ref = weakref.ref(host)
        self._user32 = ctypes.windll.user32 if sys.platform == "win32" and hasattr(ctypes, "windll") else None
        if self._user32 is not None:
            self._user32.IsChild.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            self._user32.IsChild.restype = ctypes.c_int
            self._user32.GetKeyState.argtypes = [ctypes.c_int]
            self._user32.GetKeyState.restype = ctypes.c_short

    def _modifier_down(self, virtual_key: int) -> bool:
        if self._user32 is None:
            return False
        return bool(int(self._user32.GetKeyState(int(virtual_key))) & 0x8000)

    def nativeEventFilter(self, _event_type, message):  # type: ignore[override]
        # This filter is application-wide, so Qt can call it while a browser host
        # is being torn down and replaced during the attached/detached transition.
        # Keep *all* access to the weakly-referenced QWidget inside the guard. A
        # Python wrapper can briefly outlive its C++ QWidget after deleteLater(),
        # and calling QWidget methods on that stale wrapper raises RuntimeError.
        try:
            host = self._host_ref()
            if host is None or self._user32 is None or not host.isVisible() or not host.is_ready():
                return False
            msg = wintypes.MSG.from_address(int(message))
            message_id = int(msg.message)
            host_hwnd = int(host.winId())
            message_hwnd = int(msg.hWnd or 0)
            if not message_hwnd:
                return False
            if message_hwnd != host_hwnd and not int(
                self._user32.IsChild(ctypes.c_void_p(host_hwnd), ctypes.c_void_p(message_hwnd))
            ):
                return False

            # The Shell's DShellFolderViewEvents subscription is the primary
            # selection-notification path. Native mouse/key-up events provide an
            # immediate secondary trigger for views or namespace extensions that
            # do not expose that automation connection point reliably.
            if message_id in (
                self.WM_KEYUP,
                self.WM_SYSKEYUP,
                self.WM_LBUTTONUP,
                self.WM_RBUTTONUP,
            ):
                QTimer.singleShot(0, host.sync_shell_state_from_native_event)
                return False

            if message_id not in (self.WM_KEYDOWN, self.WM_SYSKEYDOWN):
                return False
            key = int(msg.wParam)
            alt_down = self._modifier_down(self.VK_MENU)
            ctrl_down = self._modifier_down(self.VK_CONTROL)
            action = ""
            if alt_down and not ctrl_down and key == self.VK_LEFT:
                action = "back"
            elif alt_down and not ctrl_down and key == self.VK_RIGHT:
                action = "forward"
            elif alt_down and not ctrl_down and key == self.VK_UP:
                action = "up"
            elif alt_down and not ctrl_down and key == self.VK_D:
                action = "focus_path"
            elif ctrl_down and not alt_down and key == self.VK_L:
                action = "focus_path"
            elif ctrl_down and not alt_down and key == self.VK_F:
                action = "focus_search"
            elif not alt_down and not ctrl_down and key == self.VK_F3:
                action = "focus_search"
            elif not alt_down and not ctrl_down and key == self.VK_F5:
                action = "refresh"
            elif not alt_down and not ctrl_down and key == self.VK_ESCAPE:
                action = "escape"
            if not action:
                return False
            QTimer.singleShot(0, lambda selected_action=action: host.native_shortcut_requested.emit(selected_action))
            return True
        except Exception:
            return False


class WindowsExplorerBrowserHost(QWidget):
    """Qt native child window that owns one Windows ``IExplorerBrowser``."""

    current_location_changed = Signal(str)
    selection_changed = Signal(object)
    ready_changed = Signal(bool)
    host_error = Signal(str)
    native_shortcut_requested = Signal(str)

    def __init__(
        self,
        start_path: str | Path | None = None,
        *,
        multiple: bool = True,
        show_frames: bool = True,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("windowsExplorerBrowserHost")
        self.setAttribute(Qt.WA_NativeWindow, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(320, 220)
        self._start_path = normalize_shell_start_path(start_path) if start_path is not None else None
        self._multiple = bool(multiple)
        self._show_frames = bool(show_frames)
        self._bridge: WindowsExplorerBrowserBridge | None = None
        self._last_snapshot = ShellBrowserSnapshot("", ())
        self._pending_selection_restore: tuple[str, ...] = ()
        self._selection_restore_attempts = 0
        self._initialization_attempted = False
        self._poll_timer = QTimer(self)
        # Polling is now only a lifecycle/location safety net. User selection
        # state is synchronized immediately by Shell events/native interaction.
        self._poll_timer.setInterval(500)
        self._poll_timer.timeout.connect(self._poll_shell_state)
        self._native_key_filter: _WindowsShellKeyFilter | None = None
        self._disposed = False
        if sys.platform == "win32":
            app = QCoreApplication.instance()
            if app is not None:
                self._native_key_filter = _WindowsShellKeyFilter(self)
                app.installNativeEventFilter(self._native_key_filter)
                self.destroyed.connect(self._remove_native_key_filter)

    def start_path(self) -> Path | None:
        return self._start_path

    def is_ready(self) -> bool:
        return self._bridge is not None

    def show_frames(self) -> bool:
        return bool(self._show_frames)

    def restore_selection(self, selected_items: tuple[str, ...] | list[str]) -> None:
        """Queue filesystem selection restoration after the native view is ready."""
        self._queue_selection_restore(selected_items)


    def _queue_selection_restore(self, selected_items: tuple[str, ...] | list[str]) -> None:
        values = tuple(str(value) for value in selected_items if str(value or "").strip())
        self._pending_selection_restore = values
        self._selection_restore_attempts = 0



    def navigate(self, raw_path: str | Path) -> None:
        candidate = normalize_shell_start_path(raw_path)
        self._start_path = candidate
        if self._bridge is None:
            self._ensure_bridge()
            return
        try:
            self._bridge.navigate(candidate)
            QTimer.singleShot(0, self._poll_shell_state)
        except WindowsExplorerBrowserError as exc:
            self.host_error.emit(str(exc))

    def navigate_home(self) -> None:
        """Navigate to Windows Explorer Home instead of a filesystem folder."""
        self._start_path = None
        if self._bridge is None:
            self._ensure_bridge()
            return
        try:
            self._bridge.navigate_home()
            QTimer.singleShot(0, self._poll_shell_state)
        except WindowsExplorerBrowserError as exc:
            self.host_error.emit(str(exc))

    def search(self, query: str, scope_path: str | Path) -> None:
        """Show a Windows Search result folder scoped to ``scope_path``.

        ``search-ms:`` is the same Windows Search protocol Explorer uses for a
        folder-scoped search. The LMS path bar continues to represent the scope
        folder while the native view shows the result set.
        """
        text = str(query or "").strip()
        scope = normalize_shell_start_path(scope_path)
        if not text:
            self.navigate(scope)
            return
        if self._bridge is None:
            self._start_path = scope
            self._ensure_bridge()
            if self._bridge is None:
                return
        parsing_name = build_search_ms_uri(text, scope)
        try:
            self._bridge.navigate_shell_parsing_name(parsing_name)
            QTimer.singleShot(0, self._poll_shell_state)
        except WindowsExplorerBrowserError as exc:
            self.host_error.emit(str(exc))

    def snapshot(self) -> ShellBrowserSnapshot:
        if self._bridge is None:
            return self._last_snapshot
        try:
            self._last_snapshot = self._bridge.snapshot()
        except WindowsExplorerBrowserError as exc:
            self.host_error.emit(str(exc))
        return self._last_snapshot


    def _ensure_bridge(self) -> None:
        if self._disposed:
            return
        if self._bridge is not None or self._initialization_attempted:
            return
        self._initialization_attempted = True
        if not is_windows_explorer_browser_available():
            self.host_error.emit("The Windows Explorer browser requires Windows.")
            self.ready_changed.emit(False)
            return
        try:
            self._bridge = WindowsExplorerBrowserBridge(
                int(self.winId()),
                width=max(1, self.width()),
                height=max(1, self.height()),
                start_path=self._start_path,
                multiple=self._multiple,
                show_frames=self._show_frames,
                selection_changed_callback=self._on_bridge_selection_changed,
            )
        except Exception as exc:
            self._bridge = None
            self.host_error.emit(str(exc))
            self.ready_changed.emit(False)
            return
        self._poll_timer.start()
        self.ready_changed.emit(True)
        self._sync_native_rect()
        QTimer.singleShot(0, self._sync_native_rect)
        QTimer.singleShot(0, self._poll_shell_state)

    def _on_bridge_selection_changed(self) -> None:
        if self._disposed:
            return
        QTimer.singleShot(0, self.sync_shell_state_from_native_event)

    def sync_shell_state_from_native_event(self) -> None:
        """Immediately synchronize location/selection after a native Shell event."""
        if self._disposed or self._bridge is None:
            return
        self._sync_shell_state(emit_unchanged_selection=False)

    def _sync_native_rect(self) -> None:
        if self._disposed:
            return
        bridge = self._bridge
        if bridge is None:
            return
        try:
            bridge.sync_to_parent_client_rect()
        except WindowsExplorerBrowserError as exc:
            self.host_error.emit(str(exc))

    def _poll_shell_state(self) -> None:
        self._sync_shell_state(emit_unchanged_selection=False)

    def _sync_shell_state(self, *, emit_unchanged_selection: bool) -> None:
        if self._disposed:
            return
        bridge = self._bridge
        if bridge is None:
            return
        try:
            bridge.sync_to_parent_client_rect()
            snapshot = bridge.snapshot()
            # Navigation creates a new Shell view. Attach the documented
            # DShellFolderViewEvents sink as soon as that view can supply it.
            bridge.ensure_selection_change_events()
        except Exception as exc:
            self.host_error.emit(str(exc))
            return

        if self._pending_selection_restore and snapshot.current_location:
            self._selection_restore_attempts += 1
            try:
                restored = bridge.select_paths(self._pending_selection_restore)
            except WindowsExplorerBrowserError as exc:
                self.host_error.emit(str(exc))
                restored = 0
            if restored:
                snapshot = bridge.snapshot()
            wanted = {str(value).casefold() for value in self._pending_selection_restore}
            actual = {str(value).casefold() for value in snapshot.selected_items}
            if wanted.issubset(actual) or self._selection_restore_attempts >= 12:
                self._pending_selection_restore = ()
                self._selection_restore_attempts = 0

        previous = self._last_snapshot
        self._last_snapshot = snapshot
        if snapshot.current_location != previous.current_location:
            self.current_location_changed.emit(snapshot.current_location)
        if emit_unchanged_selection or snapshot.selected_items != previous.selected_items:
            self.selection_changed.emit(list(snapshot.selected_items))

    def refresh(self) -> None:
        bridge = self._bridge
        if bridge is None:
            return
        try:
            bridge.refresh()
            QTimer.singleShot(0, self._poll_shell_state)
        except WindowsExplorerBrowserError as exc:
            self.host_error.emit(str(exc))

    def _remove_native_key_filter(self, *_args) -> None:
        native_filter = self._native_key_filter
        self._native_key_filter = None
        if native_filter is None:
            return
        app = QCoreApplication.instance()
        if app is not None:
            try:
                app.removeNativeEventFilter(native_filter)
            except RuntimeError:
                pass

    def dispose_host(self) -> None:
        """Synchronously and idempotently release native hooks and COM state."""
        if self._disposed:
            return
        self._disposed = True
        self._remove_native_key_filter()
        self.close_host()

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        QTimer.singleShot(0, self._ensure_bridge)
        QTimer.singleShot(0, self._sync_native_rect)

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        QTimer.singleShot(0, self._sync_native_rect)

    def close_host(self) -> None:
        timer = getattr(self, "_poll_timer", None)
        if timer is not None and is_qt_object_valid(timer):
            try:
                timer.stop()
            except RuntimeError:
                pass
        bridge = self._bridge
        self._bridge = None
        if bridge is not None:
            bridge.close()
        if self._initialization_attempted and is_qt_object_valid(self):
            try:
                self.ready_changed.emit(False)
            except RuntimeError:
                pass

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.dispose_host()
        super().closeEvent(event)
