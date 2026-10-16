"""Edge rail of sigils for switching between the unlocked functions.

The rail is a small frameless strip that sits just outside the left side of the
main window (or the right side when the screen has no room). It is owned by
that window, so it moves, minimizes and closes with it and has no taskbar
entry of its own. It is hidden at every launch and is revealed by the handle on
the window's edge or by Ctrl+Shift+R.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QAbstractButton, QApplication, QWidget

RAIL_WIDTH = 64
HANDLE_WIDTH = 16
SIGIL_SIZE = 44
EDGE_MARGIN = 18
GLYPH_COLOR = QColor(232, 220, 208)
LABELS = {
    "download": "Download",
    "convert": "Convert",
    "transfer": "Transfer",
    "search": "Search",
}


def sigil_positions(count: int, height: int, size: int, margin: int = EDGE_MARGIN) -> list[int]:
    """Top edge of each sigil: one is centred, more are spread evenly end to end."""
    if count <= 0:
        return []
    if count == 1:
        return [round((height - size) / 2)]
    top = margin
    bottom = max(top, height - margin - size)
    step = (bottom - top) / (count - 1)
    return [round(top + step * index) for index in range(count)]


def ordered_modes(saved: Iterable[str], available: Iterable[str], canonical: Iterable[str]) -> list[str]:
    """Unlock order: remembered modes first, new ones after; Download is always first."""
    available_set = set(available) | {"download"}
    order = ["download"]
    for mode in saved:
        if mode in available_set and mode not in order:
            order.append(mode)
    for mode in canonical:
        if mode in available_set and mode not in order:
            order.append(mode)
    return order


class SigilButton(QAbstractButton):
    """One round stone with a painted glyph."""

    def __init__(self, mode: str, parent: QWidget) -> None:
        super().__init__(parent)
        self.mode = mode
        self.selected = False
        self._dark = QPixmap()
        self._red = QPixmap()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        label = LABELS.get(mode, mode.title())
        self.setToolTip(label)
        self.setAccessibleName(f"{label} function")
        self.setCheckable(False)

    def set_textures(self, dark: QPixmap, red: QPixmap) -> None:
        self._dark = dark
        self._red = red
        self.update()

    def set_selected(self, value: bool) -> None:
        self.selected = bool(value)
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(SIGIL_SIZE, SIGIL_SIZE)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        clip = QPainterPath()
        clip.addEllipse(rect)
        painter.setClipPath(clip)
        texture = self._red if self.selected else self._dark
        if not texture.isNull():
            painter.drawPixmap(rect.toRect(), texture)
        else:
            painter.fillRect(rect, QColor(150, 38, 38) if self.selected else QColor(46, 40, 38))
        if self.underMouse() and not self.selected:
            painter.fillRect(rect, QColor(255, 255, 255, 22))
        painter.setClipping(False)
        ring = QColor(18, 14, 13, 200)
        if self.hasFocus():
            ring = QColor(232, 220, 208, 230)
        painter.setPen(QPen(ring, 1.6))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(rect)
        self._draw_glyph(painter, rect)

    def _draw_glyph(self, painter: QPainter, rect: QRectF) -> None:
        pen = QPen(GLYPH_COLOR, max(1.8, rect.width() * 0.055))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = rect.center().x(), rect.center().y()
        u = rect.width() / 44.0
        if self.mode == "download":
            painter.drawLine(QPointF(cx, cy - 11 * u), QPointF(cx, cy + 6 * u))
            painter.drawPolyline([QPointF(cx - 7 * u, cy - 1 * u), QPointF(cx, cy + 7 * u), QPointF(cx + 7 * u, cy - 1 * u)])
            painter.drawLine(QPointF(cx - 10 * u, cy + 12 * u), QPointF(cx + 10 * u, cy + 12 * u))
        elif self.mode == "convert":
            box = QRectF(cx - 10 * u, cy - 10 * u, 20 * u, 20 * u)
            painter.drawArc(box, 40 * 16, 250 * 16)
            painter.drawPolyline([QPointF(cx + 11 * u, cy - 9 * u), QPointF(cx + 9 * u, cy - 2 * u), QPointF(cx + 2 * u, cy - 5 * u)])
        elif self.mode == "transfer":
            painter.drawLine(QPointF(cx - 11 * u, cy - 5 * u), QPointF(cx + 11 * u, cy - 5 * u))
            painter.drawPolyline([QPointF(cx + 6 * u, cy - 10 * u), QPointF(cx + 11 * u, cy - 5 * u), QPointF(cx + 6 * u, cy)])
            painter.drawLine(QPointF(cx + 11 * u, cy + 6 * u), QPointF(cx - 11 * u, cy + 6 * u))
            painter.drawPolyline([QPointF(cx - 6 * u, cy + 1 * u), QPointF(cx - 11 * u, cy + 6 * u), QPointF(cx - 6 * u, cy + 11 * u)])
        elif self.mode == "search":
            painter.drawEllipse(QPointF(cx - 2 * u, cy - 2 * u), 8 * u, 8 * u)
            painter.drawLine(QPointF(cx + 4 * u, cy + 4 * u), QPointF(cx + 11 * u, cy + 11 * u))
        else:
            painter.drawEllipse(QPointF(cx, cy), 7 * u, 7 * u)


class RailHandle(QAbstractButton):
    """Slim tab on the edge of the window that opens and closes the rail."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.points_right = True
        self._glow = 0.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setToolTip("Functions (Ctrl+Shift+R)")
        self.setAccessibleName("Show or hide the function sigils")
        self._pulse = QVariantAnimation(self)
        self._pulse.setStartValue(0.0)
        self._pulse.setKeyValueAt(0.5, 1.0)
        self._pulse.setEndValue(0.0)
        self._pulse.setDuration(1100)
        self._pulse.setLoopCount(6)
        self._pulse.valueChanged.connect(self._set_glow)
        self._pulse.finished.connect(lambda: self._set_glow(0.0))

    def _set_glow(self, value) -> None:
        self._glow = float(value)
        self.update()

    def pulse(self) -> None:
        self._pulse.stop()
        self._pulse.start()

    def stop_pulse(self) -> None:
        self._pulse.stop()
        self._set_glow(0.0)

    def pulsing(self) -> bool:
        return self._pulse.state() == QVariantAnimation.State.Running

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        base = QColor(46, 40, 38, 235)
        red = QColor(168, 40, 40, 245)
        mix = self._glow
        colour = QColor(
            round(base.red() + (red.red() - base.red()) * mix),
            round(base.green() + (red.green() - base.green()) * mix),
            round(base.blue() + (red.blue() - base.blue()) * mix),
            240,
        )
        path = QPainterPath()
        path.addRoundedRect(rect, 6, 6)
        painter.fillPath(path, colour)
        if self.underMouse():
            painter.fillPath(path, QColor(255, 255, 255, 24))
        painter.setPen(QPen(GLYPH_COLOR, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        cx, cy = rect.center().x(), rect.center().y()
        direction = 1 if self.points_right else -1
        painter.drawPolyline([
            QPointF(cx - 2 * direction, cy - 5),
            QPointF(cx + 2 * direction, cy),
            QPointF(cx - 2 * direction, cy + 5),
        ])


class SigilRail(QWidget):
    """Frameless strip of sigils owned by the main window."""

    mode_requested = Signal(str)
    order_changed = Signal(list)
    open_changed = Signal(bool)

    def __init__(self, host: QWidget, canonical: Iterable[str], saved_order: Iterable[str] = ()) -> None:
        super().__init__(host)
        self.setObjectName("SigilRail")
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._host = host
        self._canonical = tuple(canonical)
        self._saved = list(saved_order)
        self._order: list[str] = ["download"]
        self._buttons: dict[str, SigilButton] = {}
        self._animations: list[QPropertyAnimation] = []
        self._open = False
        self._page_active = True
        self._baseline = False
        self._side = "left"
        self._scale = 1.0
        self._current = "download"
        self._dark = QPixmap()
        self._red = QPixmap()
        self.handle = RailHandle(self)
        self.handle.clicked.connect(self.toggle)
        host.installEventFilter(self)
        self.hide()

    # -- public state ---------------------------------------------------------
    @property
    def modes(self) -> list[str]:
        return list(self._order)

    @property
    def is_open(self) -> bool:
        return self._open

    @property
    def side(self) -> str:
        return self._side

    def button(self, mode: str) -> SigilButton | None:
        return self._buttons.get(mode)

    def set_textures(self, dark_path: Path, red_path: Path) -> None:
        self._dark = QPixmap(str(dark_path))
        self._red = QPixmap(str(red_path))
        for button in self._buttons.values():
            button.set_textures(self._dark, self._red)

    def set_scale(self, scale: float) -> None:
        self._scale = max(0.6, float(scale))
        self.follow()

    def set_available(self, modes: Iterable[str]) -> None:
        previous = list(self._order)
        order = ordered_modes(self._saved, modes, self._canonical)
        added = [mode for mode in order if mode not in previous]
        for mode in list(self._buttons):
            if mode not in order:
                self._buttons.pop(mode).deleteLater()
        for mode in order:
            if mode not in self._buttons:
                button = SigilButton(mode, self)
                button.set_textures(self._dark, self._red)
                button.clicked.connect(lambda _c=False, m=mode: self.mode_requested.emit(m))
                self._buttons[mode] = button
        self._order = order
        self._saved = list(order)
        if order != previous:
            self.order_changed.emit(list(order))
        announce = self._baseline and any(mode != "download" for mode in added)
        self._baseline = True
        self.set_current(self._current)
        self.follow(animate=self.isVisible())
        if announce and not self._open:
            self.handle.pulse()

    def set_current(self, mode: str) -> None:
        self._current = mode
        for key, button in self._buttons.items():
            button.set_selected(key == mode)

    def set_page_active(self, active: bool) -> None:
        self._page_active = bool(active)
        self.follow()

    def toggle(self) -> None:
        self.set_open(not self._open)

    def set_open(self, value: bool) -> None:
        value = bool(value) and self._wanted()
        if value == self._open:
            return
        self._open = value
        if value:
            self.handle.stop_pulse()
        self.follow()
        self.open_changed.emit(self._open)

    # -- geometry -------------------------------------------------------------
    def _wanted(self) -> bool:
        return len(self._order) > 1 and self._page_active

    def _screen_room_left(self) -> bool:
        screen = QApplication.screenAt(self._host.frameGeometry().center()) or QApplication.primaryScreen()
        if screen is None:
            return True
        return self._host.frameGeometry().left() - RAIL_WIDTH >= screen.availableGeometry().left()

    def follow(self, animate: bool = False) -> None:
        if not hasattr(self, "handle"):
            return
        if not self._wanted():
            self._open = False
            self.hide()
            return
        host = self._host.frameGeometry()
        self._side = "left" if self._screen_room_left() else "right"
        width = RAIL_WIDTH + HANDLE_WIDTH if self._open else HANDLE_WIDTH
        height = max(120, host.height())
        x = host.left() - width if self._side == "left" else host.right() + 1
        self.setGeometry(QRect(x, host.top(), width, height))
        handle_x = width - HANDLE_WIDTH if self._side == "left" else 0
        self.handle.points_right = (self._side == "right") != self._open
        self.handle.setGeometry(handle_x, round(height / 2 - 28), HANDLE_WIDTH, 56)
        size = round(SIGIL_SIZE * min(1.0, self._scale))
        strip_x = 0 if self._side == "left" else HANDLE_WIDTH
        tops = sigil_positions(len(self._order), height, size)
        self._animations.clear()
        for mode, top in zip(self._order, tops):
            button = self._buttons[mode]
            target = QRect(strip_x + (RAIL_WIDTH - size) // 2, top, size, size)
            button.setVisible(self._open)
            if animate and self._open and button.geometry().size() == target.size() and button.isVisible():
                animation = QPropertyAnimation(button, b"pos", self)
                animation.setDuration(220)
                animation.setEasingCurve(QEasingCurve.Type.OutCubic)
                animation.setEndValue(target.topLeft())
                animation.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
                self._animations.append(animation)
                button.resize(target.size())
            else:
                button.setGeometry(target)
        self.handle.raise_()
        self.handle.update()
        if not self.isVisible() and self._host.isVisible():
            self.show()

    def eventFilter(self, watched, event) -> bool:
        if watched is self._host and event.type() in {QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show}:
            QTimer.singleShot(0, self.follow)
        return False

    def paintEvent(self, _event) -> None:
        if not self._open:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        strip_x = 0 if self._side == "left" else HANDLE_WIDTH
        rect = QRectF(strip_x + 4, 6, RAIL_WIDTH - 8, self.height() - 12)
        path = QPainterPath()
        path.addRoundedRect(rect, 14, 14)
        painter.fillPath(path, QColor(20, 16, 15, 120))
