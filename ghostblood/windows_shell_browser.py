from __future__ import annotations

"""Ghostblood adapter for the known-good Course Builder ExplorerBrowser host.

The visible ``WindowsShellFolderBrowser`` remains a normal Qt placeholder inside
Ghostblood's function bar. On Windows, the proven Course Builder Explorer host
lives inside a small opaque, frameless tool window owned by ``GhostbloodWindow``.
That owned viewport is aligned over this placeholder in global coordinates.

This keeps Explorer outside Ghostblood's translucent top-level child-composition
path and outside its ``QGraphicsEffect`` subtrees while preserving the working
Course Builder host and COM bridge unchanged.
"""

import ctypes
import os
from pathlib import Path

from PySide6.QtCore import QDir, QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtWidgets import QAbstractItemView, QFileSystemModel, QTreeView, QWidget

from .windows_explorer_browser import WindowsExplorerBrowserError
from .windows_explorer_browser_host import WindowsExplorerBrowserHost
from .windows_explorer_viewport import WindowsExplorerViewportWindow


_THIS_PC_PARSING_NAME = "::{20D04FE0-3AEA-1069-A2D8-08002B30309D}"


class WindowsShellFolderBrowser(QWidget):
    """Function-bar placeholder for the owned opaque Explorer viewport.

    This widget itself never becomes native. It defines the browser rectangle
    inside ``DownloadLocationBar`` and supplies the non-Windows/failure fallback.
    On Windows the real Explorer host is a child of an opaque owned viewport
    window, not a child of Ghostblood's translucent top-level HWND.
    """

    folder_changed = Signal(str)
    destination_candidate_changed = Signal(str)
    native_availability_changed = Signal(bool)
    navigation_state_changed = Signal(bool, bool, bool)
    path_focus_requested = Signal()
    escape_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("WindowsShellFolderBrowser")
        self.setAutoFillBackground(False)

        self._current_path = Path.home()
        self._native_host: WindowsExplorerBrowserHost | None = None
        self._native_viewport: WindowsExplorerViewportWindow | None = None
        self._native_attempted = False
        self._native_ready = False
        self._native_error = ""
        self._shutting_down = False
        self._disposed = False
        self._geometry_watchers: list[QWidget] = []
        self._geometry_sync_pending = False

        self._history: list[Path] = [self._current_path]
        self._history_index = 0
        self._selected_candidate: Path | None = None
        self._virtual_location = ""

        self._fallback_model = QFileSystemModel(self)
        self._fallback_model.setFilter(
            QDir.Filter.AllDirs | QDir.Filter.NoDotAndDotDot | QDir.Filter.Drives
        )
        self._fallback_model.setRootPath("")
        self._fallback = QTreeView(self)
        self._fallback.setObjectName("WindowsShellFolderFallback")
        self._fallback.setModel(self._fallback_model)
        self._fallback.setHeaderHidden(True)
        self._fallback.setRootIsDecorated(True)
        self._fallback.setAnimated(True)
        self._fallback.setUniformRowHeights(True)
        self._fallback.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._fallback.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        for column in range(1, 4):
            self._fallback.hideColumn(column)
        self._fallback.clicked.connect(self._fallback_selected)
        self._fallback.doubleClicked.connect(self._fallback_activated)
        self._set_fallback_root(self._current_path)

        if os.name == "nt":
            # Do not show the Qt tree behind the expected native surface while
            # the Course Builder host is being created.  It is restored only if
            # native initialization reports a real failure.
            self._fallback.hide()

        # The visible Explorer surface is an owned top-level viewport while this
        # placeholder sits several Qt ancestors deeper. Watch the whole ancestor
        # chain so a card recenter, scale/layout pass, page show/hide, or
        # function-bar animation cannot leave that viewport at stale coordinates.
        self._refresh_geometry_watchers()

    # ------------------------------------------------------------------
    # Diagnostics / compatibility surface used by Ghostblood tests.
    # ------------------------------------------------------------------
    def native_active(self) -> bool:
        host = self._native_host
        return bool(host is not None and self._native_ready and host.is_ready())

    def native_host_hwnd(self) -> int:
        host = self._native_host
        if host is None or not self._native_ready:
            return 0
        try:
            return int(host.winId())
        except RuntimeError:
            return 0

    def native_parent_hwnd(self) -> int:
        hwnd = self.native_host_hwnd()
        if not hwnd or os.name != "nt" or not hasattr(ctypes, "windll"):
            return 0
        user32 = ctypes.windll.user32
        user32.GetParent.argtypes = [ctypes.c_void_p]
        user32.GetParent.restype = ctypes.c_void_p
        return int(user32.GetParent(ctypes.c_void_p(hwnd)) or 0)

    def native_host_geometry(self) -> tuple[int, int, int, int]:
        host = self._native_host
        if host is None:
            return (0, 0, 0, 0)
        geometry = host.geometry()
        return (geometry.x(), geometry.y(), geometry.width(), geometry.height())

    def native_viewport_hwnd(self) -> int:
        viewport = self._native_viewport
        if viewport is None:
            return 0
        try:
            return int(viewport.winId())
        except RuntimeError:
            return 0

    def native_viewport_geometry(self) -> tuple[int, int, int, int]:
        viewport = self._native_viewport
        if viewport is None:
            return (0, 0, 0, 0)
        geometry = viewport.geometry()
        return (geometry.x(), geometry.y(), geometry.width(), geometry.height())

    def native_viewport_owner_hwnd(self) -> int:
        hwnd = self.native_viewport_hwnd()
        if not hwnd or os.name != "nt" or not hasattr(ctypes, "windll"):
            return 0
        user32 = ctypes.windll.user32
        user32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user32.GetWindow.restype = ctypes.c_void_p
        GW_OWNER = 4
        return int(user32.GetWindow(ctypes.c_void_p(hwnd), GW_OWNER) or 0)

    def native_view_available(self) -> bool:
        host = self._native_host
        bridge = getattr(host, "_bridge", None) if host is not None else None
        if bridge is None:
            return False
        view = None
        try:
            view = bridge._get_current_folder_view()
            return bool(view is not None and view.value)
        except Exception:
            return False
        finally:
            if view is not None:
                try:
                    bridge._release_interface(view)
                except Exception:
                    pass

    def native_shell_view_hwnd(self) -> int:
        """Return Explorer's SHELLDLL_DefView child for native validation."""
        host_hwnd = self.native_host_hwnd()
        if not host_hwnd or os.name != "nt" or not hasattr(ctypes, "windll"):
            return 0
        user32 = ctypes.windll.user32
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        user32.EnumChildWindows.argtypes = [ctypes.c_void_p, WNDENUMPROC, ctypes.c_void_p]
        user32.EnumChildWindows.restype = ctypes.c_bool
        user32.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
        user32.GetClassNameW.restype = ctypes.c_int
        found = 0

        @WNDENUMPROC
        def visit(hwnd, _lparam):
            nonlocal found
            buffer = ctypes.create_unicode_buffer(256)
            if user32.GetClassNameW(hwnd, buffer, len(buffer)) and buffer.value == "SHELLDLL_DefView":
                found = int(hwnd)
                return False
            return True

        user32.EnumChildWindows(ctypes.c_void_p(host_hwnd), visit, None)
        return int(found)

    def native_error(self) -> str:
        return str(self._native_error or "")

    def native_host_visible(self) -> bool:
        host = self._native_host
        if host is None:
            return False
        viewport = self._native_viewport
        if viewport is not None:
            return bool(viewport.isVisible() and host.isVisibleTo(viewport))
        return bool(host.isVisible())

    def navigation_state(self) -> tuple[bool, bool, bool]:
        # "This PC" is a Shell-only virtual surface, not a valid download
        # destination. Treat it as one transient navigation step so Back returns
        # to the filesystem folder that remains the canonical destination.
        can_back = bool(self._virtual_location) or self._history_index > 0
        can_forward = (not self._virtual_location) and self._history_index < len(self._history) - 1
        can_up = (not self._virtual_location) and self._current_path.parent != self._current_path
        return (can_back, can_forward, can_up)

    def sync_native_host_geometry(self) -> None:
        """Synchronize the top-level native host now and once after Qt settles."""
        if self._disposed:
            return
        self._sync_native_host_geometry()
        self._schedule_native_host_geometry_sync()

    # ------------------------------------------------------------------
    # Folder-selection contract used by DownloadLocationBar.
    # ------------------------------------------------------------------
    def current_path(self) -> str:
        return str(self._current_path)

    def selected_path(self) -> str:
        selected_candidate = self._selected_candidate
        if selected_candidate is not None:
            try:
                if selected_candidate.exists() and selected_candidate.is_dir():
                    return str(selected_candidate)
            except OSError:
                pass
        host = self._native_host
        if self.native_active() and host is not None:
            try:
                selected = tuple(host.snapshot().selected_items)
            except Exception:
                selected = ()
            if len(selected) == 1:
                candidate = Path(selected[0])
                if candidate.exists() and candidate.is_dir():
                    return str(candidate)
        return str(self._current_path)

    def navigate(self, value: str | Path) -> bool:
        raw = str(value or "").strip().strip('"')
        if not raw:
            return False
        candidate = Path(raw).expanduser()
        if candidate.exists() and candidate.is_file():
            candidate = candidate.parent
        if not candidate.exists() or not candidate.is_dir():
            return False
        candidate = candidate.resolve(strict=False)
        self._virtual_location = ""
        self._record_history(candidate)
        self._current_path = candidate
        self._selected_candidate = None
        self._emit_navigation_state()

        if os.name == "nt":
            host = self._ensure_native_host()
            if host is not None:
                # Preserve Course Builder's lifecycle: a newly-created native
                # host initializes Explorer from its constructor start path on
                # showEvent.  Do not force COM creation while the placeholder
                # is still hidden during DownloadLocationBar construction.
                if not host.isVisible() and not host.is_ready():
                    self._sync_native_host_geometry()
                    return True
                try:
                    host.navigate(candidate)
                    self._sync_native_host_geometry()
                    return True
                except Exception as exc:
                    self._native_error = f"{type(exc).__name__}: {exc}"
                    self._show_fallback_after_native_failure()
                    return False

        self._set_fallback_root(candidate)
        self.folder_changed.emit(str(candidate))
        return True

    def navigate_home(self) -> None:
        self.navigate(Path.home())

    def navigate_up(self) -> None:
        parent = self._current_path.parent
        if parent != self._current_path:
            self.navigate(parent)

    def navigate_back(self) -> bool:
        if self._virtual_location:
            self._virtual_location = ""
            result = self._navigate_history_entry(self._current_path)
            self._emit_navigation_state()
            return result
        if self._history_index <= 0:
            self._emit_navigation_state()
            return False
        self._history_index -= 1
        result = self._navigate_history_entry(self._history[self._history_index])
        self._emit_navigation_state()
        return result

    def navigate_forward(self) -> bool:
        if self._history_index >= len(self._history) - 1:
            self._emit_navigation_state()
            return False
        self._history_index += 1
        result = self._navigate_history_entry(self._history[self._history_index])
        self._emit_navigation_state()
        return result

    def navigate_roots(self) -> None:
        # This PC is useful for choosing drives but it must never replace the
        # canonical filesystem destination with a virtual Shell parsing name.
        self._virtual_location = "roots"
        self._selected_candidate = None
        self._emit_navigation_state()
        host = self._ensure_native_host() if os.name == "nt" else None
        bridge = getattr(host, "_bridge", None) if host is not None else None
        if bridge is not None:
            try:
                bridge.navigate_shell_parsing_name(_THIS_PC_PARSING_NAME)
                QTimer.singleShot(0, host.sync_shell_state_from_native_event)
                return
            except WindowsExplorerBrowserError as exc:
                self._native_error = str(exc)
        self._fallback.setRootIndex(self._fallback_model.index(""))
        self._fallback.show()

    def focus_browser(self) -> None:
        host = self._native_host
        if self.native_active() and host is not None:
            host.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self._fallback.setFocus(Qt.FocusReason.OtherFocusReason)

    # ------------------------------------------------------------------
    # Owned opaque Explorer viewport lifecycle.
    # ------------------------------------------------------------------
    def _ensure_native_host(self) -> WindowsExplorerBrowserHost | None:
        if os.name != "nt" or self._shutting_down or self._disposed:
            return None
        # Once native initialization has genuinely failed, keep the fallback
        # authoritative for the lifetime of this location-state placeholder.
        if self._native_attempted and self._native_error and not self._native_ready:
            return None
        host = self._native_host
        if host is not None:
            return host
        top = self.window()
        if top is None or top is self:
            return None

        self._native_attempted = True
        self._native_error = ""

        viewport = WindowsExplorerViewportWindow(
            self._current_path,
            owner=top,
            multiple=False,
            show_frames=True,
        )
        host = viewport.explorer_host()
        self._native_viewport = viewport

        host.current_location_changed.connect(self._native_location_changed)
        host.selection_changed.connect(self._native_selection_changed)
        host.ready_changed.connect(self._native_ready_changed)
        host.host_error.connect(self._native_host_error)
        host.native_shortcut_requested.connect(self._native_shortcut_requested)
        self._native_host = host
        self._sync_native_host_geometry()
        if self.isVisible():
            viewport.show()
            viewport.raise_()
        return host

    def _sync_native_host_geometry(self) -> None:
        host = self._native_host
        if host is None or self._disposed:
            return
        top = self.window()
        if top is None:
            return
        try:
            visible_here = bool(
                self.width() > 0
                and self.height() > 0
                and top.isVisible()
                and self.isVisibleTo(top)
            )
            if self._native_error and not self._native_ready:
                visible_here = False

            viewport = self._native_viewport
            if viewport is None:
                return
            if not visible_here:
                viewport.hide()
                return

            point = self.mapToGlobal(QPoint(0, 0))
            target = (point.x(), point.y(), max(1, self.width()), max(1, self.height()))
            current = viewport.geometry()
            if (current.x(), current.y(), current.width(), current.height()) != target:
                viewport.setGeometry(*target)

            host.setGeometry(viewport.rect())
            if not viewport.isVisible():
                viewport.show()
                viewport.raise_()
            if not host.isVisible():
                host.show()
                host.raise_()
        except RuntimeError:
            return

    def _schedule_native_host_geometry_sync(self) -> None:
        if self._disposed or self._geometry_sync_pending:
            return
        self._geometry_sync_pending = True
        QTimer.singleShot(0, self._flush_native_host_geometry_sync)

    def _flush_native_host_geometry_sync(self) -> None:
        self._geometry_sync_pending = False
        if self._disposed:
            return
        self._sync_native_host_geometry()

    def _refresh_geometry_watchers(self) -> None:
        self._remove_geometry_watchers()
        if self._disposed:
            return
        current = self.parentWidget()
        while current is not None:
            try:
                current.installEventFilter(self)
            except RuntimeError:
                break
            self._geometry_watchers.append(current)
            next_parent = current.parentWidget()
            if next_parent is None:
                break
            current = next_parent

    def _remove_geometry_watchers(self) -> None:
        watchers = self._geometry_watchers
        self._geometry_watchers = []
        for widget in watchers:
            try:
                widget.removeEventFilter(self)
            except RuntimeError:
                pass

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if watched in self._geometry_watchers:
            event_type = event.type()
            if event_type in {
                QEvent.Type.Move,
                QEvent.Type.Resize,
                QEvent.Type.Show,
                QEvent.Type.Hide,
                QEvent.Type.ShowToParent,
                QEvent.Type.HideToParent,
                QEvent.Type.LayoutRequest,
                QEvent.Type.WindowStateChange,
            }:
                if event_type in {QEvent.Type.Hide, QEvent.Type.HideToParent}:
                    viewport = self._native_viewport
                    if viewport is not None:
                        viewport.hide()
                self._schedule_native_host_geometry_sync()
        return False

    def _native_ready_changed(self, ready: bool) -> None:
        if self._shutting_down:
            return
        self._native_ready = bool(ready)
        if ready:
            self._native_error = ""
            self._fallback.hide()
            self.sync_native_host_geometry()
            # If This PC was requested while the Course Builder host was still
            # initializing, honor that request once the bridge is available.
            if self._virtual_location == "roots":
                host = self._native_host
                bridge = getattr(host, "_bridge", None) if host is not None else None
                if bridge is not None:
                    try:
                        bridge.navigate_shell_parsing_name(_THIS_PC_PARSING_NAME)
                        QTimer.singleShot(0, host.sync_shell_state_from_native_event)
                    except WindowsExplorerBrowserError as exc:
                        self._native_error = str(exc)
                        self._show_fallback_after_native_failure()
                        return
            self._emit_navigation_state()
            self.native_availability_changed.emit(True)
            return
        if self._native_host is not None and self._native_attempted:
            self.native_availability_changed.emit(False)

    def _native_host_error(self, message: str) -> None:
        if self._shutting_down:
            return
        self._native_error = str(message or "Windows Explorer browser initialization failed.")
        self._show_fallback_after_native_failure()

    def _show_fallback_after_native_failure(self) -> None:
        viewport = self._native_viewport
        if viewport is not None:
            viewport.hide()
        host = self._native_host
        if host is not None:
            host.hide()
        self._native_ready = False
        self._set_fallback_root(self._current_path)
        self._fallback.show()
        self.native_availability_changed.emit(False)

    def _native_location_changed(self, value: str) -> None:
        raw = str(value or "").strip()
        if not raw:
            return
        candidate = Path(raw)
        if not candidate.exists() or not candidate.is_dir():
            return
        candidate = candidate.resolve(strict=False)
        self._virtual_location = ""
        self._record_history(candidate)
        self._current_path = candidate
        self._selected_candidate = None
        self.folder_changed.emit(str(candidate))
        self._emit_navigation_state()

    def _native_selection_changed(self, values: object) -> None:
        selected = list(values or [])
        if len(selected) == 1:
            candidate = Path(str(selected[0])).expanduser()
            try:
                if candidate.exists() and candidate.is_dir():
                    candidate = candidate.resolve(strict=False)
                    self._selected_candidate = candidate
                    self.destination_candidate_changed.emit(str(candidate))
                    return
            except OSError:
                pass
        # Clearing a folder selection returns the live destination candidate to
        # the currently displayed filesystem folder.
        self._selected_candidate = None
        self.destination_candidate_changed.emit(str(self._current_path))

    def _native_shortcut_requested(self, action: str) -> None:
        if action == "back":
            self.navigate_back()
        elif action == "forward":
            self.navigate_forward()
        elif action == "up":
            self.navigate_up()
        elif action == "refresh":
            host = self._native_host
            if host is not None:
                host.refresh()
        elif action == "focus_path":
            self.path_focus_requested.emit()
        elif action == "escape":
            self.escape_requested.emit()

    def _emit_navigation_state(self) -> None:
        self.navigation_state_changed.emit(*self.navigation_state())

    def _record_history(self, candidate: Path) -> None:
        if self._history and self._history[self._history_index] == candidate:
            return
        if self._history_index < len(self._history) - 1:
            self._history = self._history[: self._history_index + 1]
        self._history.append(candidate)
        self._history_index = len(self._history) - 1

    def _navigate_history_entry(self, candidate: Path) -> bool:
        self._virtual_location = ""
        self._current_path = candidate
        self._selected_candidate = None
        if os.name == "nt":
            host = self._ensure_native_host()
            if host is not None:
                try:
                    host.navigate(candidate)
                    self._sync_native_host_geometry()
                    return True
                except Exception as exc:
                    self._native_error = f"{type(exc).__name__}: {exc}"
                    self._show_fallback_after_native_failure()
                    return False
        self._set_fallback_root(candidate)
        self.folder_changed.emit(str(candidate))
        return True

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._refresh_geometry_watchers()
        if os.name == "nt":
            QTimer.singleShot(0, self._activate_native_after_show)
            self._schedule_native_host_geometry_sync()
        else:
            self._fallback.show()

    def _activate_native_after_show(self) -> None:
        if not self.isVisible() or self._shutting_down:
            return
        host = self._ensure_native_host()
        if host is not None:
            self.sync_native_host_geometry()

    def hideEvent(self, event) -> None:
        viewport = self._native_viewport
        if viewport is not None:
            viewport.hide()
        super().hideEvent(event)

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        self.sync_native_host_geometry()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fallback.setGeometry(self.rect())
        self.sync_native_host_geometry()

    def closeEvent(self, event) -> None:
        self.shutdown()
        super().closeEvent(event)

    def shutdown(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        self._geometry_sync_pending = False
        self._remove_geometry_watchers()
        host = self._native_host
        viewport = self._native_viewport
        self._native_host = None
        self._native_viewport = None
        self._native_ready = False
        self._shutting_down = True
        try:
            if viewport is not None:
                viewport.dispose_viewport()
                viewport.setParent(None)
                viewport.deleteLater()
            elif host is not None:
                # Defensive fallback for a partially-created viewport.
                host.hide()
                host.dispose_host()
                host.setParent(None)
                host.deleteLater()
        finally:
            self._shutting_down = False

    # ------------------------------------------------------------------
    # Qt fallback.
    # ------------------------------------------------------------------
    def _set_fallback_root(self, candidate: Path) -> None:
        index = self._fallback_model.index(str(candidate))
        if index.isValid():
            self._fallback.setRootIndex(index)
            self._fallback.setCurrentIndex(index)

    def _fallback_selected(self, index) -> None:
        candidate = Path(self._fallback_model.filePath(index))
        if candidate.exists() and candidate.is_dir():
            candidate = candidate.resolve(strict=False)
            self._selected_candidate = candidate
            self.destination_candidate_changed.emit(str(candidate))

    def _fallback_activated(self, index) -> None:
        candidate = Path(self._fallback_model.filePath(index))
        if candidate.exists() and candidate.is_dir():
            self.navigate(candidate)
