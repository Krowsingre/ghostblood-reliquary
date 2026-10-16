from __future__ import annotations

"""Opaque owned viewport for Ghostblood's embedded Windows Explorer.

Ghostblood's main window is frameless and translucent, while the known-good
Course Builder ``IExplorerBrowser`` host requires a conventional opaque native
composition surface. Explorer therefore lives in a tiny frameless ``Qt.Tool``
window owned by ``GhostbloodWindow`` and aligned over the function-bar browser
placeholder.

The viewport owns exactly one ``WindowsExplorerBrowserHost`` and contains no
download workflow logic.
"""

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QWidget

from .windows_explorer_browser_host import WindowsExplorerBrowserHost


class WindowsExplorerViewportWindow(QWidget):
    """Opaque frameless owned window containing the Course Builder host."""

    def __init__(
        self,
        start_path: str | Path | None,
        *,
        owner: QWidget,
        multiple: bool = False,
        show_frames: bool = True,
    ) -> None:
        # Qt.Tool creates a top-level tool window even with a QWidget parent. On
        # Windows that parent becomes the native owner rather than the child
        # parent. This keeps Explorer out of Ghostblood's translucent HWND
        # child-composition path and out of the taskbar while preserving owner
        # minimize/restore and lifetime behavior.
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        super().__init__(owner, flags)
        self.setObjectName("GhostbloodExplorerViewportWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, palette.color(QPalette.ColorRole.Base))
        self.setPalette(palette)

        self._host = WindowsExplorerBrowserHost(
            start_path,
            multiple=multiple,
            show_frames=show_frames,
            parent=self,
        )
        self._host.setObjectName("GhostbloodOwnedExplorerHost")
        # Keep the Course Builder implementation unchanged. Only its dialog-size
        # presentation minimum is relaxed for Ghostblood's shallower viewport.
        self._host.setMinimumSize(1, 1)
        self._host.setGeometry(self.rect())
        self._owner = owner

    def explorer_host(self) -> WindowsExplorerBrowserHost:
        return self._host

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._host.setGeometry(self.rect())

    def _sync_transient_owner(self) -> None:
        owner_handle = self._owner.windowHandle()
        viewport_handle = self.windowHandle()
        if owner_handle is not None and viewport_handle is not None:
            viewport_handle.setTransientParent(owner_handle)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._sync_transient_owner()
        self._host.setGeometry(self.rect())
        self._host.show()
        self._host.raise_()

    def hideEvent(self, event) -> None:  # type: ignore[override]
        self._host.hide()
        super().hideEvent(event)

    def dispose_viewport(self) -> None:
        self._host.hide()
        self._host.dispose_host()
        self.hide()
