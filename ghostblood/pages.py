from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Sequence

from PySide6.QtCore import (
    QDir,
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QParallelAnimationGroup,
    QRect,
    QRectF,
    QSize,
    QSequentialAnimationGroup,
    QPauseAnimation,
    Property,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPen,
    QPalette,
    QPainterPath,
    QPixmap,
    QKeyEvent,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QComboBox,
    QCheckBox,
    QFileSystemModel,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QRadioButton,
    QStyledItemDelegate,
    QStyle,
    QStyleOptionFrame,
    QTreeView,
    QWidget,
)
from .unlocks import ALL_UNLOCK_BITS, MUSIC_UNLOCK_BIT
from .profiles import is_probable_url
from .music import MusicMiniPlayer, QueueMiniBar
from .future_features import FUNCTION_BY_ID, FUNCTIONS
from .audio_extraction import AUDIO_FORMAT_LABELS, AUDIO_FORMATS, normalize_audio_format
from .version import FOOTER_VERSION
from .windows_shell_browser import WindowsShellFolderBrowser
from .download_location import DownloadLocationPlan, safe_output_component
from .function_bar import (
    FunctionBarSurface,
    media_choice_radio_metrics,
    paint_media_choice_radio_node,
    paint_radio_extender_surface as paint_shared_radio_extender_surface,
)

# The external + control sits this many logical pixels beyond the Home function
# bar. Every radio-derived extender mirrors that exact offset on the left while
# active so the complete composition remains centered.
FUNCTION_BAR_AUXILIARY_GAP = 6

# Canonical Home path-field geometry. The quality selector and its upward
# option tab must use these exact logical dimensions so the field genuinely
# reforms in place rather than approximating the URL bar.
PATH_BAR_X = 14
PATH_BAR_Y = 12
PATH_BAR_WIDTH = 488
PATH_BAR_HEIGHT = 38

QUALITY_OPTIONS = ("Lowest", "Low", "Medium", "High", "Highest")
QUALITY_OPTION_ROW_HEIGHT = 28
QUALITY_OPTION_TOP_PADDING = 6
QUALITY_OPTION_VISIBLE_HEIGHT = QUALITY_OPTION_TOP_PADDING + QUALITY_OPTION_ROW_HEIGHT * len(QUALITY_OPTIONS)


class HiddenPasscodeLineEdit(QLineEdit):
    """URL field that can temporarily become the hidden passcode editor.

    In passcode mode every character remains masked at all times. The real
    value is kept separately so deleting characters never reveals prior input.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._passcode_mode = False
        self._secret_value = ""
        self._result_display = False

    def set_passcode_mode(self, enabled: bool) -> None:
        self._passcode_mode = bool(enabled)
        self._result_display = False
        self._secret_value = ""
        super().clear()
        self.setEchoMode(QLineEdit.EchoMode.Normal)
        self.setReadOnly(False)

    def secret_text(self) -> str:
        return self._secret_value if self._passcode_mode else self.text()

    def setText(self, text: str) -> None:
        if self._passcode_mode and not self._result_display:
            self._secret_value = str(text)
            self._refresh_mask()
            return
        super().setText(text)

    def show_result(self, message: str) -> None:
        self._result_display = True
        self.setReadOnly(True)
        super().setText(str(message))
        self.setCursorPosition(len(self.text()))

    def clear(self) -> None:
        if self._passcode_mode:
            self._secret_value = ""
            self._result_display = False
        super().clear()

    def _refresh_mask(self) -> None:
        display = "•" * len(self._secret_value)
        self.blockSignals(True)
        super().setText(display)
        self.setCursorPosition(len(display))
        self.blockSignals(False)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if not self._passcode_mode or self._result_display:
            super().keyPressEvent(event)
            return

        key = event.key()
        modifiers = event.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.returnPressed.emit()
            event.accept()
            return
        if key == Qt.Key.Key_Backspace:
            if self._secret_value:
                self._secret_value = self._secret_value[:-1]
            self._refresh_mask()
            event.accept()
            return
        if key == Qt.Key.Key_Delete:
            event.accept()
            return
        if modifiers & Qt.KeyboardModifier.ControlModifier and key == Qt.Key.Key_V:
            clipboard = QApplication.clipboard()
            pasted = clipboard.text() if clipboard is not None else ""
            if pasted:
                self._secret_value += pasted.replace("\r", "").replace("\n", "")
                self._refresh_mask()
            event.accept()
            return
        if modifiers & (
            Qt.KeyboardModifier.ControlModifier
            | Qt.KeyboardModifier.AltModifier
            | Qt.KeyboardModifier.MetaModifier
        ):
            event.accept()
            return

        text = event.text()
        if text and text.isprintable():
            self._secret_value += text
            self._refresh_mask()
            event.accept()
            return
        super().keyPressEvent(event)



class ScaledRadioButton(QRadioButton):
    visualOpacityChanged = Signal(float)

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._visual_scale = 1.0
        self._visual_opacity = 1.0
        self._message_indicator = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_message_indicator(self, active: bool) -> None:
        """Draw as the bare selected dot that anchors the message display."""
        value = bool(active)
        if value == self._message_indicator:
            return
        self._message_indicator = value
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, value)
        self.update()

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = scale
        self.update()

    def visual_opacity(self) -> float:
        return float(self._visual_opacity)

    def set_visual_opacity(self, opacity: float) -> None:
        value = max(0.0, min(1.0, float(opacity)))
        if abs(value - self._visual_opacity) < 0.0001:
            return
        self._visual_opacity = value
        self.visualOpacityChanged.emit(value)
        self.update()

    visualOpacity = Property(
        float,
        visual_opacity,
        set_visual_opacity,
        notify=visualOpacityChanged,
    )

    def paintEvent(self, _event) -> None:
        scale = self._visual_scale
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(self._visual_opacity)

        diameter, left = media_choice_radio_metrics(scale)
        top = (self.height() - diameter) // 2
        outer = QRect(left, top, diameter, diameter)

        palette = self.palette()
        if self.objectName() == "MediaChoice":
            text = QColor("#F3ECE7" if self.isEnabled() else "#9E9791")
            paint_media_choice_radio_node(
                painter,
                QRectF(outer),
                scale,
                selected=self.isChecked() or self._message_indicator,
                hovered=self.underMouse() and self.isEnabled() and not self._message_indicator,
            )
        else:
            border = palette.color(QPalette.ColorRole.Mid)
            base = palette.color(QPalette.ColorRole.Base)
            accent = palette.color(QPalette.ColorRole.Highlight)
            text = palette.color(
                QPalette.ColorRole.WindowText
                if self.isEnabled()
                else QPalette.ColorRole.PlaceholderText
            )
            if self.underMouse() and self.isEnabled():
                border = accent
            painter.setPen(QPen(border, max(1, round(scale))))
            painter.setBrush(base)
            painter.drawEllipse(outer)
            if self.isChecked():
                inset = max(3, round(4 * scale))
                inner = outer.adjusted(inset, inset, -inset, -inset)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(accent)
                painter.drawEllipse(inner)

        text_left = left + diameter + round(8 * scale)
        painter.setPen(text)
        painter.setFont(self.font())
        painter.drawText(
            QRect(text_left, 0, self.width() - text_left, self.height()),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            self.text(),
        )


class InlineValidationBubble(QWidget):
    """Compact stone message that grows from the Audio choice control."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = str(text)
        self._visual_scale = 1.0
        self._texture = QPixmap()
        self.setObjectName("InlineValidationMessage")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def text(self) -> str:
        return self._text

    def setText(self, text: str) -> None:
        self._text = str(text)
        self.update()

    def set_texture(self, texture_path: Path) -> None:
        self._texture = QPixmap(str(texture_path))
        self.update()

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = max(0.5, float(scale))
        font = QFont("Georgia")
        font.setPixelSize(max(9, round(14 * self._visual_scale)))
        font.setWeight(QFont.Weight.Normal)
        self.setFont(font)
        self.update()

    def paintEvent(self, _event) -> None:
        if self.width() <= 1 or self.height() <= 1:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        scale = self._visual_scale
        notch = max(7.0, round(9 * scale))
        radius = max(6.0, round(8 * scale))
        inset = max(0.8, scale * 0.75)
        rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)
        if rect.width() <= notch + 2 or rect.height() <= 2:
            return

        body_left = rect.left() + notch
        center_y = rect.center().y()
        neck_left = rect.left() + max(1.0, round(1.5 * scale))
        neck_half = max(3.5, round(4.0 * scale))
        neck_shoulder = max(1.8, round(2.5 * scale))
        path = QPainterPath()
        path.moveTo(body_left, rect.top())
        path.lineTo(rect.right() - radius, rect.top())
        path.quadTo(rect.right(), rect.top(), rect.right(), rect.top() + radius)
        path.lineTo(rect.right(), rect.bottom() - radius)
        path.quadTo(rect.right(), rect.bottom(), rect.right() - radius, rect.bottom())
        path.lineTo(body_left, rect.bottom())
        path.lineTo(body_left, center_y + neck_half + neck_shoulder)
        path.quadTo(
            body_left - max(1.0, round(2.0 * scale)),
            center_y + neck_half,
            neck_left,
            center_y + neck_half,
        )
        path.quadTo(
            neck_left - max(0.5, round(0.8 * scale)),
            center_y,
            neck_left,
            center_y - neck_half,
        )
        path.quadTo(
            body_left - max(1.0, round(2.0 * scale)),
            center_y - neck_half,
            body_left,
            center_y - neck_half - neck_shoulder,
        )
        path.closeSubpath()

        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        gradient.setColorAt(0.0, QColor("#302F2E"))
        gradient.setColorAt(0.52, QColor("#282726"))
        gradient.setColorAt(1.0, QColor("#1F1F1E"))
        painter.fillPath(path, QBrush(gradient))
        if not self._texture.isNull():
            painter.save()
            painter.setClipPath(path)
            painter.setOpacity(0.20)
            painter.drawTiledPixmap(self.rect(), self._texture)
            painter.restore()

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#6A625D"), max(1.0, scale)))
        painter.drawPath(path)
        text_rect = QRectF(
            body_left + max(6, round(8 * scale)),
            rect.top(),
            max(1.0, rect.right() - body_left - max(12, round(16 * scale))),
            rect.height(),
        )
        font = self.font()
        if self.objectName() == "ProgressStatusBubble":
            font.setWeight(QFont.Weight.DemiBold)
            painter.setPen(QColor("#FFF8F2"))
        else:
            painter.setPen(QColor("#F3ECE7"))
        painter.setFont(font)
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter,
            self._text,
        )



class DownloadProgressTrack(QWidget):
    """Pale Ghostblood progress path with a restrained blood-red fill."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._visual_scale = 1.0
        self._percent: float | None = None
        self._indeterminate_phase = 0.0
        self._indeterminate_timer = QTimer(self)
        self._indeterminate_timer.setInterval(36)
        self._indeterminate_timer.timeout.connect(self._advance_indeterminate)
        self.setObjectName("DownloadProgress")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = max(0.5, float(scale))
        self.update()

    def set_percent(self, percent: float | None) -> None:
        if percent is None:
            self.set_indeterminate(True)
            return
        self._percent = max(0.0, min(100.0, float(percent)))
        self._indeterminate_timer.stop()
        self.update()

    def percent(self) -> float | None:
        return self._percent

    def set_indeterminate(self, active: bool) -> None:
        # Unknown-length preparation/resolution stages intentionally leave the
        # pale track empty. A moving/repeating sweep looked like download
        # progress even though no measurable progress existed. Once the
        # downloader reports a real percentage, set_percent() fills this same
        # track monotonically from left to right.
        self._indeterminate_timer.stop()
        if active:
            self._percent = None
        self.update()

    def reset(self) -> None:
        self._indeterminate_timer.stop()
        self._percent = None
        self._indeterminate_phase = 0.0
        self.setToolTip("")
        self.update()

    def _advance_indeterminate(self) -> None:
        if not self.isVisible():
            return
        self._indeterminate_phase = (self._indeterminate_phase + 0.018) % 1.0
        self.update()

    def paintEvent(self, _event) -> None:
        if self.width() <= 2 or self.height() <= 2:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scale = self._visual_scale
        border_width = max(1.0, scale)
        radius = max(6.0, round(8 * scale))
        inset = max(1.0, border_width)
        rect = QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)

        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        base = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        base.setColorAt(0.0, QColor("#ECE9E7"))
        base.setColorAt(1.0, QColor("#DFDCDA"))
        painter.fillPath(path, QBrush(base))

        painter.save()
        painter.setClipPath(path)
        inner = rect.adjusted(border_width, border_width, -border_width, -border_width)
        if inner.width() > 0 and inner.height() > 0:
            fill = QLinearGradient(inner.topLeft(), inner.bottomLeft())
            fill.setColorAt(0.0, QColor("#8B302E"))
            fill.setColorAt(1.0, QColor("#6F211F"))
            if self._percent is not None:
                fill_width = inner.width() * (self._percent / 100.0)
                if fill_width > 0:
                    painter.fillRect(
                        QRectF(inner.left(), inner.top(), fill_width, inner.height()),
                        QBrush(fill),
                    )
        painter.restore()

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#985653"), border_width))
        painter.drawPath(path)


class PlusControlButton(QPushButton):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setText("")
        self.setFlat(True)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.isEnabled():
            color = QColor("#C8C3BF")
        else:
            color = QColor("#6F211F" if self.underMouse() or self.isDown() else "#9B9692")
        pen = QPen(color, max(2, round(self.height() * 0.09)))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        cx = self.width() // 2
        cy = self.height() // 2
        half = round(min(self.width(), self.height()) * (0.28 if self.underMouse() else 0.22))
        painter.drawLine(cx - half, cy, cx + half, cy)
        painter.drawLine(cx, cy - half, cx, cy + half)




class UrlHistoryChevronButton(QPushButton):
    """Half-X history control matching the external plus glyph."""

    def __init__(self, direction: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.direction = "up" if str(direction).lower() == "up" else "down"
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setText("")
        self.setFlat(True)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.isEnabled():
            color = QColor("#C8C3BF")
        else:
            color = QColor("#6F211F" if self.underMouse() or self.isDown() else "#9B9692")
        pen = QPen(color, max(2, round(self.height() * 0.09)))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() // 2
        cy = self.height() // 2
        half = max(3, round(min(self.width(), self.height()) * 0.25))
        rise = max(2, round(half * 0.72))
        if self.direction == "up":
            # Lower half of an X: apex above, legs opening downward.
            apex_y = cy - rise // 2
            painter.drawLine(cx, apex_y, cx - half, apex_y + rise)
            painter.drawLine(cx, apex_y, cx + half, apex_y + rise)
        else:
            # Upper half of an X: arms above, apex below.
            apex_y = cy + rise // 2
            painter.drawLine(cx - half, apex_y - rise, cx, apex_y)
            painter.drawLine(cx + half, apex_y - rise, cx, apex_y)



class OnOffRadioPair(QWidget):
    """Compact paired On/Off radio control used by every preference switch."""

    toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._compact_switch = False
        self._visual_scale = 1.0
        self.on_button = ScaledRadioButton("On", self)
        self.off_button = ScaledRadioButton("Off", self)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.group.addButton(self.on_button)
        self.group.addButton(self.off_button)
        self.on_button.toggled.connect(self._on_toggled)
        self.off_button.toggled.connect(self._off_toggled)

    def _on_toggled(self, checked: bool) -> None:
        if checked:
            self.toggled.emit(True)

    def _off_toggled(self, checked: bool) -> None:
        if checked:
            self.toggled.emit(False)

    def setChecked(self, checked: bool) -> None:
        target = self.on_button if checked else self.off_button
        target.setChecked(True)
        self.update()

    def isChecked(self) -> bool:
        return self.on_button.isChecked()

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = scale
        self.on_button.set_visual_scale(scale)
        self.off_button.set_visual_scale(scale)
        if self._compact_switch:
            self.on_button.hide()
            self.off_button.hide()
            self.update()
            return
        self.on_button.setGeometry(scaled_rect(scale, 0, 0, 70, 30))
        self.off_button.setGeometry(scaled_rect(scale, 72, 0, 70, 30))

    def set_compact_switch(self, compact: bool) -> None:
        self._compact_switch = bool(compact)
        self.on_button.setVisible(not self._compact_switch)
        self.off_button.setVisible(not self._compact_switch)
        self.setCursor(
            Qt.CursorShape.PointingHandCursor
            if self._compact_switch
            else Qt.CursorShape.ArrowCursor
        )
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._compact_switch and event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self.isChecked())
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event) -> None:
        if not self._compact_switch:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scale = self._visual_scale
        track_width = max(32, round(38 * scale))
        track_height = max(17, round(20 * scale))
        x = max(0, (self.width() - track_width) // 2)
        y = max(0, (self.height() - track_height) // 2)
        track = QRect(x, y, track_width, track_height)
        painter.setPen(QPen(QColor("#77716D"), max(1, round(scale))))
        painter.setBrush(QColor("#1E1E1E"))
        painter.drawRoundedRect(track, track_height / 2, track_height / 2)
        diameter = track_height - max(4, round(4 * scale))
        knob_x = (
            track.right() - diameter - round(2 * scale)
            if self.isChecked()
            else track.left() + round(2 * scale)
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#D65A55" if self.isChecked() else "#8A8581"))
        painter.drawEllipse(
            QRect(knob_x, track.top() + round(2 * scale), diameter, diameter)
        )





class ToggleSwitch(QCheckBox):
    """Minimal pill switch used throughout Preferences."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._visual_scale = 1.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = scale
        self.update()

    def setEnabled(self, enabled: bool) -> None:
        """Keep intentionally disabled switches inert as well as visibly disabled."""
        enabled = bool(enabled)
        super().setEnabled(enabled)
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
            not enabled,
        )
        self.setCursor(
            Qt.CursorShape.PointingHandCursor
            if enabled
            else Qt.CursorShape.ArrowCursor
        )
        self.update()

    def hitButton(self, pos: QPoint) -> bool:
        """Treat the complete painted pill area as the switch's click target."""
        return self.isEnabled() and self.rect().contains(pos)

    def paintEvent(self, _event) -> None:
        scale = self._visual_scale
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        width = max(34, round(46 * scale))
        height = max(18, round(24 * scale))
        x = max(0, (self.width() - width) // 2)
        y = max(0, (self.height() - height) // 2)
        track = QRect(x, y, width, height)
        palette = self.palette()
        active = palette.color(QPalette.ColorRole.Highlight)
        inactive = QColor("#AAA59F")
        knob = QColor("#F3EFE9")
        if not self.isEnabled():
            active = QColor("#C3BDB7")
            inactive = QColor("#C3BDB7")
            knob = QColor("#DED8D1")
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(active if self.isChecked() else inactive)
        painter.drawRoundedRect(track, height / 2, height / 2)
        diameter = height - max(4, round(4 * scale))
        knob_x = (
            track.right() - diameter - round(2 * scale)
            if self.isChecked()
            else track.left() + round(2 * scale)
        )
        knob_rect = QRect(
            knob_x,
            track.top() + round(2 * scale),
            diameter,
            diameter,
        )
        painter.setBrush(knob)
        painter.drawEllipse(knob_rect)




def scaled_rect(scale: float, x: int, y: int, width: int, height: int) -> QRect:
    return QRect(
        round(x * scale),
        round(y * scale),
        round(width * scale),
        round(height * scale),
    )


def paint_radio_extender_surface(
    widget: QWidget,
    texture: QPixmap,
    scale: float,
    *,
    center_y: float | None = None,
    with_node: bool = True,
) -> None:
    """Compatibility wrapper around the canonical shared radio-extender painter."""
    paint_shared_radio_extender_surface(
        widget,
        texture,
        scale,
        center_y=center_y,
        with_node=with_node,
    )



def mark_selected(button: QPushButton, selected: bool) -> None:
    button.setProperty("selected", selected)
    button.style().unpolish(button)
    button.style().polish(button)
    button.update()




class CopyUrlLabel(QLabel):
    def __init__(self, url: str, parent: QWidget | None = None) -> None:
        super().__init__(url, parent)
        self.url = url
        self.setObjectName("HistoryUrl")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to copy URL")
        self._base_geometry = QRect()
        self._opacity = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._opacity)
        self._animation: QSequentialAnimationGroup | None = None

    def set_base_geometry(self, rect: QRect) -> None:
        self._base_geometry = QRect(rect)
        if self._animation is None:
            self.setGeometry(rect)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.url:
            from PySide6.QtWidgets import QApplication

            QApplication.clipboard().setText(self.url)
            self._show_copied_animation()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _show_copied_animation(self) -> None:
        if self._animation is not None:
            self._animation.stop()
        base = QRect(self._base_geometry if not self._base_geometry.isNull() else self.geometry())
        above = QRect(base.x(), base.y() - 8, base.width(), base.height())

        group = QSequentialAnimationGroup(self)

        fade_out = QPropertyAnimation(self._opacity, b"opacity", group)
        fade_out.setDuration(120)
        fade_out.setStartValue(1.0)
        fade_out.setEndValue(0.0)
        fade_out.valueChanged.connect(lambda value: self.setGeometry(
            QRect(base.x(), round(base.y() + 8 * (1.0 - float(value))), base.width(), base.height())
        ))

        def show_copied() -> None:
            self.setText("Copied")
            self.setGeometry(above)

        fade_out.finished.connect(show_copied)
        group.addAnimation(fade_out)

        fade_in = QPropertyAnimation(self._opacity, b"opacity", group)
        fade_in.setDuration(140)
        fade_in.setStartValue(0.0)
        fade_in.setEndValue(1.0)
        fade_in.valueChanged.connect(lambda value: self.setGeometry(
            QRect(base.x(), round(above.y() + (base.y() - above.y()) * float(value)), base.width(), base.height())
        ))
        group.addAnimation(fade_in)
        group.addAnimation(QPauseAnimation(700, group))

        copied_out = QPropertyAnimation(self._opacity, b"opacity", group)
        copied_out.setDuration(120)
        copied_out.setStartValue(1.0)
        copied_out.setEndValue(0.0)
        copied_out.valueChanged.connect(lambda value: self.setGeometry(
            QRect(base.x(), round(base.y() + 8 * (1.0 - float(value))), base.width(), base.height())
        ))

        def restore_url() -> None:
            self.setText(self.url)
            self.setGeometry(above)

        copied_out.finished.connect(restore_url)
        group.addAnimation(copied_out)

        restore = QPropertyAnimation(self._opacity, b"opacity", group)
        restore.setDuration(150)
        restore.setStartValue(0.0)
        restore.setEndValue(1.0)
        restore.valueChanged.connect(lambda value: self.setGeometry(
            QRect(base.x(), round(above.y() + (base.y() - above.y()) * float(value)), base.width(), base.height())
        ))
        group.addAnimation(restore)
        group.finished.connect(lambda: self._finish_animation(base))
        self._animation = group
        group.start()

    def _finish_animation(self, base: QRect) -> None:
        self.setText(self.url)
        self.setGeometry(base)
        self._opacity.setOpacity(1.0)
        self._animation = None


class GhostbloodStonePanel(FunctionBarSurface):
    """Canonical Home function-bar shell backed by the shared surface primitive."""

    pass


class OrnateGhostbloodPanel(GhostbloodStonePanel):
    """Stone panel with the restrained corner marks used by Preferences."""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scale = max(0.75, self.width() / 678.0)
        color = QColor("#6F6964")
        accent = QColor("#8E3431")
        margin = max(7, round(8 * scale))
        arm = max(8, round(10 * scale))
        pen = QPen(color, max(1.0, scale * 0.65))
        painter.setPen(pen)
        corners = (
            (margin, margin, 1, 1),
            (self.width() - margin, margin, -1, 1),
            (margin, self.height() - margin, 1, -1),
            (self.width() - margin, self.height() - margin, -1, -1),
        )
        for x, y, dx, dy in corners:
            painter.drawLine(x, y, x + dx * arm, y)
            painter.drawLine(x, y, x, y + dy * arm)
            painter.setBrush(accent)
            painter.setPen(Qt.PenStyle.NoPen)
            radius = max(1.2, scale * 1.2)
            painter.drawEllipse(QPoint(x, y), radius, radius)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)




class PreferenceStateIcon(QWidget):
    """Vector preference icon that swaps artwork with the selected state."""

    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kind = kind
        self._checked = False
        self._visual_scale = 1.0

    def set_checked(self, checked: bool) -> None:
        checked = bool(checked)
        if self._checked != checked:
            self._checked = checked
            self.update()

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = scale
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scale = self._visual_scale
        rect = QRectF(self.rect()).adjusted(2.0 * scale, 2.0 * scale, -2.0 * scale, -2.0 * scale)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#77716C"), max(1.0, 0.9 * scale)))
        painter.drawEllipse(rect)
        neutral = QColor("#A7A09A")
        accent = QColor("#D44843")
        pen = QPen(neutral, max(1.3, 1.5 * scale))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        u = min(self.width(), self.height()) / 64.0

        if self.kind == "folder":
            folder = QPainterPath()
            folder.moveTo(cx - 18 * u, cy - 8 * u)
            folder.lineTo(cx - 8 * u, cy - 8 * u)
            folder.lineTo(cx - 4 * u, cy - 13 * u)
            folder.lineTo(cx + 8 * u, cy - 13 * u)
            folder.lineTo(cx + 12 * u, cy - 8 * u)
            folder.lineTo(cx + 20 * u, cy - 8 * u)
            folder.lineTo(cx + 17 * u, cy + 15 * u)
            folder.lineTo(cx - 20 * u, cy + 15 * u)
            folder.closeSubpath()
            painter.drawPath(folder)
            painter.drawLine(QPoint(round(cx - 17 * u), round(cy - 3 * u)), QPoint(round(cx + 18 * u), round(cy - 3 * u)))
            painter.setPen(QPen(accent, max(1.2, 1.4 * scale)))
            if self._checked:
                shield = QPainterPath()
                shield.moveTo(cx + 6 * u, cy + 1 * u)
                shield.lineTo(cx + 17 * u, cy - 3 * u)
                shield.lineTo(cx + 17 * u, cy + 9 * u)
                shield.cubicTo(cx + 17 * u, cy + 16 * u, cx + 12 * u, cy + 20 * u, cx + 6 * u, cy + 23 * u)
                shield.cubicTo(cx, cy + 20 * u, cx - 5 * u, cy + 16 * u, cx - 5 * u, cy + 9 * u)
                shield.lineTo(cx - 5 * u, cy - 3 * u)
                shield.closeSubpath()
                painter.drawPath(shield)
                painter.drawLine(QPoint(round(cx), round(cy + 9 * u)), QPoint(round(cx + 4 * u), round(cy + 13 * u)))
                painter.drawLine(QPoint(round(cx + 4 * u), round(cy + 13 * u)), QPoint(round(cx + 12 * u), round(cy + 5 * u)))
            else:
                painter.drawLine(QPoint(round(cx + 1 * u), round(cy + 3 * u)), QPoint(round(cx + 13 * u), round(cy + 3 * u)))
                painter.drawLine(QPoint(round(cx + 13 * u), round(cy + 3 * u)), QPoint(round(cx + 8 * u), round(cy - 2 * u)))
                painter.drawLine(QPoint(round(cx + 13 * u), round(cy + 3 * u)), QPoint(round(cx + 8 * u), round(cy + 8 * u)))

        elif self.kind == "acceleration":
            painter.setPen(QPen(neutral, max(1.1, 1.25 * scale)))
            for offset, length in ((-9, 14), (-2, 20), (5, 12)):
                painter.drawLine(
                    QPoint(round(cx - 21 * u), round(cy + offset * u)),
                    QPoint(round(cx - (21 - length) * u), round(cy + offset * u)),
                )
            painter.setPen(QPen(accent if self._checked else neutral, max(1.2, 1.5 * scale)))
            if self._checked:
                bolt = QPainterPath()
                bolt.moveTo(cx + 6 * u, cy - 20 * u)
                bolt.lineTo(cx - 6 * u, cy + 1 * u)
                bolt.lineTo(cx + 2 * u, cy + 1 * u)
                bolt.lineTo(cx - 3 * u, cy + 20 * u)
                bolt.lineTo(cx + 15 * u, cy - 5 * u)
                bolt.lineTo(cx + 6 * u, cy - 5 * u)
                bolt.closeSubpath()
                painter.setBrush(accent)
                painter.drawPath(bolt)
            else:
                painter.drawLine(QPoint(round(cx + 7 * u), round(cy - 14 * u)), QPoint(round(cx + 7 * u), round(cy + 8 * u)))
                painter.drawLine(QPoint(round(cx + 7 * u), round(cy + 8 * u)), QPoint(round(cx + 1 * u), round(cy + 2 * u)))
                painter.drawLine(QPoint(round(cx + 7 * u), round(cy + 8 * u)), QPoint(round(cx + 13 * u), round(cy + 2 * u)))
                painter.drawLine(QPoint(round(cx - 3 * u), round(cy + 15 * u)), QPoint(round(cx + 17 * u), round(cy + 15 * u)))

        elif self.kind == "quality":
            shield = QPainterPath()
            shield.moveTo(cx, cy - 21 * u)
            shield.lineTo(cx + 18 * u, cy - 14 * u)
            shield.lineTo(cx + 17 * u, cy + 4 * u)
            shield.cubicTo(cx + 15 * u, cy + 14 * u, cx + 8 * u, cy + 20 * u, cx, cy + 24 * u)
            shield.cubicTo(cx - 8 * u, cy + 20 * u, cx - 15 * u, cy + 14 * u, cx - 17 * u, cy + 4 * u)
            shield.lineTo(cx - 18 * u, cy - 14 * u)
            shield.closeSubpath()
            painter.drawPath(shield)
            painter.setPen(QPen(accent, max(1.2, 1.5 * scale)))
            if self._checked:
                painter.drawLine(QPoint(round(cx - 8 * u), round(cy + 1 * u)), QPoint(round(cx - 1 * u), round(cy + 8 * u)))
                painter.drawLine(QPoint(round(cx - 1 * u), round(cy + 8 * u)), QPoint(round(cx + 10 * u), round(cy - 7 * u)))
            else:
                # Automatic quality is represented by a small four-point spark.
                painter.drawLine(QPoint(round(cx), round(cy - 10 * u)), QPoint(round(cx), round(cy + 10 * u)))
                painter.drawLine(QPoint(round(cx - 10 * u), round(cy)), QPoint(round(cx + 10 * u), round(cy)))
                painter.drawLine(QPoint(round(cx - 6 * u), round(cy - 6 * u)), QPoint(round(cx + 6 * u), round(cy + 6 * u)))
                painter.drawLine(QPoint(round(cx + 6 * u), round(cy - 6 * u)), QPoint(round(cx - 6 * u), round(cy + 6 * u)))

        elif self.kind == "history":
            painter.drawRoundedRect(QRectF(cx - 13 * u, cy - 18 * u, 24 * u, 36 * u), 2 * u, 2 * u)
            for y in (-9, -2, 5):
                painter.drawLine(QPoint(round(cx - 7 * u), round(cy + y * u)), QPoint(round(cx + 5 * u), round(cy + y * u)))
            painter.setPen(QPen(accent, max(1.2, 1.5 * scale)))
            painter.drawLine(QPoint(round(cx + 4 * u), round(cy + 13 * u)), QPoint(round(cx + 17 * u), round(cy)))
            painter.drawLine(QPoint(round(cx + 9 * u), round(cy + 9 * u)), QPoint(round(cx + 16 * u), round(cy + 16 * u)))

        elif self.kind == "cache":
            painter.drawEllipse(QRectF(cx - 17 * u, cy - 12 * u, 34 * u, 11 * u))
            painter.drawArc(QRectF(cx - 17 * u, cy - 7 * u, 34 * u, 12 * u), 180 * 16, 180 * 16)
            painter.drawArc(QRectF(cx - 17 * u, cy + 1 * u, 34 * u, 12 * u), 180 * 16, 180 * 16)
            painter.drawLine(QPoint(round(cx - 17 * u), round(cy - 7 * u)), QPoint(round(cx - 17 * u), round(cy + 8 * u)))
            painter.drawLine(QPoint(round(cx + 17 * u), round(cy - 7 * u)), QPoint(round(cx + 17 * u), round(cy + 8 * u)))
            painter.setPen(QPen(accent, max(1.2, 1.5 * scale)))
            painter.drawLine(QPoint(round(cx + 4 * u), round(cy + 10 * u)), QPoint(round(cx + 14 * u), round(cy + 20 * u)))
            painter.drawLine(QPoint(round(cx + 14 * u), round(cy + 10 * u)), QPoint(round(cx + 4 * u), round(cy + 20 * u)))






def _draw_guide_glyph(
    painter: QPainter,
    kind: str,
    rect: QRectF,
    color: QColor,
    accent: QColor,
    width: float,
) -> None:
    """Draw a small source-independent Guide glyph inside ``rect``."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    cx = rect.center().x()
    cy = rect.center().y()
    u = min(rect.width(), rect.height()) / 40.0

    if kind in {"book", "guide"}:
        left = QRectF(cx - 15 * u, cy - 12 * u, 13 * u, 24 * u)
        right = QRectF(cx + 2 * u, cy - 12 * u, 13 * u, 24 * u)
        painter.drawRoundedRect(left, 2 * u, 2 * u)
        painter.drawRoundedRect(right, 2 * u, 2 * u)
        painter.drawLine(QPoint(round(cx), round(cy - 11 * u)), QPoint(round(cx), round(cy + 12 * u)))
        painter.drawLine(QPoint(round(cx - 11 * u), round(cy - 7 * u)), QPoint(round(cx - 5 * u), round(cy - 7 * u)))
        painter.drawLine(QPoint(round(cx + 5 * u), round(cy - 7 * u)), QPoint(round(cx + 11 * u), round(cy - 7 * u)))
    elif kind in {"spark", "whats_new"}:
        painter.setPen(QPen(accent, width))
        painter.drawLine(QPoint(round(cx), round(cy - 15 * u)), QPoint(round(cx), round(cy + 15 * u)))
        painter.drawLine(QPoint(round(cx - 15 * u), round(cy)), QPoint(round(cx + 15 * u), round(cy)))
        painter.drawLine(QPoint(round(cx - 9 * u), round(cy - 9 * u)), QPoint(round(cx + 9 * u), round(cy + 9 * u)))
        painter.drawLine(QPoint(round(cx + 9 * u), round(cy - 9 * u)), QPoint(round(cx - 9 * u), round(cy + 9 * u)))
        painter.drawEllipse(QRectF(cx - 3 * u, cy - 3 * u, 6 * u, 6 * u))
    elif kind == "link":
        painter.drawArc(QRectF(cx - 16 * u, cy - 6 * u, 18 * u, 13 * u), 35 * 16, 255 * 16)
        painter.drawArc(QRectF(cx - 2 * u, cy - 6 * u, 18 * u, 13 * u), 215 * 16, 255 * 16)
        painter.drawLine(QPoint(round(cx - 5 * u), round(cy)), QPoint(round(cx + 5 * u), round(cy)))
    elif kind in {"controls", "preferences"}:
        for offset, knob in ((-9, -5), (0, 6), (9, -1)):
            painter.drawLine(QPoint(round(cx - 14 * u), round(cy + offset * u)), QPoint(round(cx + 14 * u), round(cy + offset * u)))
            painter.setBrush(accent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QRectF(cx + knob * u - 2.2 * u, cy + offset * u - 2.2 * u, 4.4 * u, 4.4 * u))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(pen)
    elif kind in {"download", "video"}:
        painter.drawLine(QPoint(round(cx), round(cy - 15 * u)), QPoint(round(cx), round(cy + 7 * u)))
        painter.drawLine(QPoint(round(cx), round(cy + 7 * u)), QPoint(round(cx - 7 * u), round(cy)))
        painter.drawLine(QPoint(round(cx), round(cy + 7 * u)), QPoint(round(cx + 7 * u), round(cy)))
        painter.drawLine(QPoint(round(cx - 13 * u), round(cy + 14 * u)), QPoint(round(cx + 13 * u), round(cy + 14 * u)))
    elif kind in {"folder", "complete"}:
        folder = QPainterPath()
        folder.moveTo(cx - 15 * u, cy - 8 * u)
        folder.lineTo(cx - 5 * u, cy - 8 * u)
        folder.lineTo(cx - 1 * u, cy - 12 * u)
        folder.lineTo(cx + 8 * u, cy - 12 * u)
        folder.lineTo(cx + 12 * u, cy - 7 * u)
        folder.lineTo(cx + 16 * u, cy - 7 * u)
        folder.lineTo(cx + 14 * u, cy + 13 * u)
        folder.lineTo(cx - 15 * u, cy + 13 * u)
        folder.closeSubpath()
        painter.drawPath(folder)
        painter.setPen(QPen(accent, width))
        painter.drawLine(QPoint(round(cx + 2 * u), round(cy + 4 * u)), QPoint(round(cx + 6 * u), round(cy + 8 * u)))
        painter.drawLine(QPoint(round(cx + 6 * u), round(cy + 8 * u)), QPoint(round(cx + 13 * u), round(cy)))
    elif kind == "audio":
        painter.drawLine(QPoint(round(cx + 7 * u), round(cy - 14 * u)), QPoint(round(cx + 7 * u), round(cy + 8 * u)))
        painter.drawLine(QPoint(round(cx + 7 * u), round(cy - 14 * u)), QPoint(round(cx + 14 * u), round(cy - 9 * u)))
        painter.drawEllipse(QRectF(cx - 5 * u, cy + 6 * u, 12 * u, 8 * u))
        painter.drawEllipse(QRectF(cx + 7 * u, cy + 2 * u, 12 * u, 8 * u))
    elif kind == "preview":
        eye = QPainterPath()
        eye.moveTo(cx - 16 * u, cy)
        eye.cubicTo(cx - 8 * u, cy - 11 * u, cx + 8 * u, cy - 11 * u, cx + 16 * u, cy)
        eye.cubicTo(cx + 8 * u, cy + 11 * u, cx - 8 * u, cy + 11 * u, cx - 16 * u, cy)
        painter.drawPath(eye)
        painter.setPen(QPen(accent, width))
        painter.drawEllipse(QRectF(cx - 4 * u, cy - 4 * u, 8 * u, 8 * u))
    elif kind in {"music", "media_player"}:
        painter.drawLine(QPoint(round(cx + 6 * u), round(cy - 14 * u)), QPoint(round(cx + 6 * u), round(cy + 7 * u)))
        painter.drawLine(QPoint(round(cx + 6 * u), round(cy - 14 * u)), QPoint(round(cx + 15 * u), round(cy - 10 * u)))
        painter.drawEllipse(QRectF(cx - 7 * u, cy + 5 * u, 13 * u, 9 * u))
    elif kind == "convert":
        painter.drawArc(QRectF(cx - 14 * u, cy - 13 * u, 28 * u, 22 * u), 35 * 16, 140 * 16)
        painter.drawArc(QRectF(cx - 14 * u, cy - 8 * u, 28 * u, 22 * u), 215 * 16, 140 * 16)
        painter.drawLine(QPoint(round(cx + 11 * u), round(cy - 8 * u)), QPoint(round(cx + 15 * u), round(cy - 2 * u)))
        painter.drawLine(QPoint(round(cx - 11 * u), round(cy + 8 * u)), QPoint(round(cx - 15 * u), round(cy + 2 * u)))
    elif kind == "transfer":
        painter.drawLine(QPoint(round(cx - 15 * u), round(cy - 6 * u)), QPoint(round(cx + 12 * u), round(cy - 6 * u)))
        painter.drawLine(QPoint(round(cx + 12 * u), round(cy - 6 * u)), QPoint(round(cx + 6 * u), round(cy - 12 * u)))
        painter.drawLine(QPoint(round(cx + 12 * u), round(cy - 6 * u)), QPoint(round(cx + 6 * u), round(cy)))
        painter.drawLine(QPoint(round(cx + 15 * u), round(cy + 7 * u)), QPoint(round(cx - 12 * u), round(cy + 7 * u)))
        painter.drawLine(QPoint(round(cx - 12 * u), round(cy + 7 * u)), QPoint(round(cx - 6 * u), round(cy + 1 * u)))
        painter.drawLine(QPoint(round(cx - 12 * u), round(cy + 7 * u)), QPoint(round(cx - 6 * u), round(cy + 13 * u)))
    elif kind in {"search", "troubleshooting"}:
        painter.drawEllipse(QRectF(cx - 13 * u, cy - 13 * u, 21 * u, 21 * u))
        painter.drawLine(QPoint(round(cx + 4 * u), round(cy + 5 * u)), QPoint(round(cx + 15 * u), round(cy + 16 * u)))
    elif kind == "license":
        painter.drawRoundedRect(QRectF(cx - 12 * u, cy - 15 * u, 24 * u, 30 * u), 2 * u, 2 * u)
        for y in (-7, 0, 7):
            painter.drawLine(QPoint(round(cx - 7 * u), round(cy + y * u)), QPoint(round(cx + 7 * u), round(cy + y * u)))
    elif kind == "website":
        painter.drawEllipse(QRectF(cx - 14 * u, cy - 14 * u, 28 * u, 28 * u))
        painter.drawEllipse(QRectF(cx - 7 * u, cy - 14 * u, 14 * u, 28 * u))
        painter.drawLine(QPoint(round(cx - 14 * u), round(cy)), QPoint(round(cx + 14 * u), round(cy)))
    elif kind == "support":
        painter.drawRoundedRect(QRectF(cx - 15 * u, cy - 11 * u, 30 * u, 20 * u), 7 * u, 7 * u)
        painter.drawLine(QPoint(round(cx - 5 * u), round(cy + 9 * u)), QPoint(round(cx - 10 * u), round(cy + 15 * u)))
        painter.drawEllipse(QRectF(cx - 8 * u, cy - 2 * u, 2.5 * u, 2.5 * u))
        painter.drawEllipse(QRectF(cx - 1.2 * u, cy - 2 * u, 2.5 * u, 2.5 * u))
        painter.drawEllipse(QRectF(cx + 5.5 * u, cy - 2 * u, 2.5 * u, 2.5 * u))
    else:
        painter.drawEllipse(QRectF(cx - 4 * u, cy - 4 * u, 8 * u, 8 * u))
    painter.restore()




class GuideTopicDelegate(QStyledItemDelegate):
    """Paint the Guide selector with deliberate spacing and a clear hover state."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._visual_scale = 1.0

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = max(0.5, float(scale))

    def sizeHint(self, option, index) -> QSize:  # type: ignore[override]
        base = super().sizeHint(option, index)
        return QSize(base.width(), max(base.height(), round(36 * self._visual_scale)))

    def paint(self, painter: QPainter, option, index) -> None:  # type: ignore[override]
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scale = self._visual_scale
        rect = QRectF(option.rect).adjusted(2 * scale, 2 * scale, -2 * scale, -2 * scale)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)

        if hovered or selected:
            gradient = QLinearGradient(rect.topLeft(), rect.topRight())
            gradient.setColorAt(0.0, QColor('#5C211F'))
            gradient.setColorAt(0.55, QColor('#7B2D2A'))
            gradient.setColorAt(1.0, QColor('#4D1C1B'))
            painter.setBrush(QBrush(gradient))
            painter.setPen(QPen(QColor('#B94B45'), max(0.8, 0.9 * scale)))
            painter.drawRoundedRect(rect, 4 * scale, 4 * scale)
            painter.fillRect(
                QRectF(rect.left(), rect.top() + 3 * scale, max(2.0, 3 * scale), rect.height() - 6 * scale),
                QColor('#E36961'),
            )
        elif index.row() % 2:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 6))
            painter.drawRoundedRect(rect, 3 * scale, 3 * scale)

        font = QFont('Georgia')
        font.setPixelSize(max(9, round(10 * scale)))
        font.setCapitalization(QFont.Capitalization.SmallCaps)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, max(0.35, 0.55 * scale))
        painter.setFont(font)
        painter.setPen(QColor('#FFF8F2') if hovered or selected else QColor('#E3DCD6'))
        text_rect = rect.adjusted(14 * scale, 0, -24 * scale, 0)
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            str(index.data(Qt.ItemDataRole.DisplayRole) or ''),
        )
        if hovered or selected:
            x = rect.right() - 13 * scale
            y = rect.center().y()
            painter.setPen(QPen(QColor('#F1D7D1'), max(1.0, 1.1 * scale)))
            painter.drawLine(QPointF(x - 3 * scale, y - 4 * scale), QPointF(x + 1 * scale, y))
            painter.drawLine(QPointF(x + 1 * scale, y), QPointF(x - 3 * scale, y + 4 * scale))
        painter.restore()


class GuidePanelHeading(QWidget):
    """Guide heading with a small circular glyph and restrained ornaments."""

    def __init__(self, text: str, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._text = text.upper()
        self._kind = kind
        self._visual_scale = 1.0
        font = QFont("Georgia")
        font.setCapitalization(QFont.Capitalization.SmallCaps)
        self.setFont(font)

    def set_heading(self, text: str, kind: str) -> None:
        self._text = text.upper()
        self._kind = kind
        self.update()

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = scale
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scale = self._visual_scale
        font = QFont("Georgia")
        font.setPixelSize(max(10, round(12 * scale)))
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, max(1.0, 2.0 * scale))
        painter.setFont(font)
        text_rect = painter.boundingRect(self.rect(), Qt.AlignmentFlag.AlignCenter, self._text)
        icon_size = max(18.0, 21.0 * scale)
        icon_rect = QRectF(
            text_rect.left() - icon_size - 8 * scale,
            (self.height() - icon_size) / 2.0,
            icon_size,
            icon_size,
        )
        line_y = self.height() / 2.0
        left_edge = max(10.0, 13.0 * scale)
        right_edge = self.width() - left_edge
        painter.setPen(QPen(QColor("#4D4946"), max(0.7, 0.75 * scale)))
        painter.drawLine(QPoint(round(left_edge), round(line_y)), QPoint(round(icon_rect.left() - 8 * scale), round(line_y)))
        painter.drawLine(QPoint(round(text_rect.right() + 12 * scale), round(line_y)), QPoint(round(right_edge), round(line_y)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#77716C"), max(0.8, 0.8 * scale)))
        painter.drawEllipse(icon_rect)
        _draw_guide_glyph(
            painter,
            self._kind,
            icon_rect.adjusted(4 * scale, 4 * scale, -4 * scale, -4 * scale),
            QColor("#B3ACA6"),
            QColor("#B23A35"),
            max(0.8, 0.9 * scale),
        )
        painter.setPen(QColor("#D8D1CB"))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._text)
        accent = QColor("#A73531")
        painter.setPen(QPen(accent, max(0.7, 0.8 * scale)))
        size = max(2.3, 2.7 * scale)
        for x in (icon_rect.left() - 12 * scale, text_rect.right() + 7 * scale):
            diamond = QPainterPath()
            diamond.moveTo(x, line_y - size)
            diamond.lineTo(x + size, line_y)
            diamond.lineTo(x, line_y + size)
            diamond.lineTo(x - size, line_y)
            diamond.closeSubpath()
            painter.drawPath(diamond)


class GuideStepRow(QWidget):
    """Spacious text-only Guide step; the discarded circular icon rail is gone."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._visual_scale = 1.0
        self.number = QLabel("1.", self)
        self.number.setObjectName("GuideStepNumber")
        self.title = QLabel("", self)
        self.title.setObjectName("GuideStepTitle")
        self.description = QLabel("", self)
        self.description.setObjectName("GuideStepDescription")
        self.description.setWordWrap(True)

    def set_content(self, index: int, title: str, description: str, _kind: str, _last: bool) -> None:
        self.number.setText(f"{index}.")
        self.title.setText(title)
        self.description.setText(description)

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = scale
        self.number.setGeometry(scaled_rect(scale, 0, 1, 24, 19))
        self.title.setGeometry(scaled_rect(scale, 28, 0, 252, 20))
        self.description.setGeometry(scaled_rect(scale, 28, 22, 252, 30))


class GuideReleaseTimeline(QWidget):
    """Inner changelog card matching the approved vertical release timeline."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._visual_scale = 1.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = scale
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scale = self._visual_scale
        rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#504B48"), max(0.75, 0.85 * scale)))
        painter.drawRoundedRect(rect, 4.5 * scale, 4.5 * scale)

        timeline_x = 12.5 * scale
        starts = (24.0,)
        dividers: tuple[float, ...] = ()
        painter.setPen(QPen(QColor("#514C49"), max(0.7, 0.75 * scale)))
        painter.drawLine(
            QPointF(timeline_x, 14 * scale),
            QPointF(timeline_x, max(14.0, self.height() - 26 * scale)),
        )
        for y in dividers:
            painter.drawLine(
                QPointF(25 * scale, y * scale),
                QPointF(max(25.0, self.width() - 10 * scale), y * scale),
            )

        painter.setPen(QPen(QColor("#B33A35"), max(0.8, 0.9 * scale)))
        painter.setBrush(QColor("#282626"))
        for y in starts:
            center_y = y * scale
            size = 3.4 * scale
            diamond = QPainterPath()
            diamond.moveTo(timeline_x, center_y - size)
            diamond.lineTo(timeline_x + size, center_y)
            diamond.lineTo(timeline_x, center_y + size)
            diamond.lineTo(timeline_x - size, center_y)
            diamond.closeSubpath()
            painter.drawPath(diamond)


class GuideQuickLinkButton(QPushButton):
    def __init__(self, text: str, kind: str, parent: QWidget | None = None) -> None:
        super().__init__("", parent)
        self._label = text
        self._kind = kind
        self._visual_scale = 1.0
        self.setCheckable(kind != "website")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("GuideQuickLink")

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = scale
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        scale = self._visual_scale
        selected = self.isChecked()
        enabled = self.isEnabled()
        hovered = self.underMouse() and enabled
        color = QColor("#F0E8E1") if enabled else QColor("#716C68")
        accent = QColor("#C4423D") if enabled else QColor("#5B5552")
        circle_size = 34 * scale
        circle = QRectF((self.width() - circle_size) / 2.0, 2 * scale, circle_size, circle_size)
        if selected:
            painter.setBrush(QColor("#E8E0D7"))
            painter.setPen(QPen(accent, max(1.0, 1.2 * scale)))
            painter.drawEllipse(circle)
            glyph_color = QColor("#9E302C")
            glyph_accent = QColor("#9E302C")
        else:
            if hovered:
                painter.setBrush(QColor(255, 255, 255, 10))
                painter.setPen(QPen(QColor("#A49C95"), max(0.9, 1.0 * scale)))
            else:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor("#7A746F"), max(0.8, 0.9 * scale)))
            painter.drawEllipse(circle)
            glyph_color = color
            glyph_accent = accent
        _draw_guide_glyph(
            painter,
            self._kind,
            circle.adjusted(7 * scale, 7 * scale, -7 * scale, -7 * scale),
            glyph_color,
            glyph_accent,
            max(0.8, 0.95 * scale),
        )
        font = QFont("Georgia")
        font.setPixelSize(max(8, round(9 * scale)))
        font.setCapitalization(QFont.Capitalization.SmallCaps)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, max(0.25, 0.35 * scale))
        painter.setFont(font)
        painter.setPen(accent if selected else color)
        painter.drawText(
            QRectF(0, 40 * scale, self.width(), self.height() - 40 * scale),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
            self._label,
        )


class GhostbloodStoneButton(QPushButton):
    """Paints the approved charcoal and blood-red stone controls."""

    TAB = "tab"
    PRIMARY = "primary"
    SECONDARY = "secondary"

    def __init__(self, role: str, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.role = role
        self._dark_texture = QPixmap()
        self._red_texture = QPixmap()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_textures(self, dark_path: Path, red_path: Path) -> None:
        self._dark_texture = QPixmap(str(dark_path))
        self._red_texture = QPixmap(str(red_path))
        self.update()

    def set_visual_scale(self, scale: float) -> None:
        font = QFont("Georgia")
        font.setPixelSize(max(9, round(14 * max(0.5, float(scale)))))
        font.setWeight(QFont.Weight.Normal)
        self.setFont(font)
        self.update()

    def _shape(self, rect: QRectF, radius: float) -> QPainterPath:
        if self.role in {self.PRIMARY, self.SECONDARY}:
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)
            return path
        path = QPainterPath()
        path.moveTo(rect.left(), rect.bottom())
        path.lineTo(rect.left(), rect.top() + radius)
        path.quadTo(rect.left(), rect.top(), rect.left() + radius, rect.top())
        path.lineTo(rect.right() - radius, rect.top())
        path.quadTo(rect.right(), rect.top(), rect.right(), rect.top() + radius)
        path.lineTo(rect.right(), rect.bottom())
        path.closeSubpath()
        return path

    def interaction_emphasized(self) -> bool:
        # Primary actions keep the same typography in every interaction state.
        return False

    def _draw_nav_glyph(
        self, painter: QPainter, kind: str, rect: QRectF, color: QColor
    ) -> None:
        """Draw the compact location-browser glyphs used by Home/Up/Roots."""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(color, max(1.2, rect.height() * 0.075))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        cx = rect.center().x()
        cy = rect.center().y()
        u = min(rect.width(), rect.height()) / 24.0

        if kind == "home":
            roof = QPainterPath()
            roof.moveTo(cx - 8 * u, cy - 1 * u)
            roof.lineTo(cx, cy - 8 * u)
            roof.lineTo(cx + 8 * u, cy - 1 * u)
            painter.drawPath(roof)
            house = QRectF(cx - 6 * u, cy - 1 * u, 12 * u, 9 * u)
            painter.drawRect(house)
            painter.drawLine(
                QPointF(cx - 1.8 * u, cy + 8 * u),
                QPointF(cx - 1.8 * u, cy + 2.5 * u),
            )
        elif kind == "up":
            painter.drawLine(QPointF(cx, cy + 8 * u), QPointF(cx, cy - 8 * u))
            painter.drawLine(QPointF(cx, cy - 8 * u), QPointF(cx - 5 * u, cy - 3 * u))
            painter.drawLine(QPointF(cx, cy - 8 * u), QPointF(cx + 5 * u, cy - 3 * u))
        elif kind == "roots":
            tray = QRectF(cx - 8 * u, cy - 5 * u, 16 * u, 10 * u)
            painter.drawRoundedRect(tray, 1.7 * u, 1.7 * u)
            painter.drawLine(QPointF(cx - 5 * u, cy), QPointF(cx + 5 * u, cy))
            painter.drawEllipse(QRectF(cx + 3.8 * u, cy + 1.8 * u, 2.2 * u, 2.2 * u))
        painter.restore()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.7, 0.7, -0.7, -0.7)
        radius = max(6.0, min(rect.height() * 0.24, 11.0))
        path = self._shape(rect, radius)
        selected = bool(self.property("selected"))
        use_red = self.role == self.PRIMARY or selected
        emphasize_interaction = self.interaction_emphasized()

        if use_red:
            # The approved action is a miniature navigation-colored function
            # bar: dark-stone texture, a restrained left-to-right blood-red
            # gradient, and no decorative outline.
            gradient = QLinearGradient(rect.topLeft(), rect.topRight())
            gradient.setColorAt(0.0, QColor("#762322"))
            gradient.setColorAt(0.52, QColor("#601C1C"))
            gradient.setColorAt(1.0, QColor("#491516"))
            texture = self._dark_texture
            border = QColor(Qt.GlobalColor.transparent)
        else:
            gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            gradient.setColorAt(0.0, QColor("#2B2B2A"))
            gradient.setColorAt(0.5, QColor("#272727"))
            gradient.setColorAt(1.0, QColor("#202020"))
            texture = self._dark_texture
            border = QColor("#58534F")

        if not self.isEnabled():
            gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            gradient.setColorAt(0.0, QColor("#625D59"))
            gradient.setColorAt(1.0, QColor("#494542"))

        painter.setClipPath(path)
        painter.fillPath(path, QBrush(gradient))
        if not texture.isNull():
            painter.save()
            painter.setOpacity(0.20)
            painter.drawTiledPixmap(self.rect(), texture)
            painter.restore()
        overlay = QColor(
            255,
            255,
            255,
            7 if self.role == self.PRIMARY else (17 if self.underMouse() and self.isEnabled() else 7),
        )
        painter.fillPath(path, overlay)
        if self.isDown() and self.isEnabled():
            painter.fillPath(path, QColor(0, 0, 0, 35))
        painter.setClipping(False)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.role != self.PRIMARY:
            painter.setPen(QPen(border, 1.2))
            painter.drawPath(path)
            painter.setPen(QPen(QColor(255, 255, 255, 22), 0.8))
            painter.drawPath(
                self._shape(
                    rect.adjusted(1.8, 1.8, -1.8, -1.8),
                    max(4.0, radius - 1.5),
                )
            )

        text_color = QColor("#F8F1EC" if use_red else "#D8D2CD")
        if not self.isEnabled():
            text_color = QColor("#B8B0AA")
        painter.setPen(text_color)
        font = self.font()
        font.setFamily("Georgia")
        if emphasize_interaction or bool(self.property("boldActionText")):
            font.setWeight(QFont.Weight.Bold)
        painter.setFont(font)

        # Primary actions are text-only. The previous Download/Record glyph and
        # divider are intentionally removed from the approved Home design.
        show_download_glyph = False
        if show_download_glyph:
            divider_x = self.width() - max(34, round(self.height() * 1.05))
            painter.setPen(QPen(QColor(255, 244, 238, 90), 1.0))
            painter.drawLine(divider_x, round(self.height() * 0.20), divider_x, round(self.height() * 0.80))
            painter.setPen(QPen(text_color, max(1.5, self.height() * 0.045), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            cx = round((divider_x + self.width()) / 2)
            cy = round(self.height() * 0.47)
            shaft = max(5, round(self.height() * 0.19))
            painter.drawLine(cx, cy - shaft, cx, cy + shaft // 2)
            painter.drawLine(cx, cy + shaft // 2, cx - round(shaft * 0.55), cy)
            painter.drawLine(cx, cy + shaft // 2, cx + round(shaft * 0.55), cy)
            tray_y = round(self.height() * 0.72)
            tray_half = max(6, round(self.height() * 0.20))
            painter.drawLine(cx - tray_half, tray_y, cx + tray_half, tray_y)
            painter.drawLine(cx - tray_half, tray_y, cx - tray_half, tray_y - max(2, round(self.height() * 0.08)))
            painter.drawLine(cx + tray_half, tray_y, cx + tray_half, tray_y - max(2, round(self.height() * 0.08)))
            text_rect = QRect(0, 0, divider_x, self.height())
        else:
            text_rect = self.rect()

        painter.setPen(text_color)
        nav_glyph = str(self.property("navGlyph") or "").strip().lower()
        if nav_glyph:
            icon_extent = min(text_rect.height() * 0.72, 24.0)
            icon_rect = QRectF(
                text_rect.left() + max(8.0, text_rect.height() * 0.20),
                text_rect.center().y() - icon_extent / 2.0,
                icon_extent,
                icon_extent,
            )
            self._draw_nav_glyph(painter, nav_glyph, icon_rect, text_color)
            label_rect = QRectF(text_rect).adjusted(
                icon_rect.width() + max(12.0, text_rect.height() * 0.32), 0, -5.0, 0
            )
            painter.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, self.text())
        else:
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, self.text())



class QualitySelectorField(QWidget):
    """Path-bar-shaped quality field with an in-surface direction arrow."""

    toggle_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DownloadDecisionCombo")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._scale = 1.0
        self._current_index = len(QUALITY_OPTIONS) - 1
        self._expanded = False

    def findText(self, value: str) -> int:
        try:
            return QUALITY_OPTIONS.index(str(value))
        except ValueError:
            return -1

    def setCurrentIndex(self, index: int) -> None:
        if 0 <= int(index) < len(QUALITY_OPTIONS):
            self._current_index = int(index)
            self.update()

    def currentText(self) -> str:
        return QUALITY_OPTIONS[self._current_index]

    def set_expanded(self, expanded: bool) -> None:
        expanded = bool(expanded)
        if self._expanded == expanded:
            return
        self._expanded = expanded
        self.update()

    def is_expanded(self) -> bool:
        return self._expanded

    def set_visual_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self.toggle_requested.emit()
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.toggle_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = max(5.0, 8.0 * self._scale)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        gradient.setColorAt(0.0, QColor(236, 233, 231, 252))
        gradient.setColorAt(1.0, QColor(223, 220, 218, 252))
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.fillPath(path, QBrush(gradient))
        painter.setPen(QPen(QColor("#76201F") if self.hasFocus() else QColor("#985653"), max(1.0, self._scale)))
        painter.drawPath(path)

        font = QFont("Georgia")
        font.setPixelSize(max(9, round(14 * self._scale)))
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor("#4A4542"))
        left_pad = max(7, round(14 * self._scale))
        right_pad = max(28, round(34 * self._scale))
        text_rect = QRectF(
            left_pad,
            0,
            max(0, self.width() - left_pad - right_pad),
            self.height(),
        )
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.currentText())

        # The path-bar arrow points down when collapsed and flips upward while
        # the integrated tab is extended.
        cx = self.width() - max(18, round(24 * self._scale))
        cy = self.height() / 2.0
        half_w = max(4.0, 5.5 * self._scale)
        half_h = max(2.5, 3.5 * self._scale)
        arrow = QPainterPath()
        if self._expanded:
            arrow.moveTo(cx - half_w, cy + half_h)
            arrow.lineTo(cx, cy - half_h)
            arrow.lineTo(cx + half_w, cy + half_h)
        else:
            arrow.moveTo(cx - half_w, cy - half_h)
            arrow.lineTo(cx, cy + half_h)
            arrow.lineTo(cx + half_w, cy - half_h)
        arrow.closeSubpath()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#6F6965"))
        painter.drawPath(arrow)


class QualityOptionsTab(QWidget):
    """Integrated quality list that rises behind the Home function bar."""

    option_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QualityOptionsTab")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setMouseTracking(True)
        self._scale = 1.0
        self._current_index = len(QUALITY_OPTIONS) - 1
        self._hover_index = -1
        self.hide()

    def set_visual_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        self.update()

    def set_current_value(self, value: str) -> None:
        try:
            self._current_index = QUALITY_OPTIONS.index(str(value))
        except ValueError:
            self._current_index = len(QUALITY_OPTIONS) - 1
        self.update()

    def _logical_row_at(self, point: QPoint) -> int:
        y = point.y() / self._scale if self._scale else point.y()
        y -= QUALITY_OPTION_TOP_PADDING
        if y < 0:
            return -1
        index = int(y // QUALITY_OPTION_ROW_HEIGHT)
        return index if 0 <= index < len(QUALITY_OPTIONS) else -1

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        index = self._logical_row_at(event.position().toPoint())
        if index != self._hover_index:
            self._hover_index = index
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        if self._hover_index != -1:
            self._hover_index = -1
            self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            index = self._logical_row_at(event.position().toPoint())
            if 0 <= index < len(QUALITY_OPTIONS):
                self.option_selected.emit(QUALITY_OPTIONS[index])
                event.accept()
                return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        width = float(self.width())
        height = float(self.height())
        radius = max(5.0, 8.0 * self._scale)

        # Only the top corners are rounded. The straight sides continue below
        # the visible list and disappear behind the full top section of the
        # function bar, making this one extension of the path-bar surface.
        shell = QPainterPath()
        shell.moveTo(0.5, height)
        shell.lineTo(0.5, radius)
        shell.quadTo(0.5, 0.5, radius, 0.5)
        shell.lineTo(width - radius, 0.5)
        shell.quadTo(width - 0.5, 0.5, width - 0.5, radius)
        shell.lineTo(width - 0.5, height)
        shell.closeSubpath()
        gradient = QLinearGradient(0, 0, 0, height)
        gradient.setColorAt(0.0, QColor(236, 233, 231, 252))
        gradient.setColorAt(1.0, QColor(223, 220, 218, 252))
        painter.fillPath(shell, QBrush(gradient))
        painter.setPen(QPen(QColor("#985653"), max(1.0, self._scale)))
        painter.drawPath(shell)

        font = QFont("Georgia")
        font.setPixelSize(max(9, round(14 * self._scale)))
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        row_h = QUALITY_OPTION_ROW_HEIGHT * self._scale
        top = QUALITY_OPTION_TOP_PADDING * self._scale
        text_pad = max(7, round(14 * self._scale))

        for index, option in enumerate(QUALITY_OPTIONS):
            row = QRectF(1.0, top + index * row_h, max(0.0, width - 2.0), row_h)
            if index == self._current_index:
                # Approved restrained rose selection treatment.
                painter.fillRect(row, QColor(152, 86, 83, 38))
                painter.setPen(QColor("#76201F"))
            elif index == self._hover_index:
                painter.fillRect(row, QColor(152, 86, 83, 20))
                painter.setPen(QColor("#4A4542"))
            else:
                painter.setPen(QColor("#4A4542"))
            text_rect = QRectF(text_pad, row.top(), max(0.0, row.width() - text_pad * 2), row.height())
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, option)


class DownloadQualityBar(QWidget):
    """Quality selector/actions that reform inside the Home function bar."""

    quality_confirmed = Signal(str)
    preview_requested = Signal(str)
    cancelled = Signal()
    options_visibility_changed = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DownloadQualityBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._scale = 1.0

        # The quality prompt is rendered by Home's canonical radio-message
        # surface. This widget owns only the selector and action controls.
        self.quality_combo = QualitySelectorField(self)
        self.quality_combo.toggle_requested.connect(self._toggle_options)

        overlay_parent = parent.parentWidget() if parent is not None else None
        self.quality_options_tab = QualityOptionsTab(overlay_parent)
        self.quality_options_tab.option_selected.connect(self._option_selected)

        self.confirm_button = GhostbloodStoneButton(
            GhostbloodStoneButton.PRIMARY, "Confirm", self
        )
        self.confirm_button.setObjectName("PrimaryButton")
        self.confirm_button.clicked.connect(self._confirm)

        self.cancel_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Cancel", self
        )
        self.cancel_button.setObjectName("DownloadStepCancelButton")
        self.cancel_button.clicked.connect(self._cancel)

        # Preview is an optional step of the normal download flow: it plays
        # the item at the chosen quality and returns here to Confirm.
        self.preview_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Preview", self
        )
        self.preview_button.setObjectName("DownloadStepPreviewButton")
        self.preview_button.clicked.connect(self._preview)
        self.preview_button.hide()

        # Audio Format for this download only. Shown only when Quality is
        # "Ask every time" and the download is audio; preset to the setting.
        self.audio_format_combo = QComboBox(self)
        self.audio_format_combo.setObjectName("DownloadStepAudioFormat")
        self.audio_format_combo.setToolTip("Audio Format for this download only")
        for key in AUDIO_FORMATS:
            self.audio_format_combo.addItem(AUDIO_FORMAT_LABELS[key], key)
        self.audio_format_combo.hide()

        self.hide()

    def set_preview_available(self, available: bool) -> None:
        self.preview_button.setVisible(bool(available))

    def preview_available(self) -> bool:
        return not self.preview_button.isHidden()

    def _preview(self, _checked: bool = False) -> None:
        value = self.current_value()
        if value:
            self.collapse_options()
            self.preview_requested.emit(value)

    def set_texture(self, dark_path: Path, red_path: Path) -> None:
        self.confirm_button.set_textures(dark_path, red_path)
        self.cancel_button.set_textures(dark_path, red_path)
        self.preview_button.set_textures(dark_path, red_path)

    def configure(self, default: str, audio_format: str = "") -> None:
        """``audio_format`` non-empty shows the Audio Format dropdown, preset to it."""
        if audio_format:
            value = normalize_audio_format(audio_format)
            self.audio_format_combo.setCurrentIndex(AUDIO_FORMATS.index(value))
            self.audio_format_combo.show()
        else:
            self.audio_format_combo.hide()
        index = self.quality_combo.findText(default)
        self.quality_combo.setCurrentIndex(index if index >= 0 else len(QUALITY_OPTIONS) - 1)
        self.quality_options_tab.set_current_value(self.quality_combo.currentText())
        self.collapse_options()
        self.apply_scale(self._scale)

    def current_value(self) -> str:
        return self.quality_combo.currentText().strip()

    def selected_audio_format(self) -> str:
        """The per-download Audio Format, or "" when the dropdown is not shown."""
        if self.audio_format_combo.isHidden():
            return ""
        return normalize_audio_format(self.audio_format_combo.currentData())

    def focus_primary_field(self) -> None:
        self.quality_combo.setFocus(Qt.FocusReason.OtherFocusReason)

    def position_options_tab(self, scale: float, card_x: int, card_y: int) -> None:
        # The tab is a sibling of the stone function bar and is deliberately
        # stacked behind it. Start from the selected field's *actual rendered*
        # geometry so its left edge, right edge, and width match the path bar
        # exactly at every scale. At 100% this width is PATH_BAR_WIDTH = 488.
        parent_card = self.parentWidget()
        field = self.quality_combo.geometry()
        if parent_card is None:
            return
        visible_height = round(QUALITY_OPTION_VISIBLE_HEIGHT * self._scale)
        overlap = field.y()
        self.quality_options_tab.setGeometry(
            parent_card.x() + field.x(),
            parent_card.y() - visible_height,
            field.width(),
            visible_height + overlap,
        )
        self.quality_options_tab.set_visual_scale(scale)
        self.quality_options_tab.stackUnder(parent_card)

    def options_expanded(self) -> bool:
        return not self.quality_options_tab.isHidden()

    def _toggle_options(self) -> None:
        if self.quality_options_tab.isHidden():
            self.quality_options_tab.set_current_value(self.current_value())
            self.quality_options_tab.show()
            parent_card = self.parentWidget()
            if parent_card is not None:
                self.quality_options_tab.stackUnder(parent_card)
            self.quality_combo.set_expanded(True)
            self.options_visibility_changed.emit(True)
        else:
            self.collapse_options()

    def _option_selected(self, value: str) -> None:
        index = self.quality_combo.findText(value)
        if index >= 0:
            self.quality_combo.setCurrentIndex(index)
            self.quality_options_tab.set_current_value(value)
        self.collapse_options()
        self.quality_combo.setFocus(Qt.FocusReason.OtherFocusReason)

    def collapse_options(self) -> None:
        was_expanded = not self.quality_options_tab.isHidden()
        self.quality_options_tab.hide()
        self.quality_combo.set_expanded(False)
        if was_expanded:
            self.options_visibility_changed.emit(False)

    def confirm(self) -> None:
        """Confirm with the quality currently chosen (used by Preview's Download)."""
        self._confirm()

    def _confirm(self, _checked: bool = False) -> None:
        value = self.current_value()
        if value:
            self.collapse_options()
            self.quality_confirmed.emit(value)

    def _cancel(self, _checked: bool = False) -> None:
        self.collapse_options()
        self.cancelled.emit()

    def hideEvent(self, event) -> None:
        self.collapse_options()
        super().hideEvent(event)

    def apply_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        self.quality_combo.set_visual_scale(self._scale)
        self.quality_combo.setGeometry(
            scaled_rect(
                self._scale,
                PATH_BAR_X,
                PATH_BAR_Y,
                PATH_BAR_WIDTH,
                PATH_BAR_HEIGHT,
            )
        )
        # Canonical action order: Cancel on the left, Confirm rightmost.
        self.cancel_button.setGeometry(scaled_rect(self._scale, 338, 58, 68, 37))
        self.confirm_button.setGeometry(scaled_rect(self._scale, 414, 58, 88, 37))
        self.preview_button.setGeometry(scaled_rect(self._scale, 262, 58, 68, 37))
        # Left of the buttons, in the row's free space, so the card keeps its size.
        self.audio_format_combo.setGeometry(scaled_rect(self._scale, PATH_BAR_X, 62, 128, 29))
        border = max(1, round(self._scale))
        radius = max(5, round(7 * self._scale))
        pad = max(6, round(8 * self._scale))
        font_px = max(9, round(12 * self._scale))
        self.audio_format_combo.setStyleSheet(
            f"""
            QComboBox {{
                background: rgba(239, 236, 233, 252); color: #4A4542;
                border: {border}px solid #985653; border-radius: {radius}px;
                padding: 0 {pad}px; font-family: Georgia; font-size: {font_px}px;
            }}
            QComboBox:focus {{ border-color: #76201F; }}
            QComboBox QAbstractItemView {{
                background: #EFECE9; color: #4A4542; selection-background-color: #76201F;
                selection-color: #FFF8F2; font-family: Georgia; font-size: {font_px}px;
            }}
            """
        )
        self.confirm_button.set_visual_scale(self._scale)
        self.cancel_button.set_visual_scale(self._scale)
        self.preview_button.set_visual_scale(self._scale)
        self.update()


class FolderPickerExtender(QWidget):
    """Custom folder navigator that grows from the Audio radio indicator."""

    folder_confirmed = Signal(str)
    selection_confirmed = Signal(str, str, str)
    cancelled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FolderPickerExtender")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._scale = 1.0
        self._texture = QPixmap()
        self._selected_path = Path.home()
        self._browse_root = Path.home()
        self._identity_required = False
        self._allow_filename = False

        self.path_edit = QLineEdit(self)
        self.path_edit.setObjectName("FolderPickerPath")
        self.path_edit.setClearButtonEnabled(False)
        self.path_edit.returnPressed.connect(self._path_entered)

        self.home_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Home", self
        )
        self.home_button.setObjectName("FolderPickerNavButton")
        self.home_button.clicked.connect(self._go_home)

        self.up_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Up", self
        )
        self.up_button.setObjectName("FolderPickerNavButton")
        self.up_button.clicked.connect(self._go_up)

        self.roots_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Roots", self
        )
        self.roots_button.setObjectName("FolderPickerNavButton")
        self.roots_button.clicked.connect(self._show_roots)

        self.selection_label = QLabel("Choose a folder", self)
        self.selection_label.setObjectName("FolderPickerSelection")
        self.selection_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )

        self.identity_label = QLabel("Artist information not found", self)
        self.identity_label.setObjectName("FolderPickerIdentityLabel")
        self.identity_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.artist_edit = QLineEdit(self)
        self.artist_edit.setObjectName("FolderPickerIdentityEdit")
        self.artist_edit.setPlaceholderText("Artist name (optional)")
        self.artist_edit.setClearButtonEnabled(False)
        self.filename_edit = QLineEdit(self)
        self.filename_edit.setObjectName("FolderPickerIdentityEdit")
        self.filename_edit.setPlaceholderText("Rename file (optional)")
        self.filename_edit.setClearButtonEnabled(False)
        self.identity_label.hide()
        self.artist_edit.hide()
        self.filename_edit.hide()

        self.model = QFileSystemModel(self)
        self.model.setFilter(
            QDir.Filter.AllDirs
            | QDir.Filter.NoDotAndDotDot
            | QDir.Filter.Drives
        )
        self.model.setRootPath("")

        self.tree = QTreeView(self)
        self.tree.setObjectName("FolderPickerTree")
        self.tree.setModel(self.model)
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(True)
        self.tree.setAnimated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.tree.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        for column in range(1, 4):
            self.tree.hideColumn(column)
        self.tree.clicked.connect(self._tree_clicked)
        self.tree.doubleClicked.connect(self._tree_double_clicked)

        self.confirm_button = GhostbloodStoneButton(
            GhostbloodStoneButton.PRIMARY, "Select Folder", self
        )
        self.confirm_button.setObjectName("PrimaryButton")
        self.confirm_button.clicked.connect(self._confirm)

        self.cancel_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Cancel", self
        )
        self.cancel_button.setObjectName("DownloadStepCancelButton")
        self.cancel_button.clicked.connect(self.cancelled.emit)

        self.hide()

    def set_texture(self, dark_path: Path, red_path: Path) -> None:
        self._texture = QPixmap(str(dark_path))
        for button in (
            self.home_button,
            self.up_button,
            self.roots_button,
            self.confirm_button,
            self.cancel_button,
        ):
            button.set_textures(dark_path, red_path)
        self.update()

    def configure(
        self,
        default: str,
        *,
        identify_artist: bool = False,
        suggested_filename: str = "",
        allow_filename: bool = True,
    ) -> None:
        raw = str(default).strip().strip('"')
        candidate = Path(raw).expanduser() if raw else Path.home() / "Downloads"
        candidate = self._nearest_existing_directory(candidate)
        self._identity_required = bool(identify_artist)
        self._allow_filename = bool(identify_artist and allow_filename)
        self.artist_edit.clear()
        self.filename_edit.clear()
        suggested = str(suggested_filename or "").strip()
        self.filename_edit.setPlaceholderText(
            f"Rename file (optional; current: {suggested[:42]})"
            if self._allow_filename and suggested
            else "Rename file (optional)"
        )
        self.identity_label.setVisible(self._identity_required)
        self.artist_edit.setVisible(self._identity_required)
        self.filename_edit.setVisible(self._allow_filename)
        self._set_browse_root(candidate, selected=candidate)
        self.apply_scale(self._scale)

    def identity_required(self) -> bool:
        return self._identity_required

    def selected_path(self) -> str:
        return str(self._selected_path)

    def focus_browser(self) -> None:
        if self._identity_required:
            self.artist_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.tree.setFocus(Qt.FocusReason.OtherFocusReason)

    @staticmethod
    def _nearest_existing_directory(path: Path) -> Path:
        candidate = path
        if candidate.exists() and candidate.is_file():
            candidate = candidate.parent
        while not candidate.exists() and candidate != candidate.parent:
            candidate = candidate.parent
        if candidate.exists() and candidate.is_dir():
            return candidate
        return Path.home()

    def _set_browse_root(self, root: Path, *, selected: Path | None = None) -> None:
        root = self._nearest_existing_directory(root)
        chosen = self._nearest_existing_directory(selected or root)
        self._browse_root = root
        self._selected_path = chosen
        self.path_edit.setText(str(chosen))
        self.path_edit.setCursorPosition(len(self.path_edit.text()))
        self.selection_label.setText(chosen.name or str(chosen))
        root_index = self.model.index(str(root))
        self.tree.setRootIndex(root_index)

        def select_current() -> None:
            index = self.model.index(str(chosen))
            if index.isValid():
                self.tree.setCurrentIndex(index)
                self.tree.scrollTo(index)

        QTimer.singleShot(0, select_current)

    def _select_index(self, index) -> Path | None:
        if not index.isValid():
            return None
        raw = self.model.filePath(index)
        if not raw:
            return None
        path = Path(raw)
        if not path.exists() or not path.is_dir():
            return None
        self._selected_path = path
        self.path_edit.setText(str(path))
        self.path_edit.setCursorPosition(len(self.path_edit.text()))
        self.selection_label.setText(path.name or str(path))
        return path

    def _tree_clicked(self, index) -> None:
        self._select_index(index)

    def _tree_double_clicked(self, index) -> None:
        path = self._select_index(index)
        if path is not None:
            self._set_browse_root(path, selected=path)

    def _path_entered(self) -> None:
        raw = self.path_edit.text().strip().strip('"')
        if not raw:
            return
        candidate = Path(raw).expanduser()
        if candidate.exists() and candidate.is_dir():
            self._set_browse_root(candidate, selected=candidate)
            return
        self.path_edit.setText(str(self._selected_path))
        self.path_edit.setCursorPosition(len(self.path_edit.text()))

    def _go_home(self, _checked: bool = False) -> None:
        self._set_browse_root(Path.home(), selected=Path.home())

    def _go_up(self, _checked: bool = False) -> None:
        current_root = self._browse_root
        parent = current_root.parent
        if parent == current_root:
            self._show_roots()
            return
        self._set_browse_root(parent, selected=current_root)

    def _show_roots(self, _checked: bool = False) -> None:
        self.tree.setRootIndex(self.model.index(""))
        self._browse_root = Path(self._selected_path.anchor or Path.home().anchor)
        self.path_edit.setText(str(self._selected_path))
        self.selection_label.setText(self._selected_path.name or str(self._selected_path))

    def _confirm(self, _checked: bool = False) -> None:
        raw = self.path_edit.text().strip().strip('"')
        candidate = Path(raw).expanduser() if raw else self._selected_path
        if not candidate.exists() or not candidate.is_dir():
            self.path_edit.setText(str(self._selected_path))
            return
        self._selected_path = candidate
        artist = self.artist_edit.text().strip() if self._identity_required else ""
        filename = self.filename_edit.text().strip() if self._allow_filename else ""
        self.selection_confirmed.emit(str(candidate), artist, filename)
        self.folder_confirmed.emit(str(candidate))

    def apply_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        font = QFont("Georgia")
        font.setPixelSize(max(9, round(13 * self._scale)))
        self.path_edit.setFont(font)
        self.tree.setFont(font)
        self.selection_label.setFont(font)
        self.identity_label.setFont(font)
        self.artist_edit.setFont(font)
        self.filename_edit.setFont(font)

        border = max(1, round(self._scale))
        radius = max(5, round(7 * self._scale))
        field_style = f"""
            QLineEdit {{
                background: rgba(239, 236, 233, 252);
                color: #4A4542;
                border: {border}px solid #985653;
                border-radius: {radius}px;
                padding: 0 {max(8, round(10 * self._scale))}px;
                selection-background-color: #76201F;
                selection-color: #FFF8F2;
            }}
            QLineEdit:focus {{
                border-color: #76201F;
            }}
        """
        self.path_edit.setStyleSheet(field_style)
        self.artist_edit.setStyleSheet(field_style)
        self.filename_edit.setStyleSheet(field_style)
        self.identity_label.setStyleSheet(
            "QLabel#FolderPickerIdentityLabel { color: #D8D2CD; background: transparent; }"
        )
        self.tree.setStyleSheet(
            f"""
            QTreeView#FolderPickerTree {{
                background: rgba(235, 231, 227, 248);
                alternate-background-color: rgba(226, 221, 217, 248);
                color: #4A4542;
                border: {border}px solid #6F6762;
                border-radius: {radius}px;
                padding: {max(3, round(4 * self._scale))}px;
                outline: none;
            }}
            QTreeView#FolderPickerTree::item {{
                min-height: {max(18, round(22 * self._scale))}px;
                border-radius: {max(3, round(4 * self._scale))}px;
            }}
            QTreeView#FolderPickerTree::item:selected {{
                background: #76201F;
                color: #FFF8F2;
            }}
            QTreeView#FolderPickerTree::item:hover:!selected {{
                background: rgba(152, 86, 83, 42);
            }}
            """
        )
        self.selection_label.setStyleSheet(
            "QLabel#FolderPickerSelection { color: #D8D2CD; background: transparent; }"
        )

        body_left = max(22, round(28 * self._scale))
        margin = max(8, round(11 * self._scale))
        path_height = max(27, round(32 * self._scale))
        nav_height = max(25, round(30 * self._scale))
        footer_height = max(28, round(34 * self._scale))
        gap = max(5, round(7 * self._scale))
        content_width = max(1, self.width() - body_left - (margin * 2))

        self.path_edit.setGeometry(
            body_left + margin,
            margin,
            content_width,
            path_height,
        )
        nav_y = margin + path_height + gap
        home_w = max(48, round(58 * self._scale))
        up_w = max(38, round(44 * self._scale))
        roots_w = max(48, round(58 * self._scale))
        self.home_button.setGeometry(body_left + margin, nav_y, home_w, nav_height)
        self.up_button.setGeometry(
            body_left + margin + home_w + gap, nav_y, up_w, nav_height
        )
        self.roots_button.setGeometry(
            body_left + margin + home_w + gap + up_w + gap,
            nav_y,
            roots_w,
            nav_height,
        )
        label_x = body_left + margin + home_w + gap + up_w + gap + roots_w + gap
        self.selection_label.setGeometry(
            label_x,
            nav_y,
            max(1, self.width() - margin - label_x),
            nav_height,
        )

        tree_y = nav_y + nav_height + gap
        if self._identity_required:
            identity_height = max(22, round(26 * self._scale))
            self.identity_label.setGeometry(
                body_left + margin,
                tree_y,
                content_width,
                identity_height,
            )
            tree_y += identity_height + gap
            field_height = max(27, round(31 * self._scale))
            if self._allow_filename:
                artist_width = max(120, round((content_width - gap) * 0.42))
                self.artist_edit.setGeometry(
                    body_left + margin, tree_y, artist_width, field_height
                )
                self.filename_edit.setGeometry(
                    body_left + margin + artist_width + gap,
                    tree_y,
                    max(1, content_width - artist_width - gap),
                    field_height,
                )
            else:
                self.artist_edit.setGeometry(
                    body_left + margin, tree_y, content_width, field_height
                )
            tree_y += field_height + gap
        footer_y = max(tree_y + 30, self.height() - margin - footer_height)
        self.tree.setGeometry(
            body_left + margin,
            tree_y,
            content_width,
            max(1, footer_y - tree_y - gap),
        )
        select_w = max(78, round(96 * self._scale))
        cancel_w = max(54, round(68 * self._scale))
        self.confirm_button.setGeometry(
            self.width() - margin - select_w,
            footer_y,
            select_w,
            footer_height,
        )
        self.cancel_button.setGeometry(
            self.width() - margin - select_w - gap - cancel_w,
            footer_y,
            cancel_w,
            footer_height,
        )
        for button in (
            self.home_button,
            self.up_button,
            self.roots_button,
            self.confirm_button,
            self.cancel_button,
        ):
            button.set_visual_scale(self._scale)
        self.update()

    def paintEvent(self, _event) -> None:
        paint_radio_extender_surface(self, self._texture, self._scale)


class DestinationPathEdit(QLineEdit):
    """Editable destination preview with a red filename component.

    The browser still navigates a real base destination folder.  Artist
    metadata is represented as a preview subfolder without changing the
    browser's selected root, so live artist edits can update the displayed
    final path without making a not-yet-created artist folder navigable.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._destination_folder = ""
        self._destination_subfolder = ""
        self._destination_filename = ""

    @staticmethod
    def _single_path_component(value: str) -> str:
        return safe_output_component(value)

    def set_destination(
        self,
        folder: str | Path,
        filename: str = "",
        *,
        subfolder: str = "",
    ) -> None:
        self._destination_folder = str(folder or "").strip()
        self._destination_subfolder = self._single_path_component(subfolder)
        self._destination_filename = self._single_path_component(filename)
        preview = Path(self._destination_folder)
        if self._destination_subfolder:
            preview = preview / self._destination_subfolder
        if self._destination_filename:
            preview = preview / self._destination_filename
        self.setText(str(preview))
        self.setCursorPosition(len(self.text()))
        self.update()

    def destination_folder(self) -> str:
        return self._destination_folder

    def destination_subfolder(self) -> str:
        return self._destination_subfolder

    def destination_filename(self) -> str:
        return self._destination_filename

    def folder_from_editor_text(self) -> str:
        raw = self.text().strip().strip('"')
        if not raw:
            return self._destination_folder

        candidate = Path(raw).expanduser()
        if candidate.exists() and candidate.is_dir():
            return str(candidate)

        # Unchanged live preview may contain an artist folder that does not
        # exist yet. Strip the preview-only filename/artist suffix and return
        # the real browser destination instead.
        expected = Path(self._destination_folder)
        if self._destination_subfolder:
            expected = expected / self._destination_subfolder
        if self._destination_filename:
            expected = expected / self._destination_filename
        try:
            if candidate == expected and Path(self._destination_folder).is_dir():
                return self._destination_folder
        except OSError:
            pass

        if self._destination_filename and candidate.name == self._destination_filename:
            parent = candidate.parent
            if self._destination_subfolder and parent.name == self._destination_subfolder:
                root = parent.parent
                if root.exists() and root.is_dir():
                    return str(root)
            if parent.exists() and parent.is_dir():
                return str(parent)
        return ""

    def paintEvent(self, event) -> None:
        # Preserve native editing/selection/cursor behavior while the user is
        # changing the path. Rich filename coloring resumes on focus-out.
        if self.hasFocus() or not self._destination_filename:
            super().paintEvent(event)
            return

        painter = QPainter(self)
        option = QStyleOptionFrame()
        self.initStyleOption(option)
        self.style().drawPrimitive(
            QStyle.PrimitiveElement.PE_PanelLineEdit, option, painter, self
        )
        contents = self.style().subElementRect(
            QStyle.SubElement.SE_LineEditContents, option, self
        ).adjusted(2, 0, -2, 0)

        painter.setFont(self.font())
        metrics = QFontMetrics(self.font())
        full = self.text()
        filename = self._destination_filename
        prefix = full[:-len(filename)] if full.endswith(filename) else full
        filename_width = metrics.horizontalAdvance(filename)
        available_prefix = max(0, contents.width() - filename_width)
        visible_prefix = metrics.elidedText(
            prefix, Qt.TextElideMode.ElideLeft, available_prefix
        )
        prefix_width = metrics.horizontalAdvance(visible_prefix)

        normal = self.palette().color(QPalette.ColorRole.Text)
        painter.setPen(normal)
        painter.drawText(
            QRectF(contents),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            visible_prefix,
        )
        file_rect = QRectF(contents)
        file_rect.setLeft(contents.left() + prefix_width)
        painter.setPen(QColor("#9B2E2A"))
        painter.drawText(
            file_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            filename,
        )


class ExplorerNavigationButton(QPushButton):
    """Compact Windows-Explorer-style navigation glyph button."""

    def __init__(self, glyph: str, tooltip: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._glyph = str(glyph)
        self._scale = 1.0
        self.setObjectName("ExplorerNavigationButton")
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_visual_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        enabled = self.isEnabled()
        hover = self.underMouse() and enabled
        pressed = self.isDown() and enabled

        if hover or pressed:
            fill = QColor(255, 255, 255, 24 if hover else 34)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(
                QRectF(self.rect()).adjusted(1, 1, -1, -1),
                max(3.0, 4.0 * self._scale),
                max(3.0, 4.0 * self._scale),
            )

        color = QColor("#D8D2CD") if enabled else QColor("#756F6B")
        pen = QPen(color, max(1.2, 1.55 * self._scale))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        arm = max(4.0, 5.2 * self._scale)
        stem = max(5.0, 6.5 * self._scale)

        if self._glyph == "back":
            painter.drawLine(QPointF(cx + stem, cy), QPointF(cx - stem, cy))
            painter.drawLine(QPointF(cx - stem, cy), QPointF(cx - stem + arm, cy - arm))
            painter.drawLine(QPointF(cx - stem, cy), QPointF(cx - stem + arm, cy + arm))
        elif self._glyph == "forward":
            painter.drawLine(QPointF(cx - stem, cy), QPointF(cx + stem, cy))
            painter.drawLine(QPointF(cx + stem, cy), QPointF(cx + stem - arm, cy - arm))
            painter.drawLine(QPointF(cx + stem, cy), QPointF(cx + stem - arm, cy + arm))
        elif self._glyph == "history":
            painter.drawLine(QPointF(cx - arm, cy - arm * 0.35), QPointF(cx, cy + arm * 0.55))
            painter.drawLine(QPointF(cx, cy + arm * 0.55), QPointF(cx + arm, cy - arm * 0.35))
        elif self._glyph == "up":
            painter.drawLine(QPointF(cx, cy + stem), QPointF(cx, cy - stem))
            painter.drawLine(QPointF(cx, cy - stem), QPointF(cx - arm, cy - stem + arm))
            painter.drawLine(QPointF(cx, cy - stem), QPointF(cx + arm, cy - stem + arm))


class FolderBrowserToggleButton(QPushButton):
    """Collapse/expand control for the native folder-browser region."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FolderBrowserToggleButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._scale = 1.0
        self._expanded = True
        self.set_expanded(True)

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.setText("Hide folder browser" if self._expanded else "Browse folders")
        self.update()

    def expanded(self) -> bool:
        return self._expanded

    def set_visual_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        font = QFont("Georgia")
        font.setPixelSize(max(9, round(12 * self._scale)))
        font.setWeight(QFont.Weight.Normal)
        self.setFont(font)
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        text_color = QColor("#D8D2CD") if self.isEnabled() else QColor("#8F8883")
        hover = self.underMouse() and self.isEnabled()

        # In the collapsed state the control becomes the pale browser-reveal row
        # from the approved concept. The expanded state remains a quiet footer
        # action on the function-bar stone.
        if not self._expanded:
            rect = QRectF(self.rect()).adjusted(0.7, 0.7, -0.7, -0.7)
            radius = max(5.0, 7.0 * self._scale)
            painter.setBrush(QColor(239, 236, 233, 252))
            painter.setPen(QPen(QColor(152, 86, 83), max(1.0, self._scale)))
            painter.drawRoundedRect(rect, radius, radius)
            text_color = QColor("#4A4542")
            if hover:
                painter.fillRect(rect.adjusted(1, 1, -1, -1), QColor(152, 86, 83, 16))

        painter.setPen(QPen(text_color, max(1.2, 1.5 * self._scale)))
        cy = self.height() / 2.0
        x = max(12.0, 15.0 * self._scale)
        half = max(3.5, 4.5 * self._scale)
        # Visible browser: up caret means collapse/hide. Hidden browser: down
        # caret means expand/show. This matches the Windows reference behavior.
        if self._expanded:
            painter.drawLine(QPointF(x - half, cy + half * 0.45), QPointF(x, cy - half * 0.45))
            painter.drawLine(QPointF(x, cy - half * 0.45), QPointF(x + half, cy + half * 0.45))
        else:
            painter.drawLine(QPointF(x - half, cy - half * 0.45), QPointF(x, cy + half * 0.45))
            painter.drawLine(QPointF(x, cy + half * 0.45), QPointF(x + half, cy - half * 0.45))

        painter.setFont(self.font())
        painter.setPen(text_color)
        text_rect = QRectF(self.rect()).adjusted(max(28.0, 31.0 * self._scale), 0, -8.0, 0)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())


class MetadataFieldsToggleButton(QPushButton):
    """Compact disclosure control for the artist/filename field pair."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MetadataFieldsToggleButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._scale = 1.0
        self._expanded = True
        self.setToolTip("Hide file details")

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.setToolTip("Hide file details" if self._expanded else "Show file details")
        self.update()

    def expanded(self) -> bool:
        return self._expanded

    def set_visual_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 22))
            painter.drawRoundedRect(
                QRectF(self.rect()).adjusted(1, 1, -1, -1),
                max(3.0, 4.0 * self._scale),
                max(3.0, 4.0 * self._scale),
            )
        color = QColor("#D8D2CD") if self.isEnabled() else QColor("#756F6B")
        pen = QPen(color, max(1.2, 1.55 * self._scale))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() / 2.0
        cy = self.height() / 2.0
        arm = max(3.5, 4.6 * self._scale)
        if self._expanded:
            # Up caret: fields are visible and can be collapsed.
            painter.drawLine(QPointF(cx - arm, cy + arm * 0.45), QPointF(cx, cy - arm * 0.45))
            painter.drawLine(QPointF(cx, cy - arm * 0.45), QPointF(cx + arm, cy + arm * 0.45))
        else:
            # Down caret: fields are hidden and can be restored.
            painter.drawLine(QPointF(cx - arm, cy - arm * 0.45), QPointF(cx, cy + arm * 0.45))
            painter.drawLine(QPointF(cx, cy + arm * 0.45), QPointF(cx + arm, cy - arm * 0.45))


class DownloadLocationBar(QWidget):
    """Folder-selection state contained by the Home function bar.

    The browser rectangle in this widget is a normal Qt placeholder. On Windows,
    the Course Builder-derived Explorer host is mounted directly beneath the
    top-level Ghostblood window and mapped over that rectangle, keeping the
    native Shell HWND outside the card/frame graphics-effect subtrees.
    """

    selection_confirmed = Signal(object)
    cancelled = Signal()
    browser_visibility_changed = Signal(bool)
    layout_changed = Signal()
    after_download_requested = Signal()

    EXPANDED_HEIGHT = 302
    EXPANDED_METADATA_COLLAPSED_HEIGHT = 264
    COLLAPSED_HEIGHT = 191
    COLLAPSED_METADATA_COLLAPSED_HEIGHT = 153

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DownloadLocationBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._scale = 1.0
        self._plan: DownloadLocationPlan | None = None
        self._browser_visible = True
        self._metadata_visible = True
        # Several queued items each get their own plan (name and destination).
        self._item_plans: list[DownloadLocationPlan] = []
        self._item_done: set[int] = set()
        self._item_seen: set[int] = set()
        self._item_defaults: list[Path] = []
        self._item_index = 0
        self._dest_touched: set[int] = set()

        self.path_edit = DestinationPathEdit(self)
        self.path_edit.setObjectName("FolderPickerPath")
        self.path_edit.setClearButtonEnabled(False)
        self.path_edit.returnPressed.connect(self._path_entered)

        # Match the ordinary Explorer navigation strip rather than presenting
        # Home / Up / Roots as large Ghostblood action buttons. The existing
        # Ghostblood path field remains the address control beside them.
        self.back_button = ExplorerNavigationButton("back", "Back", self)
        self.back_button.clicked.connect(self._go_back)
        self.forward_button = ExplorerNavigationButton("forward", "Forward", self)
        self.forward_button.clicked.connect(self._go_forward)
        self.history_button = ExplorerNavigationButton("history", "Locations", self)
        self.history_button.clicked.connect(self._show_navigation_menu)
        self.up_button = ExplorerNavigationButton("up", "Up", self)
        self.up_button.clicked.connect(self._go_up)

        # File metadata controls are always available in the location state.
        # Unknown artist status lives inside the artist field rather than as a
        # separate message competing with the navigation/path row.
        self.artist_edit = QLineEdit(self)
        self.artist_edit.setObjectName("FolderPickerIdentityEdit")
        self.artist_edit.setPlaceholderText("Artist name (optional)")
        self.artist_edit.setClearButtonEnabled(False)
        self.artist_edit.textChanged.connect(self._metadata_changed)

        self.filename_edit = QLineEdit(self)
        self.filename_edit.setObjectName("FolderPickerIdentityEdit")
        self.filename_edit.setPlaceholderText("Rename file (optional)")
        self.filename_edit.setClearButtonEnabled(False)
        self.filename_edit.textChanged.connect(self._metadata_changed)

        self.metadata_toggle = MetadataFieldsToggleButton(self)
        self.metadata_toggle.clicked.connect(self._toggle_metadata_visibility)

        # The Explorer placeholder is intentionally NOT constructed during
        # HomePage startup. Its Windows adapter creates the Course Builder native
        # host only after the location state is visible, and mounts that host as a
        # direct child of the top-level window rather than beneath download_card.
        self.browser: WindowsShellFolderBrowser | None = None

        self.browser_toggle = FolderBrowserToggleButton(self)
        self.browser_toggle.set_expanded(True)
        self.browser_toggle.clicked.connect(self._toggle_browser_visibility)

        self.confirm_button = GhostbloodStoneButton(
            GhostbloodStoneButton.PRIMARY, "Confirm", self
        )
        self.confirm_button.setObjectName("PrimaryButton")
        self.confirm_button.clicked.connect(self._confirm)

        self.cancel_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Cancel", self
        )
        self.cancel_button.setObjectName("DownloadStepCancelButton")
        self.cancel_button.clicked.connect(self.cancelled.emit)

        # Where finished downloads go next (only offered once Transfer is unlocked).
        self.after_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "After: keep here", self
        )
        self.after_button.setObjectName("LocationAfterDownload")
        self.after_button.setToolTip("Choose what happens to each file once it has downloaded")
        self.after_button.clicked.connect(lambda _c=False: self.after_download_requested.emit())
        self.after_button.hide()
        self._after_text = ""

        self.item_prev_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "<", self
        )
        self.item_prev_button.setObjectName("LocationItemPrevious")
        self.item_prev_button.setToolTip("Previous item")
        self.item_prev_button.clicked.connect(lambda: self._browse_item(-1))
        self.item_next_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, ">", self
        )
        self.item_next_button.setObjectName("LocationItemNext")
        self.item_next_button.setToolTip("Next item")
        self.item_next_button.clicked.connect(lambda: self._browse_item(1))
        self.item_label = QLabel("", self)
        self.item_label.setObjectName("LocationItemLabel")
        self.item_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.item_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        for widget in (self.item_prev_button, self.item_next_button, self.item_label):
            widget.hide()
        self.hide()

    def set_texture(self, dark_path: Path, red_path: Path) -> None:
        for button in (
            self.confirm_button,
            self.cancel_button,
            self.item_prev_button,
            self.item_next_button,
            self.after_button,
        ):
            button.set_textures(dark_path, red_path)

    def set_after_download_text(self, text: str | None) -> None:
        """Label for the after-download choice; None hides it (Transfer is locked)."""
        self._after_text = str(text or "")
        self.after_button.setText(self._after_text)
        self.after_button.setToolTip(self._after_text or "")
        self.apply_scale(self._scale)

    def configure_items(self, plans: list[DownloadLocationPlan]) -> None:
        """Location step for a queue: one plan per item, browsed with < and >."""
        plans = [plan for plan in plans if isinstance(plan, DownloadLocationPlan)]
        if not plans:
            raise ValueError("configure_items needs at least one plan")
        self.configure(plans[0])
        self._item_plans = plans
        self._item_defaults = [plan.destination_directory for plan in plans]
        self._item_index = 0
        self._dest_touched = set()
        self._item_done = set()
        self._item_seen = {0}
        self._sync_item_navigation()

    def item_count(self) -> int:
        return len(self._item_plans)

    def item_index(self) -> int:
        return self._item_index

    def _commit_item(self) -> None:
        if not self._item_plans or self._plan is None:
            return
        plan = self._plan.with_metadata(
            artist_name=self.artist_edit.text(),
            filename=self.filename_edit.text(),
        )
        self._item_plans[self._item_index] = plan
        if plan.destination_directory != self._item_defaults[self._item_index]:
            self._dest_touched.add(self._item_index)

    def _browse_item(self, step: int) -> None:
        count = len(self._item_plans)
        if count < 2:
            return
        self._commit_item()
        leaving = self._item_plans[self._item_index]
        target_index = (self._item_index + step) % count
        target = self._item_plans[target_index]
        if target_index not in self._dest_touched:
            # An item whose folder was never chosen follows the item just left.
            target = target.with_destination(leaving.destination_directory)
        if target_index not in self._item_seen and not target.artist_name.strip():
            # The artist carries over as editable starting text: keep it, change
            # it or clear it. An item with its own artist is left alone.
            target = target.with_metadata(artist_name=leaving.artist_name)
        self._item_seen.add(target_index)
        self._item_index = target_index
        self.configure(target, reset_view=False)
        self._sync_item_navigation()

    def _sync_item_navigation(self) -> None:
        multiple = len(self._item_plans) > 1
        self.item_label.setText(
            f"{self._item_index + 1} of {len(self._item_plans)}" if multiple else ""
        )
        for widget in (self.item_prev_button, self.item_next_button, self.item_label):
            widget.setVisible(multiple)
        if multiple:
            pending = len(self._item_plans) - len(self._item_done | {self._item_index})
            self.confirm_button.setText("Next" if pending > 0 else "Confirm")
        else:
            self.confirm_button.setText("Confirm")
        self.apply_scale(self._scale)

    def activate_browser(self) -> WindowsShellFolderBrowser:
        """Create the browser placeholder only for the active location state."""
        browser = self.browser
        if browser is None:
            browser = WindowsShellFolderBrowser(self)
            browser.setObjectName("DownloadWindowsShellBrowser")
            browser.folder_changed.connect(self._browser_folder_changed)
            browser.destination_candidate_changed.connect(
                self._browser_destination_candidate_changed
            )
            browser.navigation_state_changed.connect(self._set_navigation_state)
            browser.path_focus_requested.connect(self._focus_path_bar)
            browser.escape_requested.connect(self._native_escape_requested)
            self.browser = browser
        plan = self._require_plan()
        browser.navigate(plan.destination_directory)
        self._set_navigation_state(*browser.navigation_state())
        browser.setVisible(self._browser_visible)
        self.apply_scale(self._scale)
        browser.sync_native_host_geometry()
        return browser

    def release_browser(self) -> None:
        """Destroy the placeholder and its top-level native host when this state closes."""
        browser = self.browser
        if browser is None:
            return
        self.browser = None
        browser.hide()
        browser.shutdown()
        browser.deleteLater()
        current = self._plan.destination_directory if self._plan is not None else Path.home()
        self._set_navigation_state(False, False, current.parent != current)

    def configure(self, plan: DownloadLocationPlan, *, reset_view: bool = True) -> None:
        if not isinstance(plan, DownloadLocationPlan):
            raise TypeError("DownloadLocationBar requires a DownloadLocationPlan")
        if reset_view:
            self._item_plans = []
            self._item_defaults = []
            self._item_index = 0
            self._dest_touched = set()
            self._item_done = set()
            self._item_seen = set()
            self._sync_item_navigation_hidden()
        candidate = self._nearest_existing_directory(plan.destination_directory)
        self._plan = plan.with_destination(candidate)
        if reset_view:
            self._browser_visible = True
            self._metadata_visible = True
        self.browser_toggle.set_expanded(self._browser_visible)
        self.metadata_toggle.set_expanded(self._metadata_visible)
        self._set_navigation_state(False, False, candidate.parent != candidate)

        current = self._require_plan()
        self.artist_edit.blockSignals(True)
        self.filename_edit.blockSignals(True)
        self.artist_edit.setText(current.artist_name)
        self.artist_edit.setPlaceholderText(
            "Artist information not found (optional)"
            if current.artist_missing and not current.artist_name
            else "Artist name (optional)"
        )
        self.filename_edit.setText(current.filename if current.filename_editable else "")
        self.filename_edit.setPlaceholderText(
            "Rename file (optional)" if current.filename_editable else "Multiple files"
        )
        self.filename_edit.setEnabled(current.filename_editable)
        self.artist_edit.blockSignals(False)
        self.filename_edit.blockSignals(False)
        self._sync_metadata_visibility()
        self._refresh_destination_preview()
        if self.browser is not None:
            self.browser.navigate(current.destination_directory)
        self.apply_scale(self._scale)

    def _sync_item_navigation_hidden(self) -> None:
        self.item_label.setText("")
        for widget in (self.item_prev_button, self.item_next_button, self.item_label):
            widget.hide()

    def _require_plan(self) -> DownloadLocationPlan:
        if self._plan is None:
            raise RuntimeError("The download location state has not been configured.")
        return self._plan

    def current_plan(self) -> DownloadLocationPlan:
        return self._require_plan()

    def identity_required(self) -> bool:
        return self._require_plan().artist_missing

    def browser_visible(self) -> bool:
        return self._browser_visible

    def sync_browser_host_geometry(self) -> None:
        browser = self.browser
        if browser is not None:
            browser.sync_native_host_geometry()

    def preferred_height(self) -> int:
        if self._browser_visible:
            return (
                self.EXPANDED_HEIGHT
                if self._metadata_visible
                else self.EXPANDED_METADATA_COLLAPSED_HEIGHT
            )
        return (
            self.COLLAPSED_HEIGHT
            if self._metadata_visible
            else self.COLLAPSED_METADATA_COLLAPSED_HEIGHT
        )

    def selected_path(self) -> str:
        return str(self._require_plan().destination_directory)

    def focus_browser(self) -> None:
        if self._require_plan().artist_missing and self._metadata_visible:
            self.artist_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        elif self._browser_visible:
            self.activate_browser().focus_browser()
        else:
            self.path_edit.setFocus(Qt.FocusReason.OtherFocusReason)

    @staticmethod
    def _nearest_existing_directory(path: Path) -> Path:
        candidate = path
        if candidate.exists() and candidate.is_file():
            candidate = candidate.parent
        while not candidate.exists() and candidate != candidate.parent:
            candidate = candidate.parent
        if candidate.exists() and candidate.is_dir():
            return candidate
        return Path.home()

    def _browser_folder_changed(self, value: str) -> None:
        self._browser_destination_candidate_changed(value)

    def _browser_destination_candidate_changed(self, value: str) -> None:
        raw = str(value or "").strip()
        if not raw:
            return
        path = Path(raw).expanduser()
        if not path.exists() or not path.is_dir():
            return
        path = path.resolve(strict=False)
        self._plan = self._require_plan().with_destination(path)
        self._refresh_destination_preview()

    def _set_navigation_state(self, can_back: bool, can_forward: bool, can_up: bool) -> None:
        states = (
            (self.back_button, bool(can_back)),
            (self.forward_button, bool(can_forward)),
            (self.up_button, bool(can_up)),
        )
        for button, enabled in states:
            button.setEnabled(enabled)
            button.setCursor(
                Qt.CursorShape.PointingHandCursor
                if enabled
                else Qt.CursorShape.ArrowCursor
            )

    def _focus_path_bar(self) -> None:
        self.path_edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.path_edit.selectAll()

    def _native_escape_requested(self) -> None:
        # Native Shell focus bypasses Qt's ordinary key event path. Preserve the
        # same application-level Escape contract used by GhostbloodWindow,
        # including Shift+Escape restart, without changing Course Builder's host.
        top = self.window()
        if top is None:
            return
        modifiers = QApplication.keyboardModifiers()
        if (
            modifiers == Qt.KeyboardModifier.ShiftModifier
            and hasattr(top, "restart_application")
        ):
            QTimer.singleShot(0, top.restart_application)
            return
        QTimer.singleShot(0, top.close)

    def _path_entered(self) -> None:
        raw = self.path_edit.folder_from_editor_text()
        browser = self.activate_browser()
        if raw and browser.navigate(raw):
            self._browser_destination_candidate_changed(raw)
            return
        self._refresh_destination_preview()

    def _go_back(self, _checked: bool = False) -> None:
        self.activate_browser().navigate_back()

    def _go_forward(self, _checked: bool = False) -> None:
        self.activate_browser().navigate_forward()

    def _go_home(self, _checked: bool = False) -> None:
        self.activate_browser().navigate_home()

    def _go_up(self, _checked: bool = False) -> None:
        self.activate_browser().navigate_up()

    def _show_roots(self, _checked: bool = False) -> None:
        self.activate_browser().navigate_roots()

    def _show_navigation_menu(self, _checked: bool = False) -> None:
        menu = QMenu(self)
        menu.setObjectName("ExplorerNavigationMenu")
        home = menu.addAction("Home")
        roots = menu.addAction("This PC")
        home.triggered.connect(self._go_home)
        roots.triggered.connect(self._show_roots)
        menu.exec(self.history_button.mapToGlobal(QPoint(0, self.history_button.height())))

    def _metadata_changed(self, _text: str = "") -> None:
        current = self._require_plan()
        self._plan = current.with_metadata(
            artist_name=self.artist_edit.text(),
            filename=self.filename_edit.text(),
        )
        self._refresh_destination_preview()

    def _refresh_destination_preview(self) -> None:
        plan = self._require_plan()
        self.path_edit.set_destination(
            plan.destination_directory,
            plan.filename if plan.filename_editable else "",
            subfolder=plan.artist_name,
        )

    def _sync_metadata_visibility(self) -> None:
        self.artist_edit.setVisible(self._metadata_visible)
        self.filename_edit.setVisible(self._metadata_visible)
        self.metadata_toggle.set_expanded(self._metadata_visible)

    def _toggle_metadata_visibility(self, _checked: bool = False) -> None:
        self._metadata_visible = not self._metadata_visible
        self._sync_metadata_visibility()
        self.layout_changed.emit()
        self.apply_scale(self._scale)

    def _toggle_browser_visibility(self, _checked: bool = False) -> None:
        self._browser_visible = not self._browser_visible
        if self.browser is not None:
            self.browser.setVisible(self._browser_visible)
            self.browser.sync_native_host_geometry()
        self.browser_toggle.set_expanded(self._browser_visible)
        self.browser_visibility_changed.emit(self._browser_visible)
        self.apply_scale(self._scale)

    def _confirm(self, _checked: bool = False) -> None:
        current = self._require_plan()
        selected = (
            self.browser.selected_path().strip()
            if self._browser_visible and self.browser is not None
            else ""
        )
        raw_folder = self.path_edit.folder_from_editor_text()
        candidate = (
            Path(selected).expanduser()
            if selected
            else (Path(raw_folder).expanduser() if raw_folder else current.destination_directory)
        )
        if not candidate.exists() or not candidate.is_dir():
            candidate = current.destination_directory
        self._plan = current.with_destination(candidate).with_metadata(
            artist_name=self.artist_edit.text(),
            filename=self.filename_edit.text(),
        )
        self._refresh_destination_preview()
        if self._item_plans:
            self._commit_item()
            # Nothing starts until every queued item has been confirmed.
            self._item_done.add(self._item_index)
            count = len(self._item_plans)
            remaining = [
                (self._item_index + step) % count
                for step in range(1, count)
                if (self._item_index + step) % count not in self._item_done
            ]
            if remaining:
                self._browse_item(remaining[0] - self._item_index)
                return
            self.selection_confirmed.emit(list(self._item_plans))
            return
        self.selection_confirmed.emit(self._require_plan())

    def apply_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        font = QFont("Georgia")
        font.setPixelSize(max(9, round(13 * self._scale)))
        for widget in (
            self.path_edit,
            self.artist_edit,
            self.filename_edit,
        ):
            widget.setFont(font)

        border = max(1, round(self._scale))
        radius = max(5, round(7 * self._scale))
        field_style = f"""
            QLineEdit {{
                background: rgba(239, 236, 233, 252);
                color: #4A4542;
                border: {border}px solid #985653;
                border-radius: {radius}px;
                padding: 0 {max(8, round(10 * self._scale))}px;
                selection-background-color: #76201F;
                selection-color: #FFF8F2;
            }}
            QLineEdit:focus {{ border-color: #76201F; }}
        """
        self.path_edit.setStyleSheet(field_style)
        self.artist_edit.setStyleSheet(field_style)
        self.filename_edit.setStyleSheet(field_style)

        # Slightly roomier frame padding follows the approved browser concept
        # without changing the native Shell view itself.
        margin = max(9, round(12 * self._scale))
        path_height = max(27, round(32 * self._scale))
        nav_height = max(27, round(31 * self._scale))
        field_height = max(27, round(31 * self._scale))
        footer_height = max(28, round(34 * self._scale))
        toggle_height = max(27, round(32 * self._scale))
        gap = max(5, round(7 * self._scale))
        content_width = max(1, self.width() - margin * 2)

        # Windows Explorer navigation chrome and Ghostblood's existing path
        # field share one row, matching the approved concept.
        nav_button_w = max(28, round(34 * self._scale))
        nav_gap = max(1, round(2 * self._scale))
        nav_total = nav_button_w * 4 + nav_gap * 3
        nav_y = margin
        x = margin
        for button in (
            self.back_button, self.forward_button, self.history_button, self.up_button
        ):
            button.setGeometry(x, nav_y, nav_button_w, nav_height)
            x += nav_button_w + nav_gap
        path_x = margin + nav_total + gap
        self.path_edit.setGeometry(
            path_x, nav_y, max(1, self.width() - margin - path_x), path_height
        )

        body_y = nav_y + max(nav_height, path_height) + gap
        metadata_toggle_w = max(22, round(26 * self._scale))
        if self._metadata_visible:
            self.metadata_toggle.setGeometry(margin, body_y, metadata_toggle_w, field_height)
            fields_x = margin + metadata_toggle_w + gap
            fields_width = max(1, content_width - metadata_toggle_w - gap)
            artist_width = max(120, round((fields_width - gap) * 0.42))
            self.artist_edit.setGeometry(fields_x, body_y, artist_width, field_height)
            self.filename_edit.setGeometry(
                fields_x + artist_width + gap,
                body_y,
                max(1, fields_width - artist_width - gap),
                field_height,
            )
            body_y += field_height + gap
        else:
            self.metadata_toggle.setGeometry(margin, body_y, metadata_toggle_w, field_height)
            self.artist_edit.setGeometry(0, 0, 1, 1)
            self.filename_edit.setGeometry(0, 0, 1, 1)
            body_y += field_height + gap

        confirm_w = max(78, round(96 * self._scale))
        cancel_w = max(54, round(68 * self._scale))

        if self._browser_visible:
            footer_y = max(body_y + 32, self.height() - margin - footer_height)
            if self.browser is not None:
                self.browser.setGeometry(
                    margin,
                    body_y,
                    content_width,
                    max(1, footer_y - body_y - gap),
                )
                self.browser.show()
            toggle_w = max(130, round(175 * self._scale))
            self.browser_toggle.setGeometry(margin, footer_y, toggle_w, footer_height)
        else:
            if self.browser is not None:
                self.browser.hide()
            self.browser_toggle.setGeometry(
                margin, body_y, content_width, toggle_height
            )
            footer_y = body_y + toggle_height + gap

        self.confirm_button.setGeometry(
            self.width() - margin - confirm_w, footer_y, confirm_w, footer_height
        )
        self.cancel_button.setGeometry(
            self.width() - margin - confirm_w - gap - cancel_w,
            footer_y,
            cancel_w,
            footer_height,
        )
        left = margin + (toggle_w + gap if self._browser_visible else 0)
        room = (self.width() - margin - confirm_w - gap - cancel_w) - gap - left
        self.after_button.set_visual_scale(self._scale)
        shown = bool(self._after_text) and room >= max(96, round(110 * self._scale))
        if shown:
            self.after_button.setGeometry(left, footer_y, min(room, round(300 * self._scale)), footer_height)
        self.after_button.setVisible(shown)

        nav_item_w = max(26, round(30 * self._scale))
        label_w = max(54, round(66 * self._scale))
        toggle_offset = (
            max(130, round(175 * self._scale)) + gap if self._browser_visible else 0
        )
        item_x = margin + toggle_offset
        self.item_prev_button.setGeometry(item_x, footer_y, nav_item_w, footer_height)
        self.item_label.setGeometry(item_x + nav_item_w, footer_y, label_w, footer_height)
        self.item_next_button.setGeometry(
            item_x + nav_item_w + label_w, footer_y, nav_item_w, footer_height
        )
        label_font = QFont("Georgia")
        label_font.setPixelSize(max(9, round(13 * self._scale)))
        self.item_label.setFont(label_font)
        self.item_label.setStyleSheet("color: #E8E0DA; background: transparent; border: none;")

        for button in (
            self.back_button,
            self.forward_button,
            self.history_button,
            self.up_button,
            self.confirm_button,
            self.cancel_button,
            self.item_prev_button,
            self.item_next_button,
        ):
            button.set_visual_scale(self._scale)
        self.browser_toggle.set_visual_scale(self._scale)
        self.metadata_toggle.set_visual_scale(self._scale)
        # The actual Explorer host is a top-level sibling, so synchronize after
        # this complete layout pass. This covers ancestor recentering even when
        # the placeholder's own local geometry did not emit Move/Resize.
        self.sync_browser_host_geometry()
        self.update()


class DownloadCompleteExtender(QWidget):
    """In-window completion surface using the external radio-node geometry."""

    action_selected = Signal(str)
    rename_requested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("DownloadCompleteExtender")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._scale = 1.0
        self._texture = QPixmap()
        self.output_path = Path()
        self._unknown_artist = False
        self._rename_mode = False
        self._default_heading = "Download complete"
        self._indicator_parent_y: float | None = None

        self.heading = QLabel("Download complete", self)
        self.heading.setObjectName("DownloadCompleteHeading")
        self.file_label = QLabel("", self)
        self.file_label.setObjectName("DownloadCompleteFile")
        self.path_label = QLabel("", self)
        self.path_label.setObjectName("DownloadCompletePath")
        self.path_label.setWordWrap(True)
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.unknown_artist_label = QLabel("Artist could not be identified.", self)
        self.unknown_artist_label.setObjectName("DownloadCompleteUnknownArtist")
        self.organize_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Name Artist / Rename", self
        )
        self.organize_button.clicked.connect(self._begin_rename)

        self.artist_edit_label = QLabel("Artist", self)
        self.artist_edit_label.setObjectName("DownloadCompleteEditLabel")
        self.artist_edit = QLineEdit(self)
        self.artist_edit.setObjectName("DownloadCompleteArtistEdit")
        self.artist_edit.setClearButtonEnabled(False)

        self.file_edit_label = QLabel("File name", self)
        self.file_edit_label.setObjectName("DownloadCompleteEditLabel")
        self.file_edit = QLineEdit(self)
        self.file_edit.setObjectName("DownloadCompleteFileEdit")
        self.file_edit.setClearButtonEnabled(False)

        self.rename_status = QLabel("", self)
        self.rename_status.setObjectName("DownloadCompleteRenameStatus")
        self.rename_status.setWordWrap(False)

        self.rename_save_button = GhostbloodStoneButton(
            GhostbloodStoneButton.PRIMARY, "Save Changes", self
        )
        self.rename_cancel_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Cancel", self
        )
        self.rename_save_button.clicked.connect(self._submit_rename)
        self.rename_cancel_button.clicked.connect(self._cancel_rename)
        self.artist_edit.textChanged.connect(self._sync_rename_save_enabled)
        self.file_edit.textChanged.connect(self._sync_rename_save_enabled)

        self.internal_button = GhostbloodStoneButton(
            GhostbloodStoneButton.PRIMARY, "Open in Reliquary", self
        )
        self.external_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Open Externally", self
        )
        self.folder_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Open Folder", self
        )
        self.close_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Close", self
        )
        self.send_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Send to...", self
        )
        self._send_available = False
        self.send_button.clicked.connect(
            lambda _checked=False: self.action_selected.emit("send")
        )
        self.internal_button.clicked.connect(
            lambda _checked=False: self.action_selected.emit("internal")
        )
        self.external_button.clicked.connect(
            lambda _checked=False: self.action_selected.emit("external")
        )
        self.folder_button.clicked.connect(
            lambda _checked=False: self.action_selected.emit("folder")
        )
        self.close_button.clicked.connect(
            lambda _checked=False: self.action_selected.emit("close")
        )
        self._sync_mode_visibility()
        self.hide()

    def set_send_available(self, available: bool) -> None:
        self._send_available = bool(available)
        self._sync_mode_visibility()

    def configure(
        self, output_path: Path, *, heading: str = "", detail: str = ""
    ) -> None:
        """Show one finished download, or a finished queue (heading and detail).

        A queue passes its summary as ``detail``; the path is then its first
        finished file, used by Open in Reliquary and Open Folder.
        """
        self.output_path = Path(output_path)
        self._default_heading = heading or "Download complete"
        self._unknown_artist = bool(
            not detail
            and self.output_path.is_file()
            and self.output_path.parent.name.strip().casefold() == "unknown"
        )
        self._rename_mode = False
        self.file_label.setText(
            detail
            or (self.output_path.name if self.output_path.name else "Download folder")
        )
        self.path_label.setText(str(self.output_path))
        self.heading.setText(self._default_heading)
        self.artist_edit.clear()
        self.file_edit.setText(self.output_path.stem if self.output_path.is_file() else "")
        self.rename_status.clear()
        is_file = self.output_path.is_file()
        folder = self.output_path if self.output_path.is_dir() else self.output_path.parent
        self.internal_button.setEnabled(is_file)
        self.external_button.setEnabled(is_file)
        self.folder_button.setEnabled(folder.exists())
        self._sync_mode_visibility()
        self._sync_rename_save_enabled()
        self.apply_scale(self._scale)

    def preferred_height(self) -> int:
        return 234 if self._unknown_artist or self._rename_mode else 188

    def _body_left(self) -> int:
        # The completion card is the plain function-bar card: no radio node.
        return 0

    def _buttons_top(self) -> int:
        margin = max(9, round(12 * self._scale))
        return self.height() - margin - max(28, round(34 * self._scale))

    def set_indicator_anchor_y(self, parent_y: float | int) -> None:
        self._indicator_parent_y = float(parent_y)
        self.update()

    def _begin_rename(self, _checked: bool = False) -> None:
        if not self._unknown_artist or not self.output_path.is_file():
            return
        self._rename_mode = True
        self.heading.setText("Organize download")
        self.rename_status.clear()
        self._sync_mode_visibility()
        self._sync_rename_save_enabled()
        self.apply_scale(self._scale)
        self.artist_edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def _cancel_rename(self, _checked: bool = False) -> None:
        self._rename_mode = False
        self.heading.setText(self._default_heading)
        self.rename_status.clear()
        self._sync_mode_visibility()
        self.apply_scale(self._scale)

    def _submit_rename(self, _checked: bool = False) -> None:
        if not self.rename_save_button.isEnabled():
            return
        self.rename_status.clear()
        self.set_rename_busy(True)
        self.rename_requested.emit(
            self.artist_edit.text().strip(),
            self.file_edit.text().strip(),
        )

    def _sync_rename_save_enabled(self, _text: str = "") -> None:
        self.rename_save_button.setEnabled(
            bool(self.artist_edit.text().strip() and self.file_edit.text().strip())
        )

    def set_rename_busy(self, busy: bool) -> None:
        enabled = not bool(busy)
        self.artist_edit.setEnabled(enabled)
        self.file_edit.setEnabled(enabled)
        self.rename_cancel_button.setEnabled(enabled)
        if busy:
            self.rename_save_button.setEnabled(False)
        else:
            self._sync_rename_save_enabled()

    def show_rename_error(self, message: str) -> None:
        self.set_rename_busy(False)
        self.rename_status.setText(str(message).strip())
        self.rename_status.setToolTip(str(message).strip())
        self.apply_scale(self._scale)

    def _sync_mode_visibility(self) -> None:
        default_visible = not self._rename_mode
        for widget in (
            self.file_label,
            self.internal_button,
            self.folder_button,
            self.close_button,
        ):
            widget.setVisible(default_visible)
        # The path line and "Open Externally" are not part of the card; the
        # widgets stay so the "external" action and tooltips remain available.
        self.path_label.setVisible(False)
        self.external_button.setVisible(False)
        self.send_button.setVisible(bool(default_visible and self._send_available))

        unknown_visible = bool(default_visible and self._unknown_artist)
        self.unknown_artist_label.setVisible(unknown_visible)
        self.organize_button.setVisible(unknown_visible)

        for widget in (
            self.artist_edit_label,
            self.artist_edit,
            self.file_edit_label,
            self.file_edit,
            self.rename_status,
            self.rename_save_button,
            self.rename_cancel_button,
        ):
            widget.setVisible(self._rename_mode)

    def set_texture(self, dark_path: Path, red_path: Path) -> None:
        self._texture = QPixmap(str(dark_path))
        for button in (
            self.internal_button,
            self.external_button,
            self.folder_button,
            self.close_button,
            self.send_button,
            self.organize_button,
            self.rename_save_button,
            self.rename_cancel_button,
        ):
            button.set_textures(dark_path, red_path)
        self.update()

    def apply_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        body_left = max(22, round(28 * self._scale))
        margin = max(9, round(12 * self._scale))
        content_x = body_left + margin
        content_w = max(1, self.width() - content_x - margin)

        heading_font = QFont("Georgia")
        heading_font.setPixelSize(
            max(11, round((16 if self._rename_mode else 28) * self._scale))
        )
        heading_font.setWeight(QFont.Weight.Bold)
        self.heading.setFont(heading_font)
        file_font = QFont("Georgia")
        file_font.setPixelSize(max(9, round(14 * self._scale)))
        file_font.setWeight(QFont.Weight.DemiBold)
        self.file_label.setFont(file_font)
        path_font = QFont("Georgia")
        path_font.setPixelSize(max(8, round(10 * self._scale)))
        self.path_label.setFont(path_font)
        self.heading.setStyleSheet(
            "color: #FFF8F2; background: transparent; "
            f"font-family: Georgia; font-weight: 700; font-size: {heading_font.pixelSize()}px;"
        )
        self.file_label.setStyleSheet(
            "color: #F3ECE7; background: transparent; "
            f"font-family: Georgia; font-weight: 600; font-size: {file_font.pixelSize()}px;"
        )
        self.path_label.setStyleSheet("color: #CEC5BE; background: transparent;")
        secondary_font = QFont("Georgia")
        secondary_font.setPixelSize(max(8, round(10 * self._scale)))
        self.unknown_artist_label.setFont(secondary_font)
        self.artist_edit_label.setFont(secondary_font)
        self.file_edit_label.setFont(secondary_font)
        self.rename_status.setFont(secondary_font)
        self.unknown_artist_label.setStyleSheet(
            "color: #CEC5BE; background: transparent;"
        )
        self.artist_edit_label.setStyleSheet(
            "color: #D8D0CA; background: transparent;"
        )
        self.file_edit_label.setStyleSheet(
            "color: #D8D0CA; background: transparent;"
        )
        self.rename_status.setStyleSheet(
            "color: #E2827E; background: transparent;"
        )

        edit_font = QFont("Georgia")
        edit_font.setPixelSize(max(9, round(12 * self._scale)))
        self.artist_edit.setFont(edit_font)
        self.file_edit.setFont(edit_font)
        border = max(1, round(self._scale))
        radius = max(5, round(7 * self._scale))
        edit_padding = max(7, round(9 * self._scale))
        edit_style = f"""
            QLineEdit {{
                background: rgba(239, 236, 233, 252);
                color: #4A4542;
                border: {border}px solid #985653;
                border-radius: {radius}px;
                padding: 0 {edit_padding}px;
                selection-background-color: #76201F;
                selection-color: #FFF8F2;
            }}
            QLineEdit:focus {{ border-color: #76201F; }}
            QLineEdit:disabled {{
                background: rgba(211, 206, 201, 238);
                color: #77706B;
            }}
        """
        self.artist_edit.setStyleSheet(edit_style)
        self.file_edit.setStyleSheet(edit_style)

        body_x = self._body_left()
        body_w = max(1, self.width() - body_x - margin)
        if self._rename_mode:
            self.heading.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self.heading.setGeometry(
                content_x,
                margin,
                content_w,
                max(22, round(24 * self._scale)),
            )
        else:
            self.heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.file_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.heading.setGeometry(
                body_x, margin + round(26 * self._scale), body_w, round(40 * self._scale)
            )

        all_buttons = (
            self.internal_button,
            self.external_button,
            self.folder_button,
            self.close_button,
            self.send_button,
            self.organize_button,
            self.rename_save_button,
            self.rename_cancel_button,
        )
        for button in all_buttons:
            button.set_visual_scale(self._scale)

        if self._rename_mode:
            label_h = max(15, round(17 * self._scale))
            edit_h = max(26, round(30 * self._scale))
            artist_label_y = margin + round(31 * self._scale)
            artist_edit_y = artist_label_y + label_h
            file_label_y = artist_edit_y + edit_h + max(3, round(4 * self._scale))
            file_edit_y = file_label_y + label_h
            self.artist_edit_label.setGeometry(content_x, artist_label_y, content_w, label_h)
            self.artist_edit.setGeometry(content_x, artist_edit_y, content_w, edit_h)
            self.file_edit_label.setGeometry(content_x, file_label_y, content_w, label_h)
            self.file_edit.setGeometry(content_x, file_edit_y, content_w, edit_h)

            button_h = max(28, round(34 * self._scale))
            button_y = self.height() - margin - button_h
            status_h = max(14, round(16 * self._scale))
            self.rename_status.setGeometry(
                content_x,
                max(file_edit_y + edit_h + 1, button_y - status_h - 2),
                max(1, content_w - round(180 * self._scale)),
                status_h,
            )
            gap = max(5, round(7 * self._scale))
            save_w = self._button_width(self.rename_save_button, 24)
            cancel_w = self._button_width(self.rename_cancel_button, 24)
            right = self.width() - margin
            self.rename_save_button.setGeometry(right - save_w, button_y, save_w, button_h)
            self.rename_cancel_button.setGeometry(
                right - save_w - gap - cancel_w,
                button_y,
                cancel_w,
                button_h,
            )
            self.update()
            return

        self.file_label.setGeometry(
            body_x, margin + round(68 * self._scale), body_w, round(24 * self._scale)
        )
        self.file_label.setToolTip(str(self.output_path))

        button_h = max(28, round(34 * self._scale))
        button_y = self._buttons_top()
        if self._unknown_artist:
            notice_y = margin + round(96 * self._scale)
            notice_h = max(27, round(31 * self._scale))
            organize_w = self._button_width(self.organize_button, 22)
            self.organize_button.setGeometry(
                self.width() - margin - organize_w - round(10 * self._scale),
                notice_y,
                organize_w,
                notice_h,
            )
            self.unknown_artist_label.setGeometry(
                content_x,
                notice_y,
                max(1, self.organize_button.x() - content_x - max(7, round(9 * self._scale))),
                notice_h,
            )

        gap = max(7, round(10 * self._scale))
        row = (self.internal_button, self.folder_button, *((self.send_button,) if self._send_available else ()), self.close_button)
        floor = 84 if self._send_available else 104
        pad = 22 if self._send_available else 30
        natural = [self._button_width(b, pad) for b in row]
        widths = [max(w, round(floor * self._scale)) for w in natural]
        total = sum(widths) + gap * (len(row) - 1)
        if total > body_w:
            # Wider fonts (Georgia on Windows) can make the row longer than the
            # card: drop the minimum width first, then shrink evenly to fit.
            widths = natural
            room = max(len(row), body_w - gap * (len(row) - 1))
            if sum(widths) > room:
                factor = room / sum(widths)
                widths = [max(1, int(w * factor)) for w in widths]
            total = sum(widths) + gap * (len(row) - 1)
        x = body_x + max(0, (body_w - total) // 2)
        for button, width in zip(row, widths):
            button.setGeometry(x, button_y, width, button_h)
            x += width + gap
        self.update()

    def _button_width(self, button: GhostbloodStoneButton, horizontal_padding: int) -> int:
        metrics = QFontMetrics(button.font())
        padding = max(16, round(horizontal_padding * self._scale))
        return max(round(52 * self._scale), metrics.horizontalAdvance(button.text()) + padding)

    def paintEvent(self, _event) -> None:
        center_y = (
            self.height() / 2.0
            if self._indicator_parent_y is None
            else self._indicator_parent_y - self.y()
        )
        paint_radio_extender_surface(
            self, self._texture, self._scale, center_y=center_y, with_node=False
        )
        if self._rename_mode:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        body_x = self._body_left()
        right = self.width() - max(9, round(12 * self._scale))
        mid_x = (body_x + right) / 2.0
        margin = max(9, round(12 * self._scale))
        self._paint_sparkle(painter, mid_x, margin + 14 * self._scale, 11 * self._scale)
        divider_y = self._buttons_top() - round(14 * self._scale)
        line = QColor(255, 255, 255, 46)
        painter.setPen(QPen(line, max(1.0, self._scale)))
        gap = 14 * self._scale
        painter.drawLine(
            QPointF(body_x + 24 * self._scale, divider_y),
            QPointF(mid_x - gap, divider_y),
        )
        painter.drawLine(
            QPointF(mid_x + gap, divider_y),
            QPointF(right - 14 * self._scale, divider_y),
        )
        self._paint_sparkle(painter, mid_x, divider_y, 6 * self._scale)
        painter.end()

    @staticmethod
    def _paint_sparkle(painter: QPainter, cx: float, cy: float, radius: float) -> None:
        waist = radius * 0.28
        path = QPainterPath()
        path.moveTo(cx, cy - radius)
        path.quadTo(cx + waist * 0.3, cy - waist * 0.3, cx + radius, cy)
        path.quadTo(cx + waist * 0.3, cy + waist * 0.3, cx, cy + radius)
        path.quadTo(cx - waist * 0.3, cy + waist * 0.3, cx - radius, cy)
        path.quadTo(cx - waist * 0.3, cy - waist * 0.3, cx, cy - radius)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#C2403D"))
        painter.drawPath(path)


class SignInExtender(QWidget):
    """Function-bar card that asks for a username and password.

    The values go straight to a hidden browser that fills the site's own login
    page. Nothing typed here is saved; the fields are emptied as soon as they
    are sent.
    """

    submitted = Signal(str, str)
    code_submitted = Signal(str)
    browser_requested = Signal(str)
    cookie_file_requested = Signal()
    cancelled = Signal()

    TYPING_UNAVAILABLE_TEXT = (
        "Typing your details needs Edge or Chrome. "
        "Use your browser's sign-in or a cookies file instead."
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SignInExtender")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._scale = 1.0
        self._texture = QPixmap()
        self._mode = "form"  # form | busy | code
        self._view = "form"  # which screen "form" means: browser | form
        self._browsers: list[str] = []
        self._can_type = True
        self._notice = ""
        self._indicator_parent_y: float | None = None

        self.heading = QLabel("Sign in", self)
        self.heading.setObjectName("SignInHeading")
        self.message = QLabel("", self)
        self.message.setObjectName("SignInMessage")
        self.message.setWordWrap(True)
        self.user_edit = QLineEdit(self)
        self.user_edit.setObjectName("SignInUserEdit")
        self.user_edit.setPlaceholderText("Username or email")
        self.user_edit.setClearButtonEnabled(False)
        self.password_edit = QLineEdit(self)
        self.password_edit.setObjectName("SignInPasswordEdit")
        self.password_edit.setPlaceholderText("Password")
        self.password_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.code_edit = QLineEdit(self)
        self.code_edit.setObjectName("SignInCodeEdit")
        self.code_edit.setPlaceholderText("Code")
        self.note = QLabel("", self)
        self.note.setObjectName("SignInNote")
        self.note.setWordWrap(True)
        self.browser_combo = QComboBox(self)
        self.browser_combo.setObjectName("SignInBrowserChoice")
        self.status = QLabel("", self)
        self.status.setObjectName("SignInStatus")
        self.status.setWordWrap(False)
        self.typing_note = QLabel(self.TYPING_UNAVAILABLE_TEXT, self)
        self.typing_note.setObjectName("SignInTypingNote")
        self.typing_note.setWordWrap(True)
        self.typing_note.hide()
        # A third, smaller choice under the other two: a cookies.txt file.
        self.cookie_file_button = QPushButton("Use a cookies file\u2026", self)
        self.cookie_file_button.setObjectName("SignInCookieFile")
        self.cookie_file_button.setFlat(True)
        self.cookie_file_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cookie_file_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.cookie_file_button.setToolTip(
            "Export cookies for this site only, and delete the file when you're done."
        )
        self.cookie_file_button.clicked.connect(self._request_cookie_file)

        self.sign_in_button = GhostbloodStoneButton(GhostbloodStoneButton.PRIMARY, "Sign in", self)
        self.browser_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Use my browser's sign-in", self
        )
        self.cancel_button = GhostbloodStoneButton(GhostbloodStoneButton.SECONDARY, "Cancel", self)
        self.sign_in_button.clicked.connect(self._submit)
        self.browser_button.clicked.connect(self._toggle_view)
        self.cancel_button.clicked.connect(lambda _c=False: self.cancelled.emit())
        self.user_edit.returnPressed.connect(self.password_edit.setFocus)
        self.password_edit.returnPressed.connect(self._submit)
        self.code_edit.returnPressed.connect(self._submit)
        self.user_edit.textChanged.connect(self._sync_enabled)
        self.password_edit.textChanged.connect(self._sync_enabled)
        self.code_edit.textChanged.connect(self._sync_enabled)
        self.browser_combo.currentIndexChanged.connect(lambda _i: self._sync_mode())
        self.configure("this site")
        self.hide()

    # -- state ---------------------------------------------------------
    def configure(
        self,
        host: str,
        message: str = "",
        browsers: Sequence[str] = (),
        default: str = "",
        can_type: bool = True,
    ) -> None:
        self._mode = "form"
        self._notice = ""
        self._can_type = bool(can_type)
        self._browsers = [str(b) for b in browsers]
        self.browser_combo.blockSignals(True)
        self.browser_combo.clear()
        for key in self._browsers:
            self.browser_combo.addItem(key.title(), key)
        if default in self._browsers:
            self.browser_combo.setCurrentIndex(self._browsers.index(default))
        self.browser_combo.blockSignals(False)
        # 5a: without a browser that can be driven, never offer to type details.
        self._view = "browser" if (self._browsers or not self._can_type) else "form"
        self.heading.setText(f"Sign in to {host}")
        self._browser_message = message or (
            "Ghostblood can use the sign-in you already have in your browser. "
            "Nothing is copied or stored."
            if self._browsers
            else "Ghostblood can use a cookies file exported from your browser. "
            "Nothing is copied or stored."
        )
        self._form_message = (
            "Typed into a hidden browser, slowly like a person. It stops at the first warning from the site; nothing is kept."
        )
        self.note.setText(
            "You must already be signed in to this site in that browser. This can fail: "
            "Chrome and Edge lock or encrypt their cookies, especially while the browser "
            "is open (close it first), and some setups block reading them. Firefox is "
            "usually the most reliable, but no browser is guaranteed."
        )
        self.user_edit.clear()
        self.password_edit.clear()
        self.code_edit.clear()
        self.status.clear()
        self._sync_mode()

    def selected_browser(self) -> str:
        return str(self.browser_combo.currentData() or "")

    def can_type(self) -> bool:
        return self._can_type

    def _request_cookie_file(self, _checked: bool = False) -> None:
        if self._mode != "form":
            return
        self.status.clear()
        self.cookie_file_requested.emit()

    def show_loaded(self, text: str) -> None:
        """A short success notice in place of the card's message, then busy."""
        self._mode = "busy"
        self._notice = str(text)
        self.status.clear()
        self._sync_mode()

    def _toggle_view(self, _checked: bool = False) -> None:
        if self._mode != "form":
            return
        if self._view == "browser" and not self._can_type:
            return
        self._view = "form" if self._view == "browser" else "browser"
        self.status.clear()
        self._sync_mode()
        self.focus_first()

    def show_error(self, text: str) -> None:
        self._mode = "form"
        self._notice = ""
        self.status.setStyleSheet("color: #E2827E; background: transparent;")
        self.status.setText(str(text))
        self.status.setToolTip(str(text))
        self._sync_mode()

    def show_busy(self, text: str) -> None:
        self._mode = "busy" if self._mode != "code" else "busy"
        self.status.setStyleSheet("color: #D8D0CA; background: transparent;")
        self.status.setText(str(text))
        self.status.setToolTip(str(text))
        self._sync_mode()

    def ask_code(self, prompt: str) -> None:
        self._mode = "code"
        self.code_edit.clear()
        self.status.setStyleSheet("color: #D8D0CA; background: transparent;")
        self.status.setText(str(prompt)[:90])
        self.status.setToolTip(str(prompt))
        self._sync_mode()
        self.code_edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def _submit(self, _checked: bool = False) -> None:
        if self._mode == "code":
            code = self.code_edit.text().strip()
            if not code:
                return
            self.code_edit.clear()
            self._mode = "busy"
            self._sync_mode()
            self.code_submitted.emit(code)
            return
        if self._mode != "form":
            return
        if self._view == "browser":
            name = self.selected_browser()
            if name:
                self.status.clear()
                self.browser_requested.emit(name)
            return
        user, password = self.user_edit.text().strip(), self.password_edit.text()
        if not user or not password:
            return
        # Hand the values over and empty the fields straight away.
        self.user_edit.clear()
        self.password_edit.clear()
        self._mode = "busy"
        self.status.clear()
        self._sync_mode()
        self.submitted.emit(user, password)

    def _sync_enabled(self, _text: str = "") -> None:
        if self._mode == "form" and self._view == "browser":
            self.sign_in_button.setEnabled(bool(self.selected_browser()))
        elif self._mode == "form":
            self.sign_in_button.setEnabled(
                bool(self.user_edit.text().strip() and self.password_edit.text())
            )
        elif self._mode == "code":
            self.sign_in_button.setEnabled(bool(self.code_edit.text().strip()))

    def _sync_mode(self) -> None:
        browser = self._mode == "form" and self._view == "browser"
        form = self._mode == "form" and self._view == "form"
        code = self._mode == "code"
        busy = self._mode == "busy"
        self.user_edit.setVisible(form)
        self.password_edit.setVisible(form)
        self.code_edit.setVisible(code)
        has_browsers = bool(self._browsers)
        self.browser_combo.setVisible(browser and has_browsers)
        self.note.setVisible(browser and has_browsers)
        self.typing_note.setVisible(browser and not self._can_type)
        self.cookie_file_button.setVisible(browser or form)
        if self._notice:
            self.message.setText(self._notice)
        else:
            self.message.setText(self._browser_message if self._view == "browser" else self._form_message)
        self.sign_in_button.setVisible(form or code or (browser and has_browsers))
        if browser:
            self.sign_in_button.setText(f"Use {self.browser_combo.currentText()}")
        else:
            self.sign_in_button.setText("Send code" if code else "Sign in")
        self.browser_button.setVisible(
            (form and has_browsers) or (browser and self._can_type)
        )
        self.browser_button.setText(
            "Type my details instead" if browser else "Use my browser's sign-in"
        )
        self.cancel_button.setVisible(True)
        self.user_edit.setEnabled(not busy)
        self.password_edit.setEnabled(not busy)
        self.cookie_file_button.setEnabled(not busy)
        self._sync_enabled()
        self.apply_scale(self._scale)

    # Room for the "Use a cookies file…" line and the 5a typing note.
    COOKIE_LINE_HEIGHT = 24
    TYPING_NOTE_HEIGHT = 30

    def preferred_height(self) -> int:
        if self._mode == "code":
            return 236
        if self._view == "browser":
            height = (290 if self._browsers else 196) + self.COOKIE_LINE_HEIGHT
            if not self._can_type:
                height += self.TYPING_NOTE_HEIGHT
            return height
        return 236 + self.COOKIE_LINE_HEIGHT

    def set_indicator_anchor_y(self, parent_y: float | int) -> None:
        self._indicator_parent_y = float(parent_y)
        self.update()

    def set_texture(self, dark_path: Path, red_path: Path) -> None:
        self._texture = QPixmap(str(dark_path))
        for button in (self.sign_in_button, self.browser_button, self.cancel_button):
            button.set_textures(dark_path, red_path)
        self.update()

    def focus_first(self) -> None:
        if self._mode == "form" and self._view == "browser":
            target = self.browser_combo if self._browsers else self.cookie_file_button
        else:
            target = self.user_edit if self._mode == "form" else self.code_edit
        target.setFocus(Qt.FocusReason.OtherFocusReason)

    def _button_width(self, button: GhostbloodStoneButton, horizontal_padding: int) -> int:
        metrics = QFontMetrics(button.font())
        padding = max(16, round(horizontal_padding * self._scale))
        return max(round(52 * self._scale), metrics.horizontalAdvance(button.text()) + padding)

    def apply_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        s = self._scale
        margin = max(9, round(12 * s))
        content_x = margin + max(6, round(10 * s))
        content_w = max(1, self.width() - 2 * content_x)

        heading_px = max(12, round(22 * s))
        small_px = max(8, round(11 * s))
        self.heading.setStyleSheet(
            "color: #FFF8F2; background: transparent; font-family: Georgia; "
            f"font-weight: 700; font-size: {heading_px}px;"
        )
        self.message.setStyleSheet(
            "color: #CEC5BE; background: transparent; font-family: Georgia; "
            f"font-size: {small_px}px;"
        )
        status_color = "#E2827E" if "#E2827E" in self.status.styleSheet() else "#D8D0CA"
        self.status.setStyleSheet(
            f"color: {status_color}; background: transparent; font-family: Georgia; "
            f"font-size: {small_px}px;"
        )
        self.note.setStyleSheet(
            "color: #B7ADA6; background: transparent; font-family: Georgia; "
            f"font-size: {max(8, small_px - 1)}px;"
        )
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.typing_note.setStyleSheet(
            "color: #D8D0CA; background: transparent; font-family: Georgia; "
            f"font-size: {max(8, small_px - 1)}px;"
        )
        self.typing_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cookie_file_button.setStyleSheet(
            "QPushButton { color: #E7C9B8; background: transparent; border: none; "
            f"font-family: Georgia; font-size: {small_px}px; text-decoration: underline; padding: 0; }}"
            "QPushButton:hover { color: #FFF8F2; }"
            "QPushButton:focus { color: #FFF8F2; }"
            "QPushButton:disabled { color: #8E8580; }"
        )
        self.heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)

        border = max(1, round(s))
        radius = max(5, round(7 * s))
        pad = max(7, round(9 * s))
        edit_px = max(9, round(12 * s))
        style = f"""
            QLineEdit {{
                background: rgba(239, 236, 233, 252); color: #4A4542;
                border: {border}px solid #985653; border-radius: {radius}px;
                padding: 0 {pad}px; font-family: Georgia; font-size: {edit_px}px;
                selection-background-color: #76201F; selection-color: #FFF8F2;
            }}
            QLineEdit:focus {{ border-color: #76201F; }}
            QLineEdit:disabled {{ background: rgba(211, 206, 201, 238); color: #77706B; }}
        """
        for edit in (self.user_edit, self.password_edit, self.code_edit):
            edit.setStyleSheet(style)
        self.browser_combo.setStyleSheet(
            f"""
            QComboBox {{
                background: rgba(239, 236, 233, 252); color: #4A4542;
                border: {border}px solid #985653; border-radius: {radius}px;
                padding: 0 {pad}px; font-family: Georgia; font-size: {edit_px}px;
            }}
            QComboBox QAbstractItemView {{
                background: #EFECE9; color: #4A4542; selection-background-color: #76201F;
                selection-color: #FFF8F2; font-family: Georgia; font-size: {edit_px}px;
            }}
            """
        )

        self.heading.setGeometry(content_x, margin, content_w, round(32 * s))
        self.message.setGeometry(content_x, margin + round(34 * s), content_w, round(38 * s))
        edit_h = max(26, round(30 * s))
        first_y = margin + round(78 * s)
        gap = max(4, round(6 * s))
        self.user_edit.setGeometry(content_x, first_y, content_w, edit_h)
        self.password_edit.setGeometry(content_x, first_y + edit_h + gap, content_w, edit_h)
        self.code_edit.setGeometry(content_x, first_y + (edit_h + gap) // 2, content_w, edit_h)
        self.browser_combo.setGeometry(content_x, first_y, content_w, edit_h)
        self.note.setGeometry(content_x, first_y + edit_h + gap, content_w, round(70 * s))

        button_h = max(28, round(34 * s))
        button_y = self.height() - margin - button_h
        status_h = max(14, round(16 * s))
        status_y = button_y - status_h - max(3, round(5 * s))
        self.status.setGeometry(content_x, status_y, content_w, status_h)
        link_h = max(16, round(20 * s))
        link_y = status_y - link_h - max(2, round(3 * s))
        link_font = QFont("Georgia")
        link_font.setPixelSize(small_px)
        link_w = min(content_w, QFontMetrics(link_font).horizontalAdvance(
            self.cookie_file_button.text()) + max(12, round(16 * s)))
        self.cookie_file_button.setGeometry(content_x + (content_w - link_w) // 2, link_y, link_w, link_h)
        typing_h = max(22, round(28 * s))
        self.typing_note.setGeometry(content_x, link_y - typing_h - max(1, round(2 * s)), content_w, typing_h)
        if not self._browsers:
            # No browser list: the typing note sits right under the message.
            self.typing_note.move(content_x, first_y)
        for button in (self.sign_in_button, self.browser_button, self.cancel_button):
            button.set_visual_scale(s)
        buttons = [b for b in (self.sign_in_button, self.browser_button, self.cancel_button) if not b.isHidden()]
        widths = [max(self._button_width(b, 30), round(86 * s)) for b in buttons]
        spacing = max(7, round(10 * s))
        total = sum(widths) + spacing * max(0, len(buttons) - 1)
        if total > content_w and buttons:
            # Wider system fonts (Georgia on Windows): tighter padding first,
            # then share the row so no button runs past the card's edge.
            widths = [self._button_width(b, 16) for b in buttons]
            total = sum(widths) + spacing * max(0, len(buttons) - 1)
            if total > content_w:
                room = max(1, content_w - spacing * max(0, len(buttons) - 1))
                scale_down = room / max(1, sum(widths))
                widths = [max(1, int(w * scale_down)) for w in widths]
                total = sum(widths) + spacing * max(0, len(buttons) - 1)
        x = content_x + max(0, (content_w - total) // 2)
        for button, width in zip(buttons, widths):
            button.setGeometry(x, button_y, width, button_h)
            x += width + spacing
        self.update()

    def paintEvent(self, _event) -> None:
        center_y = (
            self.height() / 2.0
            if self._indicator_parent_y is None
            else self._indicator_parent_y - self.y()
        )
        paint_radio_extender_surface(
            self, self._texture, self._scale, center_y=center_y, with_node=False
        )


class ParallelDownloadsExtender(QWidget):
    """Function-bar card with one progress row per simultaneous download.

    Each row has its own X. The X offers "Return to queue" (the partial file is
    kept and the item runs again later) or "Remove" (the partial file is
    deleted). "Cancel all" stops everything and deletes every partial file.
    """

    row_action = Signal(int, str)  # queue index, "return" | "remove"
    cancel_all_requested = Signal()
    MAX_ROWS = 4  # up to three downloads plus the send that shares their queue

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ParallelDownloadsExtender")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._scale = 1.0
        self._texture = QPixmap()
        self._indicator_parent_y: float | None = None
        self._keys: list[int] = []
        self._rows_by_key: dict[int, dict] = {}

        self.heading = QLabel("Downloading", self)
        self.heading.setObjectName("ParallelHeading")
        self.row_titles: list[QLabel] = []
        self.row_tracks: list[DownloadProgressTrack] = []
        self.row_details: list[QLabel] = []
        self.row_buttons: list[GhostbloodStoneButton] = []
        for slot in range(self.MAX_ROWS):
            title = QLabel("", self)
            title.setObjectName("ParallelRowTitle")
            track = DownloadProgressTrack(self)
            detail = QLabel("", self)
            detail.setObjectName("ParallelRowDetail")
            button = GhostbloodStoneButton(GhostbloodStoneButton.SECONDARY, "\u00d7", self)
            button.setObjectName("ParallelRowCancel")
            button.setToolTip("Return to queue or remove")
            button.clicked.connect(lambda _c=False, n=slot: self._open_menu(n))
            for widget in (title, track, detail, button):
                widget.hide()
            self.row_titles.append(title)
            self.row_tracks.append(track)
            self.row_details.append(detail)
            self.row_buttons.append(button)
        self.cancel_all_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Cancel all", self
        )
        self.cancel_all_button.clicked.connect(lambda _c=False: self.cancel_all_requested.emit())
        self.hide()

    # -- content -------------------------------------------------------
    def set_heading(self, text: str) -> None:
        self.heading.setText(str(text))

    def set_rows(self, rows: list[dict]) -> None:
        rows = list(rows)[: self.MAX_ROWS]
        self._keys = [int(row["key"]) for row in rows]
        self._rows_by_key = {int(row["key"]): row for row in rows}
        for slot in range(self.MAX_ROWS):
            visible = slot < len(rows)
            for widget in (
                self.row_titles[slot], self.row_tracks[slot],
                self.row_details[slot], self.row_buttons[slot],
            ):
                widget.setVisible(visible)
            if not visible:
                continue
            row = rows[slot]
            title = str(row.get("title") or "")
            self.row_titles[slot].setText(title)
            self.row_titles[slot].setToolTip(title)
            percent = row.get("percent")
            if percent is None:
                self.row_tracks[slot].set_indeterminate(True)
            else:
                self.row_tracks[slot].set_percent(float(percent))
            self.row_details[slot].setText(str(row.get("detail") or ""))
            self.row_buttons[slot].setEnabled(bool(row.get("cancellable", True)))
        self.apply_scale(self._scale)

    def row_count(self) -> int:
        return len(self._keys)

    def _open_menu(self, slot: int) -> None:
        if not 0 <= slot < len(self._keys):
            return
        key = self._keys[slot]
        row = self._rows_by_key.get(key, {})
        menu = QMenu(self)
        if row.get("kind") == "send":
            if row.get("can_return", True):
                menu.addAction("Return to queue (send it later)").triggered.connect(
                    lambda _c=False: self.row_action.emit(key, "return")
                )
            menu.addAction("Remove (stop sending)").triggered.connect(
                lambda _c=False: self.row_action.emit(key, "remove")
            )
        else:
            menu.addAction("Return to queue (keep what is downloaded)").triggered.connect(
                lambda _c=False: self.row_action.emit(key, "return")
            )
            menu.addAction("Remove (delete what is downloaded)").triggered.connect(
                lambda _c=False: self.row_action.emit(key, "remove")
            )
        button = self.row_buttons[slot]
        menu.exec(button.mapToGlobal(QPoint(0, button.height())))

    def trigger_row_action(self, slot: int, action: str) -> None:
        if 0 <= slot < len(self._keys):
            self.row_action.emit(self._keys[slot], action)

    # -- geometry ------------------------------------------------------
    def preferred_height(self) -> int:
        return 96 + 52 * max(1, len(self._keys))

    def set_indicator_anchor_y(self, parent_y: float | int) -> None:
        self._indicator_parent_y = float(parent_y)
        self.update()

    def set_texture(self, dark_path: Path, red_path: Path) -> None:
        self._texture = QPixmap(str(dark_path))
        for button in (*self.row_buttons, self.cancel_all_button):
            button.set_textures(dark_path, red_path)
        self.update()

    def apply_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        s = self._scale
        margin = max(9, round(12 * s))
        content_x = margin + max(6, round(10 * s))
        content_w = max(1, self.width() - 2 * content_x)
        heading_px = max(11, round(17 * s))
        small_px = max(8, round(11 * s))
        self.heading.setStyleSheet(
            "color: #FFF8F2; background: transparent; font-family: Georgia; "
            f"font-weight: 700; font-size: {heading_px}px;"
        )
        self.heading.setGeometry(content_x, margin, content_w, round(26 * s))
        self.heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        button_w = max(26, round(30 * s))
        row_h = round(52 * s)
        y = margin + round(30 * s)
        for slot in range(self.MAX_ROWS):
            self.row_titles[slot].setStyleSheet(
                "color: #F1EAE4; background: transparent; font-family: Georgia; "
                f"font-size: {small_px + 1}px;"
            )
            self.row_details[slot].setStyleSheet(
                "color: #C9C0B9; background: transparent; font-family: Georgia; "
                f"font-size: {small_px}px;"
            )
            self.row_tracks[slot].set_visual_scale(s)
            self.row_buttons[slot].set_visual_scale(s)
            text_w = content_w - button_w - max(6, round(8 * s))
            self.row_titles[slot].setGeometry(content_x, y, text_w, round(17 * s))
            self.row_tracks[slot].setGeometry(content_x, y + round(19 * s), text_w, max(10, round(12 * s)))
            self.row_details[slot].setGeometry(content_x, y + round(33 * s), text_w, round(15 * s))
            self.row_buttons[slot].setGeometry(
                content_x + content_w - button_w, y + round(8 * s), button_w, button_w
            )
            y += row_h
        self.cancel_all_button.set_visual_scale(s)
        cancel_w = max(round(96 * s), 70)
        button_h = max(26, round(30 * s))
        self.cancel_all_button.setGeometry(
            content_x + (content_w - cancel_w) // 2, self.height() - margin - button_h, cancel_w, button_h
        )
        self.update()

    def paintEvent(self, _event) -> None:
        center_y = (
            self.height() / 2.0
            if self._indicator_parent_y is None
            else self._indicator_parent_y - self.y()
        )
        paint_radio_extender_surface(
            self, self._texture, self._scale, center_y=center_y, with_node=False
        )


class ApplicationConfirmationExtender(QWidget):
    """External radio-node surface for app confirmations and profile updates."""

    action_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ApplicationConfirmationExtender")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self._scale = 1.0
        self._texture = QPixmap()
        self._dark_texture_path = Path()
        self._red_texture_path = Path()
        self._action = ""
        self._indicator_parent_y: float | None = None
        self._choice_keys: list[str] = []

        self.heading = QLabel("", self)
        self.heading.setObjectName("ApplicationConfirmationHeading")
        self.message = QLabel("", self)
        self.message.setObjectName("ApplicationConfirmationMessage")
        self.message.setWordWrap(True)
        self.update_progress = DownloadProgressTrack(self)
        self.update_progress.setObjectName("ProfileUpdateProgress")
        self.update_progress.hide()

        self.confirm_button = GhostbloodStoneButton(
            GhostbloodStoneButton.PRIMARY, "Confirm", self
        )
        self.cancel_button = GhostbloodStoneButton(
            GhostbloodStoneButton.SECONDARY, "Cancel", self
        )
        self.confirm_button.clicked.connect(
            lambda _checked=False: self.action_selected.emit("confirm")
        )
        self.cancel_button.clicked.connect(
            lambda _checked=False: self.action_selected.emit("cancel")
        )

        self.choice_buttons: list[GhostbloodStoneButton] = []
        for index in range(4):
            button = GhostbloodStoneButton(
                GhostbloodStoneButton.SECONDARY, "", self
            )
            button.clicked.connect(
                lambda _checked=False, slot=index: self._emit_choice(slot)
            )
            button.hide()
            self.choice_buttons.append(button)
        self.hide()

    def _emit_choice(self, index: int) -> None:
        if 0 <= index < len(self._choice_keys):
            self.action_selected.emit(self._choice_keys[index])

    def _hide_choice_buttons(self) -> None:
        self._choice_keys = []
        for button in self.choice_buttons:
            button.hide()

    def _hide_update_progress(self) -> None:
        self.update_progress.hide()
        self.update_progress.reset()

    def configure(self, action: str) -> None:
        self._hide_choice_buttons()
        self._hide_update_progress()
        self.confirm_button.show()
        self.cancel_button.show()
        self._action = str(action or "").strip().lower()
        if self._action == "restart":
            self.heading.setText("Restart Ghostblood Reliquary?")
            self.message.setText("Ghostblood Reliquary will close and restart immediately.")
            self.confirm_button.setText("Restart")
        else:
            self._action = "close"
            self.heading.setText("Close Ghostblood Reliquary?")
            self.message.setText("Are you sure you want to close Ghostblood Reliquary?")
            self.confirm_button.setText("Close")
        self.cancel_button.setText("Cancel")
        self.apply_scale(self._scale)

    def configure_status(self, heading: str, message: str) -> None:
        self._action = "profile-update-status"
        self._hide_choice_buttons()
        self._hide_update_progress()
        self.heading.setText(str(heading))
        self.message.setText(str(message))
        self.confirm_button.hide()
        self.cancel_button.hide()
        self.apply_scale(self._scale)

    def configure_choices(
        self,
        heading: str,
        message: str,
        choices: list[tuple[str, str] | tuple[str, str, bool]],
    ) -> None:
        self._action = "profile-update-choice"
        self._hide_update_progress()
        self.heading.setText(str(heading))
        self.message.setText(str(message))
        self.confirm_button.hide()
        self.cancel_button.hide()
        normalized_choices: list[tuple[str, str, bool]] = []
        for item in choices[:4]:
            key = str(item[0])
            label = str(item[1])
            enabled = bool(item[2]) if len(item) > 2 else True
            normalized_choices.append((key, label, enabled))
        self._choice_keys = [key for key, _label, _enabled in normalized_choices]
        for index, button in enumerate(self.choice_buttons):
            if index < len(normalized_choices):
                _key, label, enabled = normalized_choices[index]
                button.setText(label)
                button.setEnabled(enabled)
                button.show()
            else:
                button.setEnabled(True)
                button.hide()
        self.apply_scale(self._scale)

    def configure_confirmation(
        self,
        heading: str,
        message: str,
        *,
        confirm_text: str = "Update",
        cancel_text: str = "Cancel",
    ) -> None:
        self._action = "profile-update-confirm"
        self._hide_choice_buttons()
        self._hide_update_progress()
        self.heading.setText(str(heading))
        self.message.setText(str(message))
        self.confirm_button.setText(str(confirm_text))
        self.cancel_button.setText(str(cancel_text))
        self.confirm_button.show()
        self.cancel_button.show()
        self.apply_scale(self._scale)

    def configure_progress(
        self,
        heading: str,
        message: str,
        percent: float | None,
    ) -> None:
        self._action = "profile-update-progress"
        self._hide_choice_buttons()
        self.heading.setText(str(heading))
        self.message.setText(str(message))
        self.confirm_button.hide()
        self.cancel_button.hide()
        self.update_progress.show()
        if percent is None:
            self.update_progress.set_indeterminate(True)
        else:
            self.update_progress.set_percent(percent)
        self.apply_scale(self._scale)

    def set_progress_status(
        self,
        message: str,
        percent: float | None,
    ) -> None:
        self.message.setText(str(message))
        self.update_progress.show()
        if percent is None:
            self.update_progress.set_indeterminate(True)
        else:
            self.update_progress.set_percent(percent)
        self.apply_scale(self._scale)

    def configure_notice(
        self,
        heading: str,
        message: str,
        *,
        button_text: str = "Close",
    ) -> None:
        self._action = "profile-update-notice"
        self._hide_choice_buttons()
        self._hide_update_progress()
        self.heading.setText(str(heading))
        self.message.setText(str(message))
        self.confirm_button.setText(str(button_text))
        self.confirm_button.show()
        self.cancel_button.hide()
        self.apply_scale(self._scale)

    def set_indicator_anchor_y(self, parent_y: float | int) -> None:
        self._indicator_parent_y = float(parent_y)
        self.update()

    def set_texture(self, dark_path: Path, red_path: Path) -> None:
        self._dark_texture_path = Path(dark_path)
        self._red_texture_path = Path(red_path)
        self._texture = QPixmap(str(dark_path))
        for button in (self.confirm_button, self.cancel_button, *self.choice_buttons):
            button.set_textures(dark_path, red_path)
        self.update()

    def apply_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        body_left = max(22, round(28 * self._scale))
        margin = max(10, round(13 * self._scale))
        content_x = body_left + margin
        content_w = max(1, self.width() - content_x - margin)

        heading_font = QFont("Georgia")
        heading_font.setPixelSize(max(11, round(16 * self._scale)))
        heading_font.setWeight(QFont.Weight.Bold)
        self.heading.setFont(heading_font)
        message_font = QFont("Georgia")
        message_font.setPixelSize(max(9, round(11 * self._scale)))
        self.message.setFont(message_font)
        self.heading.setStyleSheet("color: #FFF8F2; background: transparent;")
        self.message.setStyleSheet("color: #D8D0CA; background: transparent;")

        self.heading.setGeometry(
            content_x,
            margin,
            content_w,
            max(22, round(24 * self._scale)),
        )
        self.message.setGeometry(
            content_x,
            margin + round(31 * self._scale),
            content_w,
            max(38, round(52 * self._scale)),
        )
        progress_h = max(10, round(13 * self._scale))
        self.update_progress.setGeometry(
            content_x,
            margin + round(88 * self._scale),
            content_w,
            progress_h,
        )
        self.update_progress.set_visual_scale(self._scale)

        button_h = max(28, round(34 * self._scale))
        gap = max(6, round(8 * self._scale))
        button_y = max(
            round(83 * self._scale),
            self.height() - margin - button_h,
        )

        visible_choices = [button for button in self.choice_buttons if button.isVisible()]
        if visible_choices:
            available = max(1, self.width() - content_x - margin)
            total_gap = gap * max(0, len(visible_choices) - 1)
            button_w = max(round(68 * self._scale), (available - total_gap) // len(visible_choices))
            x = content_x
            for button in visible_choices:
                button.setGeometry(x, button_y, button_w, button_h)
                x += button_w + gap
        else:
            confirm_w = max(82, round(96 * self._scale))
            cancel_w = max(72, round(82 * self._scale))
            if self.confirm_button.isVisible() and self.cancel_button.isVisible():
                cancel_x = self.width() - margin - cancel_w
                confirm_x = cancel_x - gap - confirm_w
                self.confirm_button.setGeometry(confirm_x, button_y, confirm_w, button_h)
                self.cancel_button.setGeometry(cancel_x, button_y, cancel_w, button_h)
            elif self.confirm_button.isVisible():
                confirm_x = self.width() - margin - confirm_w
                self.confirm_button.setGeometry(confirm_x, button_y, confirm_w, button_h)

        for button in (self.confirm_button, self.cancel_button, *self.choice_buttons):
            button.set_visual_scale(self._scale)
        self.update()

    def paintEvent(self, _event) -> None:
        center_y = (
            self.height() / 2.0
            if self._indicator_parent_y is None
            else self._indicator_parent_y - self.y()
        )
        paint_radio_extender_surface(
            self, self._texture, self._scale, center_y=center_y
        )


class HomePage(QWidget):
    MODES = ("download",) + tuple(feature.id for feature in FUNCTIONS)

    message_logged = Signal(str)
    password_submitted = Signal(str)
    password_timed_out = Signal()
    music_visibility_changed = Signal(bool)
    download_quality_selected = Signal(str, str)  # quality, audio format ("" = setting)
    download_location_selected = Signal(object)
    download_step_cancelled = Signal()
    download_step_preview_requested = Signal(str)
    download_completion_action = Signal(str, str)
    sign_in_submitted = Signal(str, str)
    sign_in_code_submitted = Signal(str)
    sign_in_browser_requested = Signal(str)
    sign_in_cookie_file_requested = Signal()
    parallel_row_action = Signal(int, str)
    mode_changed = Signal(str)
    modes_changed = Signal(tuple)
    after_download_requested = Signal()
    parallel_cancel_all = Signal()
    sign_in_cancelled = Signal()
    download_completion_rename = Signal(str, str, str)

    def __init__(
        self,
        download_callback: Callable[[], None],
        cancel_callback: Callable[[], None],
        preview_callback: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("PageSurface")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._download_callback = download_callback
        self._cancel_callback = cancel_callback
        self._preview_callback = preview_callback or (lambda: None)
        self._tab_preview_active = False
        self._preview_unlocked = True
        self._music_unlocked = False
        self._music_player_requested = True
        self._password_mode = False
        self._password_attempt_open = False
        self._password_url_snapshot = ""
        self._unlock_mask = 0
        self._functional_secret_bits: tuple[int, ...] = (MUSIC_UNLOCK_BIT,)
        self._invalid_url_active = False
        self._invalid_url_animation: QParallelAnimationGroup | None = None
        self._invalid_url_retracting = False
        self._password_status_active = False
        self._password_status_retracting = False
        self._download_step_mode = ""
        self._download_step_animation: QPropertyAnimation | None = None
        self._download_step_transitioning = False
        self._folder_picker_active = False
        self._folder_picker_transitioning = False
        self._completion_active = False
        self._completion_transitioning = False
        self._completion_animation: QPropertyAnimation | None = None
        self._completion_path = ""
        self._signin_mode = False
        self._parallel_mode = False
        self._application_confirmation_visible = False
        self._external_radio_extender_active = False
        self._transient_status = ""
        self._transient_status_until = 0.0
        self._launch_handoff_phase = ""
        self._launch_expand_animation: QPropertyAnimation | None = None
        self._launch_target_card_geometry = QRect()
        self._launch_target_audio_geometry = QRect()
        self._launch_audio_center = QPoint()

        self.download_card = GhostbloodStonePanel(self)
        self.download_card.setObjectName("DownloadCard")
        self.download_card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        card_shadow = QGraphicsDropShadowEffect(self.download_card)
        card_shadow.setBlurRadius(32)
        card_shadow.setOffset(0, 8)
        card_shadow.setColor(QColor(67, 49, 43, 58))
        self.download_card.setGraphicsEffect(card_shadow)

        self.mode_tabs: dict[str, GhostbloodStoneButton] = {}
        for mode, label in (("download", "Download"),) + tuple(
            (feature.id, feature.label) for feature in FUNCTIONS
        ):
            button = GhostbloodStoneButton(GhostbloodStoneButton.TAB, label, self)
            button.setObjectName("ModeTab")
            button.clicked.connect(
                lambda _checked=False, selected=mode: self.set_mode(selected)
            )
            self.mode_tabs[mode] = button
        self.current_mode = "download"
        self.mode_tabs["download"].setProperty("selected", True)

        self.url_bar = HiddenPasscodeLineEdit(self.download_card)
        self.url_bar.setObjectName("UrlBar")
        self.url_bar.setPlaceholderText("Enter URL here...")
        self.url_bar.setClearButtonEnabled(False)
        self.url_bar.textChanged.connect(self._unified_url_changed)
        self.url_bar.returnPressed.connect(self._url_return_pressed)

        self.url_add_button = PlusControlButton(self)
        self.url_add_button.setObjectName("UrlAddButton")
        self.url_add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.url_add_button.setToolTip("Add this URL")
        self.url_add_button.clicked.connect(self.add_download_url)
        self.url_add_button.setEnabled(False)

        self.url_history_up_button = UrlHistoryChevronButton("up", self)
        self.url_history_up_button.setObjectName("UrlHistoryUpButton")
        self.url_history_up_button.setToolTip("Previous attempted URL")
        self.url_history_up_button.clicked.connect(self._url_history_previous)
        self.url_history_up_button.setEnabled(False)

        self.url_history_down_button = UrlHistoryChevronButton("down", self)
        self.url_history_down_button.setObjectName("UrlHistoryDownButton")
        self.url_history_down_button.setToolTip("Next attempted URL")
        self.url_history_down_button.clicked.connect(self._url_history_next)
        self.url_history_down_button.setEnabled(False)

        self.audio_radio = ScaledRadioButton("Audio", self.download_card)
        self.audio_radio.setObjectName("MediaChoice")
        self.video_radio = ScaledRadioButton("Video", self.download_card)
        self.video_radio.setObjectName("MediaChoice")
        self.audio_radio.setChecked(True)

        self.invalid_url_label = InlineValidationBubble(
            "Please enter a valid URL.", self.download_card
        )
        self.invalid_url_label.hide()
        self._invalid_url_timer = QTimer(self)
        self._invalid_url_timer.setSingleShot(True)
        self._invalid_url_timer.setInterval(2200)
        self._invalid_url_timer.timeout.connect(self._clear_invalid_url_message)

        self.media_group = QButtonGroup(self)
        self.media_group.setExclusive(True)
        self.media_group.addButton(self.audio_radio)
        self.media_group.addButton(self.video_radio)

        # The unlocked OST player is a compact, title-free control bar. It is
        # intentionally the only music interface in the application.
        self.mini_music_player = MusicMiniPlayer(parent=self)
        self.mini_music_player.hide()
        # The download queue is shown in the same bar slot. While anything is
        # queued it takes the music player's place; music keeps playing.
        self.queue_bar = QueueMiniBar(parent=self)
        self.queue_bar.hide()
        self._queue_view_index = 0
        self._queue_bar_was_wanted = False
        self._queue_status_memo: dict[str, str] = {}
        self.queue_bar.previous_requested.connect(lambda: self._queue_browse(-1))
        self.queue_bar.next_requested.connect(lambda: self._queue_browse(1))
        self.queue_bar.remove_requested.connect(self._queue_remove_shown)

        self.download_step_bar = DownloadQualityBar(self.download_card)
        self.download_step_bar.quality_confirmed.connect(
            lambda value: self.download_quality_selected.emit(
                value, self.download_step_bar.selected_audio_format()
            )
        )
        self.download_step_bar.cancelled.connect(self.download_step_cancelled.emit)
        self.download_step_bar.preview_requested.connect(
            self.download_step_preview_requested.emit
        )
        self.download_step_bar.options_visibility_changed.connect(
            self._quality_options_visibility_changed
        )
        self.download_step_bar.hide()

        self.folder_picker = DownloadLocationBar(self.download_card)
        self.folder_picker.selection_confirmed.connect(self._folder_picker_confirmed)
        self.folder_picker.after_download_requested.connect(self.after_download_requested)
        self.folder_picker.cancelled.connect(self._folder_picker_cancelled)
        self.folder_picker.browser_visibility_changed.connect(
            self._folder_browser_visibility_changed
        )
        self.folder_picker.layout_changed.connect(
            self._folder_picker_layout_changed
        )
        self.folder_picker.hide()

        self.download_complete = DownloadCompleteExtender(self)
        self.download_complete.action_selected.connect(self._download_complete_action_selected)
        self.download_complete.rename_requested.connect(self._download_complete_rename_requested)
        self.download_complete.hide()

        self.sign_in = SignInExtender(self)
        self.sign_in.submitted.connect(self.sign_in_submitted)
        self.sign_in.code_submitted.connect(self.sign_in_code_submitted)
        self.sign_in.browser_requested.connect(self.sign_in_browser_requested)
        self.sign_in.cookie_file_requested.connect(self.sign_in_cookie_file_requested)
        self.sign_in.cancelled.connect(self.sign_in_cancelled)
        self.sign_in.hide()
        self.parallel_card = ParallelDownloadsExtender(self)
        self.parallel_card.row_action.connect(self.parallel_row_action)
        self.parallel_card.cancel_all_requested.connect(self.parallel_cancel_all)
        self.parallel_card.hide()

        self.download_button = GhostbloodStoneButton(GhostbloodStoneButton.PRIMARY, "Download", self.download_card)
        self.download_button.setObjectName("PrimaryButton")
        # The Home primary action keeps one approved bold typography across
        # Download, Continue, Cancel, Stop, Record, and Preview states.
        self.download_button.setProperty("boldActionText", True)
        self.download_button.clicked.connect(self._primary_action)

        self.future_label = QLabel("", self.download_card)
        self.future_label.setObjectName("FutureFunctionLabel")
        self.future_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.future_label.setWordWrap(True)
        self.future_label.hide()

        from .transfer_page import TransferPanel

        self.transfer_panel = TransferPanel(self.download_card)
        self._transfer_layout_key: tuple | None = None

        # Active download controls occupy the exact same shell positions as
        # the idle URL, media choice, and Download controls.  The progress
        # path deliberately mirrors the pale URL field, while readable status
        # text grows from the same radio-indicator position used by Secrets.
        self.progress_bar = DownloadProgressTrack(self.download_card)
        self.progress_bar.hide()

        self.progress_status = InlineValidationBubble("", self.download_card)
        self.progress_status.setObjectName("ProgressStatusBubble")
        self.progress_status.hide()
        self._progress_queue_detail = ""
        self._status_suffix = ""

        self.bottom_version = QLabel(FOOTER_VERSION, self)
        self.bottom_version.setObjectName("BottomVersionLabel")
        self.bottom_version.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._scale_factor = 1.0
        self._stage = ""
        self._dot_count = 0
        self._progress_visible = False
        self._progress_preserve_url = False
        self._last_logged_message = ""
        self._queued_source_urls: list[str] = []
        # URL attempt history is populated only when the user actually invokes
        # Download/Record. Typing, editing, pasting, or deleting never adds it.
        self._attempted_url_history: list[str] = []
        self._attempted_url_history_index = 0
        self._url_history_navigating = False
        self._prepared_source_urls: tuple[str, ...] = ()
        self._queue_items: list[dict] = []
        self._queue_title = "Download Queue"
        self._queue_profile_name = ""
        self._known_live_urls: set[str] = set()
        self._recording_active = False
        self._controls_enabled = True
        self._cancel_enabled = False
        self._progress_confirmation_callback: Callable[[], None] | None = None
        self._progress_acknowledgement_callback: Callable[[], None] | None = None
        self._ellipsis_timer = QTimer(self)
        self._ellipsis_timer.setInterval(525)
        self._ellipsis_timer.timeout.connect(self._advance_ellipsis)
        self._progress_notice_timer = QTimer(self)
        self._progress_notice_timer.setSingleShot(True)
        self._progress_notice_timer.timeout.connect(self._clear_progress_notice)
        self._passcode_message_timer = QTimer(self)
        self._passcode_message_timer.setSingleShot(True)
        self._passcode_finish_timer = QTimer(self)
        self._passcode_finish_timer.setSingleShot(True)
        self._password_entry_timer = QTimer(self)
        self._password_entry_timer.setSingleShot(True)
        self._password_entry_timer.setInterval(300000)
        self._password_entry_timer.timeout.connect(self._password_entry_expired)
        self._passcode_feature_label = ""
        self._passcode_completion: Callable[[], None] | None = None
        self._passcode_message_timer.timeout.connect(
            self._show_passcode_unlock_message
        )
        self._passcode_finish_timer.timeout.connect(
            self._finish_passcode_result
        )
        self._unlock_reveal_animation = None
        self._set_progress_visible(False)
        self._sync_mode_visibility()

    def configure_visual_assets(self, data_folder: Path) -> None:
        dark = data_folder / "ghostblood-dark-stone.png"
        red = data_folder / "ghostblood-red-stone.png"
        self.download_card.set_texture(dark)
        for button in self.mode_tabs.values():
            button.set_textures(dark, red)
        self.download_button.set_textures(dark, red)
        self.invalid_url_label.set_texture(dark)
        self.progress_status.set_texture(dark)
        self.mini_music_player.set_texture(dark)
        self.queue_bar.set_texture(dark)
        self.mini_music_player.set_ost_root(data_folder / "ost")
        self.download_step_bar.set_texture(dark, red)
        self.folder_picker.set_texture(dark, red)
        self.download_complete.set_texture(dark, red)
        self.sign_in.set_texture(dark, red)
        self.parallel_card.set_texture(dark, red)
        self.transfer_panel.set_texture(dark, red)

    # Home was composed for a 706-pixel-wide page with the function bar at
    # x=91. A wider window keeps that composition and centres it.
    DESIGN_PAGE_WIDTH = 706
    DESIGN_CARD_X = 91

    def _home_card_x(self, scale: float | None = None) -> int:
        actual_scale = self._scale_factor if scale is None else float(scale)
        available_width = (self.width() / actual_scale) if actual_scale > 0 else self.DESIGN_PAGE_WIDTH
        extra = max(0.0, available_width - self.DESIGN_PAGE_WIDTH)
        return self.DESIGN_CARD_X + round(extra / 2.0)

    def apply_scale(self, scale: float) -> None:
        self._scale_factor = scale
        card_height = 110
        card_x = self._home_card_x(scale)
        card_width = 516
        available_width = (self.width() / scale) if scale > 0 else 698.0
        folder_bar_visible = bool(
            self.current_mode == "download"
            and not self._password_mode
            and not self._progress_visible
            and (self._folder_picker_active or self._folder_picker_transitioning)
        )
        if folder_bar_visible:
            # Folder selection is a larger form of the same function bar. Give
            # the approved OS-style navigation strip room beside the canonical
            # Ghostblood path field instead of shrinking that field to fit the
            # old 516px shell. Center the enlarged bar as one composition.
            card_height = self.folder_picker.preferred_height()
            card_width = min(660, max(516, round(available_width - 20)))
            card_x = max(0, round((available_width - card_width) / 2.0))
        if self.current_mode == "transfer" and self._mode_available("transfer"):
            from .transfer_page import PANEL_HEIGHT, PANEL_WIDTH

            card_height = PANEL_HEIGHT
            card_width = PANEL_WIDTH
            card_x = max(0, round((available_width - card_width) / 2.0))
        # Every temporary or persistent extension uses the same compact gap.
        extension_gap = 6
        music_height = 42
        show_download_step = bool(
            (self._download_step_mode or self._download_step_transitioning)
            and self.current_mode == "download"
            and not self._password_mode
            and not self._progress_visible
            and not self._completion_active
            and not self._completion_transitioning
        )
        show_music_bar = bool(
            (self._queue_bar_wanted() or (self._music_unlocked and self._music_player_requested))
            and self.current_mode == "download"
            and not self._password_mode
            and not show_download_step
            and not self._folder_picker_active
            and not self._folder_picker_transitioning
            and not self._completion_active
            and not self._completion_transitioning
        )
        # The closed function bar is centered by itself. When the integrated
        # quality-options tab rises behind it, center the *combined* tab + bar
        # composition. The visible tab is QUALITY_OPTION_VISIBLE_HEIGHT logical
        # pixels tall (146 at 100%), so the bar shifts down by exactly half of
        # that height (73 logical pixels at 100%).
        quality_tab_height = (
            QUALITY_OPTION_VISIBLE_HEIGHT
            if show_download_step and self.download_step_bar.options_expanded()
            else 0
        )
        extension_height = music_height if show_music_bar else 0
        available_height = (self.height() / scale) if scale > 0 else 384.0
        if quality_tab_height:
            group_height = card_height + quality_tab_height
            card_y = max(
                0,
                round(
                    (available_height - group_height) / 2.0
                    + quality_tab_height
                ),
            )
        else:
            group_height = card_height + (
                extension_gap + extension_height if extension_height else 0
            )
            card_y = max(0, round((available_height - group_height) / 2.0))
        self.download_card.setGeometry(scaled_rect(scale, card_x, card_y, card_width, card_height))

        tab_widths = {"download": 90, "convert": 80, "transfer": 80, "search": 80}
        tab_x = card_x + 11
        tab_offset = 0
        for mode, button in self.mode_tabs.items():
            tab_width = tab_widths.get(mode, 80)
            button.setGeometry(
                scaled_rect(scale, tab_x + tab_offset, card_y - 31, tab_width, 32)
            )
            tab_offset += tab_width

        # The pale path field reaches the same right edge as Download. The URL
        # add control sits completely outside the stone function bar, preserving
        # its established vertical position without covering URL text.
        self.url_bar.setGeometry(
            scaled_rect(scale, PATH_BAR_X, PATH_BAR_Y, PATH_BAR_WIDTH, PATH_BAR_HEIGHT)
        )
        # URL history navigation and + form one symmetric three-glyph unit.
        # The + remains exactly aligned to the path-field center; the half-X
        # chevrons sit the same distance above and below it.
        aux_center_x = card_x + card_width + FUNCTION_BAR_AUXILIARY_GAP + 14
        path_center_y = card_y + 31
        aux_size = 20
        aux_offset = 18
        aux_x = aux_center_x - aux_size // 2
        self.url_history_up_button.setGeometry(
            scaled_rect(scale, aux_x, path_center_y - aux_offset - aux_size // 2, aux_size, aux_size)
        )
        self.url_add_button.setGeometry(
            scaled_rect(scale, aux_x, path_center_y - aux_size // 2, aux_size, aux_size)
        )
        self.url_history_down_button.setGeometry(
            scaled_rect(scale, aux_x, path_center_y + aux_offset - aux_size // 2, aux_size, aux_size)
        )
        self.url_history_up_button.raise_()
        self.url_add_button.raise_()
        self.url_history_down_button.raise_()

        controls_y = 64
        button_y = 58
        radio_shift = FUNCTION_BAR_AUXILIARY_GAP if self._radio_extender_active() else 0
        self.audio_radio.setGeometry(
            scaled_rect(scale, 14 - radio_shift, controls_y, 84, 30)
        )
        self.video_radio.setGeometry(
            scaled_rect(scale, 98 - radio_shift, controls_y, 92, 30)
        )
        validation_target = self._invalid_url_target_geometry(scale, controls_y)
        if (
            self._invalid_url_animation is None
            or self._invalid_url_animation.state()
            != QParallelAnimationGroup.State.Running
        ):
            inline_extended = bool(
                self._invalid_url_active
                or self._password_status_active
                or self._password_status_retracting
            )
            self.invalid_url_label.setGeometry(
                validation_target
                if inline_extended
                else QRect(
                    validation_target.x(),
                    validation_target.y(),
                    0,
                    validation_target.height(),
                )
            )
        self.download_button.setGeometry(scaled_rect(scale, 377, button_y, 125, 37))
        self.future_label.setGeometry(scaled_rect(scale, 28, 18, 460, card_height - 36))
        self.transfer_panel.setGeometry(0, 0, round(card_width * scale), round(card_height * scale))
        # The Transfer panel lives inside the function bar, so moving the bar
        # (for example while the window is being resized) does not change it.
        # Restyling it is expensive, so it is laid out only when its own size
        # or the scale changes.
        transfer_key = (scale, self.transfer_panel.size().toTuple())
        if transfer_key != self._transfer_layout_key:
            self._transfer_layout_key = transfer_key
            self.transfer_panel.apply_scale(scale)

        # Source-resolution progress keeps the entered URL visible. Transfer
        # progress can reuse this same top-row geometry for the progress track.
        # Status continues to use the radio-indicator message language below.
        self.progress_bar.setGeometry(
            scaled_rect(scale, PATH_BAR_X, PATH_BAR_Y, PATH_BAR_WIDTH, PATH_BAR_HEIGHT)
        )
        self.progress_bar.set_visual_scale(scale)
        status_width = (
            (230 if self.download_step_bar.preview_available() else 300)
            if show_download_step
            else 338
        )
        self.progress_status.setGeometry(
            scaled_rect(scale, 30 - radio_shift, controls_y, status_width, 30)
        )
        self.progress_status.set_visual_scale(scale)

        extension_y = card_y + card_height + extension_gap
        self.mini_music_player.setGeometry(
            scaled_rect(scale, card_x, extension_y, card_width, music_height)
        )
        self.mini_music_player.apply_scale(scale)
        self.queue_bar.setGeometry(self.mini_music_player.geometry())
        self.queue_bar.apply_scale(scale)

        # The quality step reforms the entire control layer of the existing
        # function bar while leaving the stone shell itself fixed and centered.
        decision_target = scaled_rect(scale, 0, 0, card_width, card_height)
        if (
            self._download_step_animation is None
            or self._download_step_animation.state()
            != QPropertyAnimation.State.Running
        ):
            if show_download_step:
                self.download_step_bar.setGeometry(decision_target)
            else:
                self.download_step_bar.setGeometry(
                    QRect(
                        decision_target.x(),
                        decision_target.center().y(),
                        decision_target.width(),
                        0,
                    )
                )
        self.download_step_bar.apply_scale(scale)
        self.download_step_bar.position_options_tab(scale, card_x, card_y)

        # Folder selection is a control layer inside download_card. It always
        # occupies the card's complete local geometry when active.
        self.folder_picker.setGeometry(
            scaled_rect(scale, 0, 0, card_width, card_height)
        )
        self.folder_picker.apply_scale(scale)
        if (
            self._completion_animation is None
            or self._completion_animation.state() != QPropertyAnimation.State.Running
        ):
            for surface in (self.download_complete, self.sign_in, self.parallel_card):
                surface.set_indicator_anchor_y(round((card_y + controls_y + 15) * scale))
            self._completion_widget().setGeometry(
                self._completion_target_geometry(scale, card_x, card_y, controls_y)
                if self._completion_active
                else self._completion_anchor_geometry(scale, card_x, card_y, controls_y)
            )
        self.download_complete.apply_scale(scale)
        self.sign_in.apply_scale(scale)
        self.parallel_card.apply_scale(scale)

        # The version footer keeps its distance from the bottom edge (it sat
        # at y=347 on the 384-pixel-tall design page).
        self.bottom_version.setGeometry(
            0,
            max(round(347 * scale), self.height() - round(37 * scale)),
            self.width(),
            round(24 * scale),
        )

        self.audio_radio.set_visual_scale(scale)
        self.video_radio.set_visual_scale(scale)
        self.invalid_url_label.set_visual_scale(scale)

    def _radio_anchor_geometry(
        self,
        scale: float | None = None,
        card_x: int | None = None,
        card_y: int | None = None,
        controls_y: int = 64,
    ) -> QRect:
        actual_scale = self._scale_factor if scale is None else float(scale)
        if card_x is None:
            card_x = self._home_card_x(actual_scale)
        if card_y is None:
            actual_height = (
                self.height() / actual_scale if actual_scale > 0 else 384.0
            )
            card_y = max(0, round((actual_height - 110) / 2.0))
        indicator_x = card_x + 16 - self._radio_extender_shift_logical()
        indicator_y = card_y + controls_y + 15
        return scaled_rect(actual_scale, indicator_x, indicator_y, 1, 1)

    def _completion_anchor_geometry(
        self,
        scale: float | None = None,
        card_x: int | None = None,
        card_y: int | None = None,
        controls_y: int = 64,
    ) -> QRect:
        # The card grows out of the function bar's own rectangle.
        actual_scale = self._scale_factor if scale is None else float(scale)
        if card_x is None:
            card_x = self._home_card_x(actual_scale)
        if card_y is None:
            actual_height = self.height() / actual_scale if actual_scale > 0 else 384.0
            card_y = max(0, round((actual_height - 110) / 2.0))
        return scaled_rect(actual_scale, card_x, card_y, 516, 110)

    def _completion_target_geometry(
        self,
        scale: float | None = None,
        card_x: int | None = None,
        card_y: int | None = None,
        controls_y: int = 64,
    ) -> QRect:
        actual_scale = self._scale_factor if scale is None else float(scale)
        if card_x is None:
            card_x = self._home_card_x(actual_scale)
        if card_y is None:
            actual_height = self.height() / actual_scale if actual_scale > 0 else 384.0
            card_y = max(0, round((actual_height - 110) / 2.0))
        # Exactly the function bar's width and place (516 wide at card_x).
        panel_width = 516
        panel_height = self._completion_widget().preferred_height()
        indicator_x = card_x
        available_height = self.height() / actual_scale if actual_scale > 0 else 384.0
        panel_y = round((available_height - panel_height) / 2.0)
        panel_y = max(10, min(panel_y, round(available_height - panel_height - 10)))
        return scaled_rect(actual_scale, indicator_x, panel_y, panel_width, panel_height)

    def _invalid_url_target_geometry(
        self, scale: float | None = None, controls_y: int | None = None
    ) -> QRect:
        actual_scale = self._scale_factor if scale is None else float(scale)
        actual_controls_y = 64 if controls_y is None else int(controls_y)
        x = 30 - self._radio_extender_shift_logical()
        return scaled_rect(actual_scale, x, actual_controls_y, 225, 30)

    def _set_video_visual_opacity(self, opacity: float) -> None:
        self.video_radio.set_visual_opacity(opacity)

    def _restore_video_radio_visual(self) -> None:
        """Restore the Video choice after an inline bubble or passcode session."""
        self.video_radio.setGraphicsEffect(None)
        self._set_video_visual_opacity(1.0)
        self.video_radio.setVisible(
            self.current_mode == "download"
            and not self._progress_visible
            and not self._password_mode
            and not self._password_status_retracting
        )
        self.video_radio.raise_()
        self.video_radio.update()
        self.download_card.update()

    def _ensure_video_radio_visible_when_idle(self) -> None:
        """Recover the Video choice if a prior animation was interrupted."""
        if (
            self.current_mode == "download"
            and not self._progress_visible
            and not self._password_mode
            and not self._password_status_active
            and not self._password_status_retracting
            and not self._invalid_url_active
            and not self._invalid_url_retracting
        ):
            self._restore_video_radio_visual()

    def _radio_extender_active(self) -> bool:
        """Whether the canonical Home radio node is currently driving an extender."""
        return bool(
            self._external_radio_extender_active
            or self._application_confirmation_visible
            or self._invalid_url_active
            or self._invalid_url_retracting
            or self._password_status_active
            or self._password_status_retracting
            or self._progress_visible
            or self._download_step_mode
            or self._download_step_transitioning
            or self._completion_active
            or self._completion_transitioning
        )

    def _radio_extender_shift_logical(self) -> int:
        """Mirror the + control's right-side gap while a radio extender is active."""
        return FUNCTION_BAR_AUXILIARY_GAP if self._radio_extender_active() else 0

    def set_external_radio_extender_active(self, active: bool) -> None:
        """Expose the same radio-centering contract to launch/other outer extenders."""
        value = bool(active)
        if value == self._external_radio_extender_active:
            return
        self._external_radio_extender_active = value
        self.apply_scale(self._scale_factor)

    def _apply_launch_handoff_visibility(self) -> None:
        """Hide Home controls while launch owns the transition foreground."""
        for button in self.mode_tabs.values():
            button.hide()
        self.download_card.hide()
        self.url_add_button.hide()
        self.url_history_up_button.hide()
        self.url_history_down_button.hide()
        self.download_step_bar.hide()
        self.folder_picker.hide()
        self.download_complete.hide()
        self.sign_in.hide()
        self.parallel_card.hide()
        self.mini_music_player.hide()
        self.queue_bar.hide()
        self.future_label.hide()
        self.transfer_panel.hide()

    def _capture_launch_handoff_targets(self) -> None:
        """Capture the actual current Home bar and Audio geometry."""
        self.audio_radio.setChecked(True)
        self.apply_scale(self._scale_factor)
        self._launch_target_card_geometry = QRect(self.download_card.geometry())
        self._launch_target_audio_geometry = QRect(self.audio_radio.geometry())
        self._launch_audio_center = self.function_radio_center_in(self)

    def prepare_launch_handoff(self) -> None:
        """Expose only the main background/chrome until launch reaches Audio."""
        if self._launch_handoff_phase:
            return
        # Audio is the canonical selected startup state and therefore the exact
        # target that the temporary launch indicator will become. Establish the
        # normal geometry before suppressing the Home function bar.
        self._capture_launch_handoff_targets()
        self._launch_handoff_phase = "hidden"
        # The launch overlay owns the footer inscription until its reformation is
        # complete. Explicitly hiding the live Home version prevents doubled text
        # when page_stack/title chrome are revealed underneath the launch surface.
        self.bottom_version.hide()
        self._apply_launch_handoff_visibility()

    def refresh_launch_handoff_targets(self) -> None:
        """Recapture targets after the hidden main window has been shown.

        Windows can finalize child geometry on the first native show. The launch
        handoff therefore takes a second measurement after that frame instead of
        assuming the pre-show coordinates remained identical.
        """
        if self._launch_handoff_phase != "hidden":
            return
        self._capture_launch_handoff_targets()
        self.bottom_version.hide()
        self._apply_launch_handoff_visibility()

    def reveal_launch_footer_version(self) -> None:
        """Reveal Home's static version only after launch reformation completes."""
        self.bottom_version.show()
        self.bottom_version.raise_()

    def launch_audio_radio_center_in(self, ancestor: QWidget) -> QPoint:
        """Return the exact normal Audio-node center, independent of extenders."""
        radio = self.audio_radio
        diameter, left = media_choice_radio_metrics(self._scale_factor)
        local_center = QPoint(left + diameter // 2, radio.height() // 2)
        return radio.mapTo(ancestor, local_center)

    def begin_launch_function_bar_expansion(
        self,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        """Make the aligned launch indicator become Audio, then grow Home from it."""
        if self._launch_handoff_phase != "hidden":
            if on_finished is not None:
                on_finished()
            return
        if self._launch_expand_animation is not None:
            self._launch_expand_animation.stop()
            self._launch_expand_animation.deleteLater()
            self._launch_expand_animation = None

        # Use a final live measurement at the moment Home takes ownership of the
        # aligned indicator. This keeps the expansion endpoint exact even if the
        # platform adjusted geometry on first show.
        self._capture_launch_handoff_targets()
        target_card = QRect(self._launch_target_card_geometry)
        target_audio = QRect(self._launch_target_audio_geometry)
        center = QPoint(self._launch_audio_center)
        if target_card.isNull():
            self.audio_radio.setChecked(True)
            self.apply_scale(self._scale_factor)
            target_card = QRect(self.download_card.geometry())
            target_audio = QRect(self.audio_radio.geometry())
            center = self.function_radio_center_in(self)

        self._launch_handoff_phase = "expanding"
        self._apply_launch_handoff_visibility()
        # When the hidden parent shell is shown for expansion, explicitly keep
        # its ordinary controls suppressed. Otherwise Qt would reveal children
        # whose visible flag remained true while the parent was hidden.
        for child in (
            self.url_bar,
            self.invalid_url_label,
            self.video_radio,
            self.progress_bar,
            self.progress_status,
            self.download_button,
            self.future_label,
            self.transfer_panel,
        ):
            child.hide()

        # Reparent only the selected Audio indicator for the handoff frame. The
        # stone function bar expands behind this stationary live radio node.
        self.audio_radio.hide()
        self.audio_radio.setParent(self)
        self.audio_radio.setChecked(True)
        self.audio_radio.setText("")
        radio_w = max(22, round(24 * self._scale_factor))
        radio_h = max(26, round(30 * self._scale_factor))
        diameter, node_left = media_choice_radio_metrics(self._scale_factor)
        node_center_x = node_left + diameter // 2
        standalone_audio = QRect(
            center.x() - node_center_x,
            center.y() - radio_h // 2,
            radio_w,
            radio_h,
        )
        self.audio_radio.setGeometry(standalone_audio)
        self.audio_radio.show()

        # Start the real Home function-bar shell at the exact Audio center. It
        # grows to its already-computed normal rectangle rather than imitating a
        # second copy of Home geometry in launch.py.
        collapsed = QRect(center.x(), center.y(), 1, 1)
        self.download_card.setGeometry(collapsed)
        self.download_card.show()
        self.download_card.raise_()
        self.audio_radio.raise_()

        expansion = QPropertyAnimation(self.download_card, b"geometry", self)
        expansion.setDuration(520)
        expansion.setStartValue(collapsed)
        expansion.setEndValue(target_card)
        expansion.setEasingCurve(QEasingCurve.Type.OutCubic)

        def expanded() -> None:
            self._launch_expand_animation = None
            self.download_card.setGeometry(target_card)
            # Reattach the same selected radio to the completed function bar at
            # the same final pixel, then let normal Home visibility take over.
            self.audio_radio.hide()
            self.audio_radio.setParent(self.download_card)
            self.audio_radio.setGeometry(target_audio)
            self.audio_radio.setText("Audio")
            self.audio_radio.setChecked(True)
            self._launch_handoff_phase = ""
            self._sync_mode_visibility()
            self.apply_scale(self._scale_factor)
            self.audio_radio.raise_()
            if on_finished is not None:
                on_finished()

        expansion.finished.connect(expanded)
        self._launch_expand_animation = expansion
        expansion.start()

    def set_functional_secret_bits(self, bits: tuple[int, ...] | list[int]) -> None:
        ordered: list[int] = []
        for bit in bits:
            value = int(bit)
            if value > 0 and value not in ordered:
                ordered.append(value)
        self._functional_secret_bits = tuple(ordered) or (MUSIC_UNLOCK_BIT,)
        self.set_unlock_mask(self._unlock_mask)

    def set_unlock_mask(self, mask: int) -> None:
        self._unlock_mask = int(mask) & ALL_UNLOCK_BITS
        self._music_unlocked = bool(self._unlock_mask & MUSIC_UNLOCK_BIT)
        self._refresh_preview_flag()
        if not self._mode_available(self.current_mode):
            self.current_mode = "download"
        found = self._discovered_secret_count()
        if self._password_status_active or self._password_status_retracting:
            self.invalid_url_label.setText(f"{found} secrets discovered.")
        self._sync_mode_visibility()
        self.apply_scale(self._scale_factor)
        self.modes_changed.emit(self.available_modes())

    def set_after_download_text(self, text: str | None) -> None:
        self.folder_picker.set_after_download_text(text)

    def show_invalid_url_message(self) -> None:
        if self._password_mode or self._progress_visible:
            return
        if self._invalid_url_active and not self._invalid_url_retracting:
            self._invalid_url_timer.start()
            return

        if self._invalid_url_animation is not None:
            self._invalid_url_animation.stop()
            self._invalid_url_animation.deleteLater()
            self._invalid_url_animation = None

        self._invalid_url_active = True
        self._invalid_url_retracting = False
        self._invalid_url_timer.stop()
        self.apply_scale(self._scale_factor)
        self.audio_radio.setText("")
        self.audio_radio.show()
        self.video_radio.show()
        self.invalid_url_label.show()
        self.invalid_url_label.raise_()

        target = self._invalid_url_target_geometry()
        start = QRect(target.x(), target.y(), 0, target.height())
        self.invalid_url_label.setGeometry(start)
        self._set_video_visual_opacity(1.0)

        group = QParallelAnimationGroup(self)
        bubble_animation = QPropertyAnimation(
            self.invalid_url_label, b"geometry", group
        )
        bubble_animation.setDuration(280)
        bubble_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        bubble_animation.setStartValue(start)
        bubble_animation.setEndValue(target)
        video_animation = QPropertyAnimation(
            self.video_radio, b"visualOpacity", group
        )
        video_animation.setDuration(210)
        video_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        video_animation.setStartValue(1.0)
        video_animation.setEndValue(0.0)

        def expanded() -> None:
            self._invalid_url_animation = None
            if self._invalid_url_active and not self._invalid_url_retracting:
                self.invalid_url_label.setGeometry(target)
                self._set_video_visual_opacity(0.0)
                self._invalid_url_timer.start()

        group.finished.connect(expanded)
        self._invalid_url_animation = group
        self._sync_download_validation()
        group.start()

    def _clear_invalid_url_message(self) -> None:
        if not self._invalid_url_active:
            return
        self._invalid_url_timer.stop()
        if self._invalid_url_animation is not None:
            self._invalid_url_animation.stop()
            self._invalid_url_animation.deleteLater()
            self._invalid_url_animation = None

        self._invalid_url_retracting = True
        current = self.invalid_url_label.geometry()
        end = QRect(current.x(), current.y(), 0, current.height())
        group = QParallelAnimationGroup(self)
        bubble_animation = QPropertyAnimation(
            self.invalid_url_label, b"geometry", group
        )
        bubble_animation.setDuration(280)
        bubble_animation.setEasingCurve(QEasingCurve.Type.InCubic)
        bubble_animation.setStartValue(current)
        bubble_animation.setEndValue(end)
        video_animation = QPropertyAnimation(
            self.video_radio, b"visualOpacity", group
        )
        video_animation.setDuration(240)
        video_animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        video_animation.setStartValue(self.video_radio.visual_opacity())
        video_animation.setEndValue(1.0)

        def retracted() -> None:
            self._invalid_url_animation = None
            self._invalid_url_active = False
            self._invalid_url_retracting = False
            self.invalid_url_label.hide()
            self.audio_radio.setText("Audio")
            self._restore_video_radio_visual()
            self._sync_download_validation()
            self.apply_scale(self._scale_factor)

        group.finished.connect(retracted)
        self._invalid_url_animation = group
        group.start()

    def download_step_active(self) -> bool:
        return bool(
            self._download_step_mode
            or self._download_step_transitioning
        )

    def _quality_options_visibility_changed(self, expanded: bool) -> None:
        # Opening/closing the integrated quality tab changes the vertical
        # footprint of the function-bar composition. Re-run the canonical
        # geometry calculation so the combined open state is centered, and
        # the closed state returns to the ordinary centered position.
        if self._download_step_mode == "quality" or self._download_step_transitioning:
            self.apply_scale(self._scale_factor)

    def begin_download_quality_step(self, default: str, audio_format: str = "") -> None:
        self._download_step_audio_format = str(audio_format or "")
        self._show_download_step(default)

    def begin_download_location_step(
        self, plan: DownloadLocationPlan | list[DownloadLocationPlan]
    ) -> None:
        if self._password_mode or self._progress_visible:
            return
        if isinstance(plan, (list, tuple)):
            if not plan or not all(isinstance(item, DownloadLocationPlan) for item in plan):
                raise TypeError("HomePage requires DownloadLocationPlan items")
        elif not isinstance(plan, DownloadLocationPlan):
            raise TypeError("HomePage requires a DownloadLocationPlan")
        show_picker = lambda: self._show_folder_picker(plan)
        if self._download_step_mode or self._download_step_transitioning:
            self.finish_download_step(on_finished=show_picker)
            return
        show_picker()

    def _show_download_step(self, value: str) -> None:
        if self._password_mode or self._progress_visible:
            return
        if self._folder_picker_active or self._folder_picker_transitioning:
            return
        if self._download_step_animation is not None:
            self._download_step_animation.stop()
            self._download_step_animation.deleteLater()
            self._download_step_animation = None

        self._download_step_mode = "quality"
        self._download_step_transitioning = True
        self.download_step_bar.configure(value, getattr(self, "_download_step_audio_format", ""))
        self.progress_status.setText("Choose download quality")
        self._sync_mode_visibility()
        self.apply_scale(self._scale_factor)
        target = QRect(self.download_step_bar.geometry())
        # Start with only the selector row exposed, then reveal the lower
        # radio-message/actions without moving or resizing the stone shell.
        collapsed = QRect(target.x(), target.y(), target.width(), scaled_rect(self._scale_factor, 0, 0, 1, 50).height())
        self.download_step_bar.setGeometry(collapsed)
        self.download_step_bar.show()
        self.download_step_bar.raise_()
        self.audio_radio.raise_()
        self.progress_status.raise_()

        animation = QPropertyAnimation(self.download_step_bar, b"geometry", self)
        animation.setDuration(260)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.setStartValue(collapsed)
        animation.setEndValue(target)

        def expanded() -> None:
            self._download_step_animation = None
            self._download_step_transitioning = False
            self.download_step_bar.setGeometry(target)
            self.download_step_bar.focus_primary_field()
            self._sync_download_validation()

        animation.finished.connect(expanded)
        self._download_step_animation = animation
        animation.start()

    def finish_download_step(
        self,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        if self._folder_picker_active or self._folder_picker_transitioning:
            self._hide_folder_picker(on_finished=on_finished)
            return
        if not self._download_step_mode and not self._download_step_transitioning:
            if on_finished is not None:
                on_finished()
            return
        if self._download_step_animation is not None:
            self._download_step_animation.stop()
            self._download_step_animation.deleteLater()
            self._download_step_animation = None

        # If the quality tab is open, close it first so the function bar
        # returns to its normal centered position before the quality state
        # itself retracts.
        self.download_step_bar.collapse_options()

        current = QRect(self.download_step_bar.geometry())
        if current.height() <= 0:
            current = scaled_rect(self._scale_factor, 0, 0, 516, 110)
        collapsed = QRect(
            current.x(), current.y(), current.width(),
            scaled_rect(self._scale_factor, 0, 0, 1, 50).height(),
        )
        self._download_step_mode = ""
        self._download_step_transitioning = True
        self.download_step_bar.setGeometry(current)
        self.download_step_bar.show()
        self.download_step_bar.raise_()

        animation = QPropertyAnimation(self.download_step_bar, b"geometry", self)
        animation.setDuration(220)
        animation.setEasingCurve(QEasingCurve.Type.InCubic)
        animation.setStartValue(current)
        animation.setEndValue(collapsed)

        def finished() -> None:
            self._download_step_animation = None
            self._download_step_transitioning = False
            self.download_step_bar.hide()
            self._sync_mode_visibility()
            self.apply_scale(self._scale_factor)
            if on_finished is not None:
                on_finished()
            else:
                self.url_bar.setFocus(Qt.FocusReason.OtherFocusReason)

        animation.finished.connect(finished)
        self._download_step_animation = animation
        animation.start()

    def _show_folder_picker(
        self, plan: DownloadLocationPlan | list[DownloadLocationPlan]
    ) -> None:
        if self._password_mode or self._progress_visible:
            return
        self._folder_picker_transitioning = True
        if isinstance(plan, (list, tuple)):
            self.folder_picker.configure_items(list(plan))
        else:
            self.folder_picker.configure(plan)
        self._folder_picker_active = True
        self._folder_picker_transitioning = False
        self._sync_mode_visibility()
        self.apply_scale(self._scale_factor)
        self.folder_picker.show()
        self.folder_picker.raise_()
        # The placeholder is created after the function-bar location state is
        # established. Its Windows adapter aligns an opaque owned viewport over
        # this rectangle, with the unchanged Course Builder Explorer host inside.
        self.folder_picker.activate_browser()
        self.folder_picker.sync_browser_host_geometry()
        QTimer.singleShot(0, self.folder_picker.sync_browser_host_geometry)
        self.folder_picker.focus_browser()
        self._sync_download_validation()

    def _hide_folder_picker(
        self,
        *,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        if not self._folder_picker_active and not self._folder_picker_transitioning:
            if on_finished is not None:
                on_finished()
            return
        self._folder_picker_transitioning = True
        self.folder_picker.hide()
        # Keep the owned Explorer viewport scoped to the location state.
        # Releasing it here removes the native surface before later function-bar
        # geometry work occurs.
        self.folder_picker.release_browser()
        self._folder_picker_active = False
        self._folder_picker_transitioning = False
        self._sync_mode_visibility()
        self.apply_scale(self._scale_factor)
        if on_finished is not None:
            on_finished()
        else:
            self.url_bar.setFocus(Qt.FocusReason.OtherFocusReason)

    def _folder_picker_layout_changed(self) -> None:
        if not (self._folder_picker_active or self._folder_picker_transitioning):
            return
        self.apply_scale(self._scale_factor)
        self.folder_picker.sync_browser_host_geometry()
        self.folder_picker.raise_()

    def _folder_browser_visibility_changed(self, _visible: bool) -> None:
        if not (self._folder_picker_active or self._folder_picker_transitioning):
            return
        # Browser show/hide is a function-bar state change. Recompute the
        # canonical card height and center the resulting bar as one surface.
        self.apply_scale(self._scale_factor)
        self.folder_picker.sync_browser_host_geometry()
        self.folder_picker.raise_()

    def _folder_picker_confirmed(self, plan: object) -> None:
        if isinstance(plan, list):
            if not plan or not all(isinstance(item, DownloadLocationPlan) for item in plan):
                return
        elif not isinstance(plan, DownloadLocationPlan):
            return
        snapshot = plan
        self._hide_folder_picker(
            on_finished=lambda selected=snapshot: (
                self.download_location_selected.emit(selected)
            )
        )

    def _folder_picker_cancelled(self) -> None:
        self._hide_folder_picker(
            on_finished=self.download_step_cancelled.emit
        )

    def _completion_widget(self) -> QWidget:
        """The full-width card currently owning the function bar's place."""
        if self._parallel_mode:
            return self.parallel_card
        return self.sign_in if self._signin_mode else self.download_complete

    def show_sign_in(
        self,
        host: str,
        message: str = "",
        browsers: Sequence[str] = (),
        default: str = "",
        can_type: bool = True,
    ) -> None:
        """Turn the function bar into the sign-in card."""
        self._signin_mode = True
        self.sign_in.configure(host, message, browsers, default, can_type)
        self._open_completion_surface()
        self.sign_in.focus_first()

    def hide_sign_in(self, *, on_finished: Callable[[], None] | None = None) -> None:
        self.hide_download_complete(on_finished=on_finished)

    def show_parallel_downloads(self, heading: str, rows: list[dict]) -> None:
        """Turn the function bar into the simultaneous-downloads card."""
        self._parallel_mode = True
        self._signin_mode = False
        self.parallel_card.set_heading(heading)
        self.parallel_card.set_rows(rows)
        if self._completion_active or self._completion_transitioning:
            self._sync_mode_visibility()
            self.apply_scale(self._scale_factor)
            self.parallel_card.show()
            self.parallel_card.raise_()
            return
        self._open_completion_surface()

    def update_parallel_downloads(self, heading: str, rows: list[dict]) -> None:
        if not self._parallel_mode:
            return
        rows = list(rows)
        old_height = self.parallel_card.preferred_height()
        self.parallel_card.set_heading(heading)
        self.parallel_card.set_rows(rows)
        if self.parallel_card.preferred_height() != old_height:
            self.apply_scale(self._scale_factor)

    def hide_parallel_downloads(self, *, on_finished: Callable[[], None] | None = None) -> None:
        if not self._parallel_mode:
            if on_finished is not None:
                on_finished()
            return
        self.hide_download_complete(on_finished=on_finished)

    def parallel_active(self) -> bool:
        return bool(self._parallel_mode and (self._completion_active or self._completion_transitioning))

    def sign_in_active(self) -> bool:
        return bool(self._signin_mode and (self._completion_active or self._completion_transitioning))

    def show_download_complete(
        self, output_path: str | Path, *, heading: str = "", detail: str = ""
    ) -> None:
        path = Path(output_path)
        if not path.exists():
            return
        self._signin_mode = False
        self._parallel_mode = False
        self.sign_in.hide()
        self.parallel_card.hide()
        self._completion_path = str(path)
        self.download_complete.set_send_available(self._mode_available("transfer"))
        self.download_complete.configure(path, heading=heading, detail=detail)
        self._open_completion_surface()

    def _open_completion_surface(self) -> None:
        if self._completion_animation is not None:
            self._completion_animation.stop()
            self._completion_animation.deleteLater()
            self._completion_animation = None
        self._completion_active = True
        self._completion_transitioning = True
        surface = self._completion_widget()
        self._sync_mode_visibility()
        self.apply_scale(self._scale_factor)
        target = self._completion_target_geometry()
        anchor = self._completion_anchor_geometry()
        surface.setGeometry(anchor)
        surface.show()
        surface.raise_()
        animation = QPropertyAnimation(surface, b"geometry", self)
        animation.setDuration(340)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.setStartValue(anchor)
        animation.setEndValue(target)

        def expanded() -> None:
            self._completion_animation = None
            self._completion_transitioning = False
            surface.setGeometry(target)
            self._sync_mode_visibility()

        animation.finished.connect(expanded)
        self._completion_animation = animation
        animation.start()

    def hide_download_complete(
        self,
        *,
        on_finished: Callable[[], None] | None = None,
    ) -> None:
        if not self._completion_active and not self._completion_transitioning:
            if on_finished is not None:
                on_finished()
            return
        if self._completion_animation is not None:
            self._completion_animation.stop()
            self._completion_animation.deleteLater()
            self._completion_animation = None
        self._completion_transitioning = True
        surface = self._completion_widget()
        current = surface.geometry()
        anchor = self._completion_anchor_geometry()
        surface.show()
        surface.raise_()
        animation = QPropertyAnimation(surface, b"geometry", self)
        animation.setDuration(280)
        animation.setEasingCurve(QEasingCurve.Type.InCubic)
        animation.setStartValue(current)
        animation.setEndValue(anchor)

        def retracted() -> None:
            self._completion_animation = None
            self._completion_active = False
            self._completion_transitioning = False
            self.download_complete.hide()
            self.sign_in.hide()
            self.parallel_card.hide()
            self._signin_mode = False
            self._parallel_mode = False
            self._sync_mode_visibility()
            self.apply_scale(self._scale_factor)
            if on_finished is not None:
                on_finished()

        animation.finished.connect(retracted)
        self._completion_animation = animation
        animation.start()

    def _download_complete_action_selected(self, action: str) -> None:
        chosen = str(action).strip().lower()
        path = self._completion_path
        if chosen == "close":
            self.hide_download_complete()
            return
        self.hide_download_complete(
            on_finished=lambda: self.download_completion_action.emit(chosen, path)
        )

    def _download_complete_rename_requested(self, artist: str, filename: str) -> None:
        path = self._completion_path
        if not path:
            self.download_complete.show_rename_error("The downloaded file is unavailable.")
            return
        self.download_completion_rename.emit(path, str(artist), str(filename))

    def finish_download_rename(self, output_path: str | Path, error: str = "") -> None:
        message = str(error).strip()
        if message:
            self.download_complete.show_rename_error(message)
            return
        path = Path(output_path)
        if not path.exists():
            self.download_complete.show_rename_error("The renamed file could not be found.")
            return
        self._completion_path = str(path)
        self.download_complete.set_rename_busy(False)
        self.download_complete.configure(path)
        self.apply_scale(self._scale_factor)

    def music_unlocked(self) -> bool:
        return self._music_unlocked

    def music_player_requested(self) -> bool:
        return bool(self._music_player_requested)

    def set_music_player_visible(self, visible: bool) -> bool:
        requested = bool(visible and self._music_unlocked)
        changed = requested != self._music_player_requested
        self._music_player_requested = requested
        self._sync_mode_visibility()
        self.apply_scale(self._scale_factor)
        if changed:
            self.music_visibility_changed.emit(requested)
        return requested

    def toggle_music_player_visibility(self) -> bool:
        return self.set_music_player_visible(not self._music_player_requested)

    def reveal_music_player_animated(self) -> bool:
        """Reveal the unlocked two-bar player from the main function bar."""
        if not self._music_unlocked or self._password_mode:
            return False

        old_card = self.download_card.geometry()
        self._music_player_requested = True
        self._sync_mode_visibility()
        self.apply_scale(self._scale_factor)
        target_card = self.download_card.geometry()
        target_player = self.mini_music_player.geometry()

        gap = max(1, round(6 * self._scale_factor))
        start_player = QRect(
            target_player.x(),
            old_card.bottom() + 1 + gap,
            target_player.width(),
            target_player.height(),
        )
        self.download_card.setGeometry(old_card)
        self.mini_music_player.setGeometry(start_player)
        self.mini_music_player.show()
        self.mini_music_player.raise_()

        group = QParallelAnimationGroup(self)
        card_animation = QPropertyAnimation(self.download_card, b"geometry", group)
        card_animation.setDuration(320)
        card_animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        card_animation.setStartValue(old_card)
        card_animation.setEndValue(target_card)
        player_animation = QPropertyAnimation(self.mini_music_player, b"geometry", group)
        player_animation.setDuration(320)
        player_animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        player_animation.setStartValue(start_player)
        player_animation.setEndValue(target_player)
        group.addAnimation(card_animation)
        group.addAnimation(player_animation)

        def complete() -> None:
            self.apply_scale(self._scale_factor)
            self.music_visibility_changed.emit(True)
            self._unlock_reveal_animation = None

        group.finished.connect(complete)
        self._unlock_reveal_animation = group
        group.start()
        return True

    def preview_unlocked(self) -> bool:
        return self._preview_unlocked

    def _discovered_secret_count(self) -> int:
        """Count every recognized password slot, including planned features."""
        return (self._unlock_mask & ALL_UNLOCK_BITS).bit_count()

    def _expand_password_status(self) -> None:
        if self._invalid_url_animation is not None:
            self._invalid_url_animation.stop()
            self._invalid_url_animation.deleteLater()
            self._invalid_url_animation = None
        self._invalid_url_timer.stop()
        self._invalid_url_active = False
        self._invalid_url_retracting = False
        self._password_status_active = True
        self._password_status_retracting = False
        self.invalid_url_label.setText(
            f"{self._discovered_secret_count()} secrets discovered."
        )
        self.audio_radio.setText("")
        self._set_video_visual_opacity(0.0)
        self.invalid_url_label.show()
        self.invalid_url_label.raise_()

        target = self._invalid_url_target_geometry()
        start = QRect(target.x(), target.y(), 0, target.height())
        self.invalid_url_label.setGeometry(start)
        group = QParallelAnimationGroup(self)
        bubble_animation = QPropertyAnimation(
            self.invalid_url_label, b"geometry", group
        )
        bubble_animation.setDuration(280)
        bubble_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        bubble_animation.setStartValue(start)
        bubble_animation.setEndValue(target)

        def expanded() -> None:
            self._invalid_url_animation = None
            if self._password_status_active and self._password_mode:
                self.invalid_url_label.setGeometry(target)

        group.finished.connect(expanded)
        self._invalid_url_animation = group
        group.start()

    def _collapse_password_status(self) -> None:
        if self._invalid_url_animation is not None:
            self._invalid_url_animation.stop()
            self._invalid_url_animation.deleteLater()
            self._invalid_url_animation = None
        current = self.invalid_url_label.geometry()
        end = QRect(current.x(), current.y(), 0, current.height())
        group = QParallelAnimationGroup(self)
        bubble_animation = QPropertyAnimation(
            self.invalid_url_label, b"geometry", group
        )
        bubble_animation.setDuration(280)
        bubble_animation.setEasingCurve(QEasingCurve.Type.InCubic)
        bubble_animation.setStartValue(current)
        bubble_animation.setEndValue(end)
        self.video_radio.show()
        self._set_video_visual_opacity(0.0)
        video_animation = QPropertyAnimation(
            self.video_radio, b"visualOpacity", group
        )
        video_animation.setDuration(240)
        video_animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        video_animation.setStartValue(0.0)
        video_animation.setEndValue(1.0)

        def collapsed() -> None:
            self._invalid_url_animation = None
            self._password_status_active = False
            self._password_status_retracting = False
            self.invalid_url_label.hide()
            self.invalid_url_label.setText("Please enter a valid URL.")
            self.audio_radio.setText("Audio")
            self._restore_video_radio_visual()
            self._sync_mode_visibility()
            self.apply_scale(self._scale_factor)

        group.finished.connect(collapsed)
        self._invalid_url_animation = group
        group.start()

    def _password_entry_expired(self) -> None:
        if not self._password_mode or not self._password_attempt_open:
            return
        self._password_attempt_open = False
        self.password_timed_out.emit()

    def enter_password_mode(self, unlock_mask: int) -> bool:
        if self._progress_visible or not self._controls_enabled:
            return False
        if not self._password_mode:
            self._password_url_snapshot = self.url_bar.text()
        self._passcode_message_timer.stop()
        self._passcode_finish_timer.stop()
        self._password_entry_timer.stop()
        self._password_mode = True
        self._password_attempt_open = True
        self._tab_preview_active = False
        self._password_status_active = True
        self._password_status_retracting = False
        self.set_unlock_mask(unlock_mask)
        self.url_bar.blockSignals(True)
        self.url_bar.set_passcode_mode(True)
        self.url_bar.setPlaceholderText("Enter passcode...")
        self.url_bar.blockSignals(False)
        self.download_button.setEnabled(True)
        self._sync_mode_visibility()
        self.apply_scale(self._scale_factor)
        self._expand_password_status()
        self._password_entry_timer.start()
        self.url_bar.setFocus(Qt.FocusReason.ShortcutFocusReason)
        return True

    def show_passcode_result(
        self,
        unlock_mask: int,
        *,
        accepted: bool,
        already_entered: bool = False,
        feature_label: str = "",
        on_complete: Callable[[], None] | None = None,
    ) -> None:
        """Show the one-attempt result before restoring normal URL mode."""
        self._password_entry_timer.stop()
        self.set_unlock_mask(unlock_mask)
        self._password_attempt_open = False
        self.download_button.setEnabled(False)
        self._passcode_feature_label = feature_label
        self._passcode_completion = on_complete
        if already_entered:
            self.url_bar.show_result("password already entered")
            self._passcode_finish_timer.start(1250)
        elif accepted:
            self.url_bar.show_result("passcode received")
            self._passcode_message_timer.start(850)
        else:
            self.url_bar.show_result("passcode denied")
            self._passcode_finish_timer.start(1250)

    def _show_passcode_unlock_message(self) -> None:
        if not self._password_mode:
            return
        message = self._passcode_feature_label
        if not message.endswith("."):
            message = f"{message} unlocked"
        self.url_bar.show_result(message)
        self._passcode_finish_timer.start(1200)

    def _finish_passcode_result(self) -> None:
        completion = self._passcode_completion
        self._passcode_completion = None
        self._passcode_feature_label = ""
        self.exit_password_mode()
        if completion is not None:
            completion()

    def exit_password_mode(self) -> None:
        if not self._password_mode:
            return
        restored = self._password_url_snapshot
        self._passcode_message_timer.stop()
        self._passcode_finish_timer.stop()
        self._password_entry_timer.stop()
        self._password_mode = False
        self._password_attempt_open = False
        self._password_status_active = False
        self._password_status_retracting = True
        self.url_bar.blockSignals(True)
        self.url_bar.set_passcode_mode(False)
        self.url_bar.setPlaceholderText("Enter URL here...")
        self.url_bar.setText(restored)
        self.url_bar.blockSignals(False)
        self.download_button.setEnabled(self._controls_enabled)
        self._password_url_snapshot = ""
        self._unified_url_changed(self.url_bar.text())
        self._sync_mode_visibility()
        self.apply_scale(self._scale_factor)
        self._collapse_password_status()

    def cancel_password_mode(self) -> None:
        self.exit_password_mode()

    def is_password_mode(self) -> bool:
        return self._password_mode

    def alt_radio_target(self) -> QWidget | None:
        if self._password_mode:
            return None
        return self.audio_radio if self.audio_radio.isChecked() else self.video_radio

    def _url_return_pressed(self) -> None:
        self._primary_action()

    def _mode_available(self, mode: str) -> bool:
        if mode == "download":
            return True
        feature = FUNCTION_BY_ID.get(mode)
        return feature is not None and bool(self._unlock_mask & feature.unlock_bit)

    def active_mode(self) -> str:
        return self.current_mode

    def available_modes(self) -> tuple[str, ...]:
        return tuple(mode for mode in self.MODES if self._mode_available(mode))

    def set_mode(self, mode: str) -> None:
        if mode not in self.MODES or self._progress_visible or self._password_mode:
            return
        if not self._mode_available(mode):
            return
        self.current_mode = mode
        if mode != "download":
            self._tab_preview_active = False
        for key, button in self.mode_tabs.items():
            mark_selected(button, key == mode)
        self._sync_mode_visibility()
        self.apply_scale(self._scale_factor)
        self.mode_changed.emit(mode)

    def set_preview_unlocked(self, allowed: bool) -> None:
        """Apply the "Allow Preview" preference. Preview itself is a core feature."""
        self._preview_allowed = bool(allowed)
        self._refresh_preview_flag()
        self._sync_mode_visibility()

    def _refresh_preview_flag(self) -> None:
        self._preview_unlocked = bool(getattr(self, "_preview_allowed", True))
        self.download_step_bar.set_preview_available(self._preview_unlocked)
        if not self._preview_unlocked:
            self._tab_preview_active = False

    def set_alt_preview(self, active: bool) -> None:
        self._tab_preview_active = bool(
            active
            and self._preview_unlocked
            and self.current_mode == "download"
            and not self._password_mode
            and not self._progress_visible
            and self.download_button.isEnabled()
            and is_probable_url(self.url_bar.text().strip())
        )
        self._sync_mode_visibility()

    def _primary_action(self) -> None:
        if self._password_mode:
            if not self._password_attempt_open:
                return
            self._password_attempt_open = False
            self.download_button.setEnabled(False)
            self.password_submitted.emit(self.url_bar.secret_text())
            return
        if self._progress_visible:
            if self._progress_acknowledgement_callback is not None:
                callback = self._progress_acknowledgement_callback
                self._progress_acknowledgement_callback = None
                callback()
            elif self._progress_confirmation_callback is not None:
                callback = self._progress_confirmation_callback
                self._progress_confirmation_callback = None
                callback()
            elif self._cancel_enabled:
                self._cancel_callback()
            return
        if self._tab_preview_active:
            self._preview_callback()
            return
        self._record_attempted_urls(self.download_urls())
        self._download_callback()

    def _record_attempted_urls(self, urls: list[str]) -> None:
        for value in urls:
            cleaned = str(value or "").strip()
            if is_probable_url(cleaned):
                self._attempted_url_history.append(cleaned)
        self._attempted_url_history_index = len(self._attempted_url_history)
        self._sync_url_history_buttons()

    def _url_history_previous(self) -> None:
        if not self._attempted_url_history:
            return
        index = min(self._attempted_url_history_index, len(self._attempted_url_history))
        if index <= 0:
            self._sync_url_history_buttons()
            return
        self._attempted_url_history_index = index - 1
        self._url_history_navigating = True
        try:
            self.url_bar.setText(self._attempted_url_history[self._attempted_url_history_index])
            self.url_bar.setCursorPosition(len(self.url_bar.text()))
        finally:
            self._url_history_navigating = False
        self._sync_url_history_buttons()

    def _url_history_next(self) -> None:
        if not self._attempted_url_history:
            return
        index = min(self._attempted_url_history_index, len(self._attempted_url_history))
        if index >= len(self._attempted_url_history):
            self._sync_url_history_buttons()
            return
        index += 1
        self._attempted_url_history_index = index
        self._url_history_navigating = True
        try:
            if index >= len(self._attempted_url_history):
                self.url_bar.clear()
            else:
                self.url_bar.setText(self._attempted_url_history[index])
                self.url_bar.setCursorPosition(len(self.url_bar.text()))
        finally:
            self._url_history_navigating = False
        self._sync_url_history_buttons()

    def _sync_url_history_buttons(self) -> None:
        history_count = len(self._attempted_url_history)
        index = min(self._attempted_url_history_index, history_count)
        can_navigate = bool(
            self.current_mode == "download"
            and not self._password_mode
            and not self._progress_visible
            and not self._download_step_mode
            and not self._download_step_transitioning
            and not self._folder_picker_active
            and not self._folder_picker_transitioning
            and self._controls_enabled
        )
        self.url_history_up_button.setEnabled(can_navigate and history_count > 0 and index > 0)
        self.url_history_down_button.setEnabled(can_navigate and index < history_count)

    def media_mode(self) -> str:
        return "audio" if self.audio_radio.isChecked() else "video"

    def active_url(self) -> str:
        urls = self.download_urls()
        return urls[0] if len(urls) == 1 else self.url_bar.text().strip()

    def _unified_url_changed(self, _text: str = "") -> None:
        if not self._url_history_navigating:
            self._attempted_url_history_index = len(self._attempted_url_history)
        if self._password_mode:
            self._sync_url_history_buttons()
            self._sync_download_validation()
            return
        if self._prepared_source_urls and self._source_signature() != self._prepared_source_urls:
            self._invalidate_prepared_queue()
        self._sync_url_placeholder()
        self._ensure_video_radio_visible_when_idle()
        self._sync_url_history_buttons()
        self._sync_download_validation()
        self._queue_changed()

    def _sync_url_placeholder(self) -> None:
        self.url_bar.setPlaceholderText(
            "Enter password..." if self._password_mode else "Enter URL here..."
        )

    def _source_signature(self) -> tuple[str, ...]:
        return tuple(self.download_urls())

    _PREPARED_QUEUE_MAX_AGE = 15 * 60.0

    def invalidate_prepared_queue(self) -> None:
        """Drop resolved targets so the next run resolves fresh headers and cookies."""
        self._invalidate_prepared_queue()

    def _invalidate_prepared_queue(self) -> None:
        self._prepared_at = 0.0
        self._prepared_source_urls = ()
        self._queue_items = []
        self._queue_title = "Download Queue"
        self._queue_profile_name = ""
        if hasattr(self, "queue_bar"):
            self._queue_changed()

    def _append_download_queue_item(self, value: str) -> bool:
        cleaned = str(value or "").strip()
        if not cleaned or cleaned in self._queued_source_urls:
            return False
        self._queued_source_urls.append(cleaned)
        self._invalidate_prepared_queue()
        self._queue_view_index = len(self._queued_source_urls) - 1
        self._queue_changed()
        return True

    def add_download_url(self) -> None:
        value = self.url_bar.text().strip()
        if not is_probable_url(value):
            self.show_invalid_url_message()
            return
        if not self._append_download_queue_item(value):
            self.show_transient_status("Already in the queue", 1500)
            return
        self.url_bar.clear()

    def download_urls(self) -> list[str]:
        urls = list(self._queued_source_urls)
        current = self.url_bar.text().strip()
        if current and current not in urls:
            urls.append(current)
        return urls

    def clear_download_urls(self) -> None:
        self.url_bar.clear()
        self._queued_source_urls.clear()
        self._queue_status_memo.clear()
        self._queue_view_index = 0
        self._known_live_urls.clear()
        self._prepared_source_urls = ()
        self._queue_items = []
        self._queue_title = "Download Queue"
        self._queue_profile_name = ""
        self._sync_url_placeholder()
        self._queue_changed()

    def keep_unfinished_sources(self, unfinished: list[tuple[str, str]]) -> None:
        """After a run, keep only what did not finish, with its last status.

        Finished items must not download again with the next press of Download,
        and what stays queued stays visible in the queue bar.
        """
        kept: list[str] = []
        memo: dict[str, str] = {}
        for url, status in unfinished:
            cleaned = str(url or "").strip()
            if cleaned and cleaned not in kept:
                kept.append(cleaned)
                memo[cleaned] = str(status or "waiting").strip().lower() or "waiting"
        self._queued_source_urls = kept
        self._queue_status_memo = memo
        self._queue_view_index = 0
        self._queue_changed()

    @staticmethod
    def _queue_label(value: str) -> str:
        text = str(value or "").strip()
        if "://" in text:
            text = text.split("://", 1)[1]
        if text.startswith("www."):
            text = text[4:]
        return text

    def _queue_display_entries(self) -> list[dict]:
        """What the queue bar lists: the live run, or the URLs waiting to run."""
        if len(self._queue_items) >= 2:
            return [
                {
                    "text": self._queue_label(entry.get("title") or entry.get("url") or ""),
                    "status": str(entry.get("status") or "waiting"),
                    "source": None,
                }
                for entry in self._queue_items
            ]
        entries = [
            {
                "text": self._queue_label(url),
                "status": self._queue_status_memo.get(url, "waiting"),
                "source": url,
            }
            for url in self._queued_source_urls
        ]
        typed = self.url_bar.text().strip()
        if entries and typed and typed not in self._queued_source_urls and is_probable_url(typed):
            entries.append({"text": self._queue_label(typed), "status": "in the bar", "source": None})
        return entries

    def _queue_bar_wanted(self) -> bool:
        return bool(self._queued_source_urls) or len(self._queue_items) >= 2

    def _queue_changed(self) -> None:
        if not hasattr(self, "queue_bar"):
            return
        wanted = self._queue_bar_wanted()
        self._refresh_queue_bar()
        if wanted != self._queue_bar_was_wanted:
            self._queue_bar_was_wanted = wanted
            self._sync_mode_visibility()
            self.apply_scale(self._scale_factor)

    def _refresh_queue_bar(self) -> None:
        entries = self._queue_display_entries()
        if not entries:
            self.queue_bar.set_entry("", removable=False, browsable=False)
            return
        self._queue_view_index = max(0, min(self._queue_view_index, len(entries) - 1))
        entry = entries[self._queue_view_index]
        status = str(entry["status"]).strip()
        status = status[:1].upper() + status[1:]
        text = f"{self._queue_view_index + 1} of {len(entries)}  \u00b7  {entry['text']}  \u00b7  {status}"
        removable = bool(
            entry["source"]
            and not self._progress_visible
            and str(entry["status"]).lower() in {"waiting", "failed", "cancelled"}
        )
        self.queue_bar.set_entry(text, removable=removable, browsable=len(entries) > 1)

    def _queue_browse(self, step: int) -> None:
        entries = self._queue_display_entries()
        if len(entries) < 2:
            return
        self._queue_view_index = (self._queue_view_index + step) % len(entries)
        self._refresh_queue_bar()

    def _queue_remove_shown(self) -> None:
        entries = self._queue_display_entries()
        if not 0 <= self._queue_view_index < len(entries):
            return
        entry = entries[self._queue_view_index]
        source = entry["source"]
        if not source or self._progress_visible or source not in self._queued_source_urls:
            return
        self._queued_source_urls.remove(source)
        self._queue_status_memo.pop(source, None)
        self._invalidate_prepared_queue()
        self._queue_view_index = max(0, self._queue_view_index - 1)
        self._queue_changed()

    def set_download_queue(
        self,
        source_urls: list[str],
        queue_title: str,
        profile_name: str,
        entries: list[dict],
    ) -> None:
        self._prepared_at = time.monotonic()
        self._prepared_source_urls = tuple(
            str(url or "").strip() for url in source_urls if str(url or "").strip()
        )
        self._queue_title = str(queue_title or "Download Queue").strip() or "Download Queue"
        self._queue_profile_name = str(profile_name or "").strip()
        self._queue_items = []
        for entry in entries:
            url = str(entry.get("url") or "").strip()
            if not url:
                continue
            self._queue_items.append(
                {
                    **dict(entry),
                    "url": url,
                    "title": str(entry.get("title") or url).strip() or url,
                    "source_url": str(entry.get("source_url") or url).strip() or url,
                    "source_title": str(entry.get("source_title") or "").strip(),
                    "folder_name": str(entry.get("folder_name") or "").strip(),
                    "is_live": bool(entry.get("is_live")),
                    "status": str(entry.get("status") or "waiting").lower(),
                }
            )
        self._queue_changed()

    def queue_is_prepared(self) -> bool:
        if (
            self._queue_items
            and time.monotonic() - float(getattr(self, "_prepared_at", 0.0))
            > self._PREPARED_QUEUE_MAX_AGE
        ):
            self._invalidate_prepared_queue()
            return False
        return bool(
            self._queue_items
            and self._prepared_source_urls
            and self._source_signature() == self._prepared_source_urls
        )

    def queue_entries(self) -> list[dict]:
        return [dict(entry) for entry in self._queue_items]

    def queue_title(self) -> str:
        return self._queue_title or "Download Queue"

    def set_queue_item_status(self, index: int, status: str, title: str = "") -> None:
        if not 0 <= index < len(self._queue_items):
            return
        entry = self._queue_items[index]
        entry["status"] = str(status or "waiting").lower()
        if title.strip():
            entry["title"] = title.strip()
        self._queue_view_index = index
        self._queue_changed()

    def set_live_source(self, url: str, is_live: bool = True) -> None:
        cleaned = str(url or "").strip()
        if not cleaned:
            return
        if is_live:
            self._known_live_urls.add(cleaned)
        else:
            self._known_live_urls.discard(cleaned)
        self._sync_mode_visibility()

    def is_live_url(self, url: str) -> bool:
        return str(url or "").strip() in self._known_live_urls

    def is_current_live(self) -> bool:
        urls = self.download_urls()
        return len(urls) == 1 and self.is_live_url(urls[0])

    def set_recording_active(self, active: bool) -> None:
        self._recording_active = bool(active)
        self._sync_mode_visibility()

    def set_application_confirmation_visible(self, visible: bool) -> None:
        """Temporarily suppress the function bar while an app confirmation is open."""
        self._application_confirmation_visible = bool(visible)
        self._sync_mode_visibility()
        self.apply_scale(self._scale_factor)

    def function_radio_center_in(self, ancestor: QWidget) -> QPoint:
        """Return the active media radio-node center mapped into *ancestor*."""
        radio = self.video_radio if self.video_radio.isChecked() else self.audio_radio
        diameter, left = media_choice_radio_metrics(self._scale_factor)
        local_center = QPoint(left + diameter // 2, radio.height() // 2)
        return radio.mapTo(ancestor, local_center)

    def _sync_download_validation(self) -> None:
        if self._launch_handoff_phase:
            return
        if self._password_mode:
            self.invalid_url_label.setVisible(self._password_status_active)
            self.audio_radio.show()
            self.audio_radio.setText("")
            self.video_radio.hide()
            self.download_button.setEnabled(
                self._controls_enabled and self._password_attempt_open
            )
            self.download_button.setProperty("cancel", False)
            self.download_button.style().unpolish(self.download_button)
            self.download_button.style().polish(self.download_button)
            self.download_button.update()
            return

        if self.current_mode != "download":
            self.invalid_url_label.hide()
            self.folder_picker.hide()
            self.url_bar.hide()
            self.url_add_button.hide()
            self.url_history_up_button.hide()
            self.url_history_down_button.hide()
            self.audio_radio.hide()
            self.video_radio.hide()
            self.progress_bar.hide()
            self.progress_status.hide()
            self.download_button.hide()
            return

        show_invalid = (
            not self._progress_visible
            and not self._folder_picker_active
            and not self._folder_picker_transitioning
            and (self._invalid_url_active or self._password_status_retracting)
        )
        show_media = bool(
            not self._progress_visible
            and not show_invalid
            and not self._download_step_mode
            and not self._download_step_transitioning
            and not self._folder_picker_active
            and not self._folder_picker_transitioning
        )
        self.invalid_url_label.setVisible(show_invalid)
        message_active = bool(
            self._progress_visible
            or self._download_step_mode
            or self._download_step_transitioning
        ) and not self._folder_picker_active and not self._folder_picker_transitioning
        self._sync_message_indicator(message_active)
        self.audio_radio.setVisible(show_media or show_invalid or message_active)
        self.video_radio.setVisible(
            (show_media or show_invalid) and not self._password_status_retracting
        )
        if self._password_status_retracting:
            self.audio_radio.setText("")
        # Quality and location selection are both function-bar states. Their
        # controls are children of download_card, so the canonical bar itself
        # must remain interactive throughout either state.
        self.download_card.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, False
        )
        self.url_bar.setEnabled(self._controls_enabled)
        self.url_add_button.setEnabled(
            self._controls_enabled
            and not self._progress_visible
            and not self._download_step_mode
            and not self._download_step_transitioning
            and is_probable_url(self.url_bar.text().strip())
        )
        self.audio_radio.setEnabled(self._controls_enabled)
        self.video_radio.setEnabled(self._controls_enabled)
        self.download_step_bar.setEnabled(self._controls_enabled)
        self.folder_picker.setEnabled(self._controls_enabled)
        self._sync_url_history_buttons()

        if self._progress_visible:
            self.download_button.setEnabled(
                self._cancel_enabled
                or self._progress_confirmation_callback is not None
                or self._progress_acknowledgement_callback is not None
            )
        else:
            self.download_button.setEnabled(self._controls_enabled)
        self.download_button.setProperty(
            "cancel",
            self._progress_visible
            and self._progress_confirmation_callback is None,
        )
        self.download_button.style().unpolish(self.download_button)
        self.download_button.style().polish(self.download_button)
        self.download_button.update()

    def begin_progress(self, stage: str, *, live: bool = False) -> None:
        self._progress_notice_timer.stop()
        self._progress_confirmation_callback = None
        self._progress_acknowledgement_callback = None
        self._recording_active = bool(live)
        self._cancel_enabled = True
        canonical = self._canonical_stage(stage)
        self._progress_preserve_url = canonical in {
            "Probing beyond the veil",
            "Tracing essence resonance",
            "Delving beyond the veil",
        }
        self._set_progress_visible(True)
        self._dot_count = 0
        self.set_progress_stage(stage)
        self.progress_bar.reset()
        self.progress_bar.set_indeterminate(True)
        self._progress_queue_detail = ""
        self._status_suffix = ""
        self._ellipsis_timer.start()

    @staticmethod
    def _canonical_stage(stage: str) -> str:
        raw = " ".join(str(stage or "").split()).strip().rstrip(".")
        text = raw.lower()
        if not text:
            return "Ready"
        if "cancel" in text:
            return "Cancelling"
        if "record" in text:
            return "Recording"
        if "delving beyond the veil" in text:
            return "Delving beyond the veil"
        if "summoning target" in text:
            return "Summoning target"
        if "binding the ghostblood" in text:
            return "Binding the ghostblood"
        if "reading audio" in text or "probing audio" in text:
            return "Reading audio information"
        if ("extract" in text or "convert" in text) and "audio" in text:
            return "Extracting audio"
        if "merg" in text:
            return "Merging files"
        if "final" in text or "completed" in text:
            return "Finalizing"
        if "refresh" in text and "source" in text:
            return "Refreshing source"
        if "resolving with" in text or "resolv" in text:
            return "Probing beyond the veil"
        if "locat" in text and "source media" in text:
            return "Locating source media"
        if "locat" in text and "media" in text:
            return "Locating media"
        if "connect" in text:
            return "Connecting to media"
        if "source media" in text and "download" in text:
            return "Downloading source media"
        if "download" in text and "audio" in text:
            return "Downloading audio"
        if "download" in text and "video" in text:
            return "Downloading video"
        if "download" in text and "media" in text:
            return "Downloading media"
        if text == "downloading" or text.startswith("download "):
            return raw
        if "inspect" in text:
            return "Tracing essence resonance"
        if "check" in text:
            return raw
        if "prepar" in text or "queue" in text:
            return "Preparing ritual"
        return raw

    def _log_message(self, message: str) -> None:
        cleaned = " ".join(str(message or "").split())
        if cleaned and cleaned != self._last_logged_message:
            self._last_logged_message = cleaned
            self.message_logged.emit(cleaned)

    def set_progress_stage(self, stage: str) -> None:
        self._stage = self._canonical_stage(stage)
        self._log_message(self._stage)
        self._render_ellipsis()

    def update_progress(self, update, overall_percent: float | None = None) -> None:
        self.set_progress_stage(str(getattr(update, "stage", "Downloading")))
        elapsed = getattr(update, "elapsed_seconds", None)
        percent = overall_percent if overall_percent is not None else getattr(update, "percent", None)
        if elapsed is not None and percent is None:
            self.progress_bar.set_indeterminate(True)
        elif percent is None:
            self.progress_bar.set_indeterminate(True)
        else:
            self.progress_bar.set_percent(float(percent))

        parts: list[str] = []
        if percent is not None:
            parts.append(f"{max(0.0, min(100.0, float(percent))):.0f}%")
        if elapsed is not None:
            seconds = max(0, int(elapsed))
            hours, remainder = divmod(seconds, 3600)
            minutes, seconds = divmod(remainder, 60)
            elapsed_text = (
                f"{hours:02d}:{minutes:02d}:{seconds:02d}"
                if hours
                else f"{minutes:02d}:{seconds:02d}"
            )
            parts.append(elapsed_text)
        speed = getattr(update, "speed_bytes", None)
        eta = getattr(update, "eta_seconds", None)
        if eta is not None and elapsed is None:
            minutes, seconds = divmod(max(0, int(eta)), 60)
            parts.append(f"{minutes}:{seconds:02d} left")
        if bool(getattr(update, "accelerated", False)):
            parts.append("accelerated")
        if self._progress_queue_detail:
            parts.insert(0, self._progress_queue_detail)

        suffix = "  •  ".join(parts)
        self._status_suffix = suffix
        self._render_ellipsis()

        downloaded = getattr(update, "downloaded_bytes", None)
        total = getattr(update, "total_bytes", None)
        filename = str(getattr(update, "filename", "") or "").strip()
        tooltip_parts: list[str] = []
        if filename:
            tooltip_parts.append(filename)
        if downloaded is not None and total:
            tooltip_parts.append(
                f"{self._format_bytes(downloaded)} / {self._format_bytes(total)}"
            )
        elif downloaded is not None:
            tooltip_parts.append(self._format_bytes(downloaded))
        if speed:
            tooltip_parts.append(f"{self._format_bytes(speed)}/s")
        if suffix:
            tooltip_parts.append(suffix)
        tooltip = "\n".join(tooltip_parts)
        self.progress_bar.setToolTip(tooltip)
        self.progress_status.setToolTip(tooltip)

    def set_queue_detail(self, completed: int, total: int) -> None:
        self._progress_queue_detail = f"{completed} of {total}" if total > 1 else ""
        self._render_ellipsis()

    def mark_cancelling(self) -> None:
        self._cancel_enabled = False
        self.set_progress_stage("Cancelling")
        self.progress_bar.set_indeterminate(True)
        self._sync_download_validation()

    def mark_stopping(self) -> None:
        self._cancel_enabled = False
        self.set_progress_stage("Finalizing")
        self._sync_download_validation()

    def finish_progress_notice(self, message: str, *, display_ms: int = 4200) -> None:
        """Show a completed-operation message in the existing progress message area."""
        cleaned = " ".join(str(message or "").split()) or "Ready"
        self._ellipsis_timer.stop()
        self._progress_notice_timer.stop()
        self._progress_confirmation_callback = None
        self._progress_acknowledgement_callback = None
        self._cancel_enabled = False
        self._recording_active = False
        self._status_suffix = ""
        self._set_progress_visible(True)
        self.progress_bar.set_indeterminate(False)
        self.progress_bar.reset()
        self.progress_status.setText(cleaned)
        self._log_message(cleaned)
        self._sync_download_validation()
        self._progress_notice_timer.start(max(1000, int(display_ms)))

    def request_progress_confirmation(
        self, message: str, on_continue: Callable[[], None]
    ) -> None:
        """Pause setup in the existing radio-status display until Continue is pressed."""
        cleaned = " ".join(str(message or "").split()) or "Target found, type unknown."
        self._ellipsis_timer.stop()
        self._progress_notice_timer.stop()
        self._progress_confirmation_callback = on_continue
        self._progress_acknowledgement_callback = None
        self._progress_preserve_url = True
        self._cancel_enabled = False
        self._recording_active = False
        self._status_suffix = ""
        self._stage = cleaned
        self._set_progress_visible(True)
        self.progress_bar.set_indeterminate(False)
        self.progress_bar.reset()
        self.progress_status.setText(cleaned)
        self._log_message(cleaned)
        self._sync_download_validation()

    def request_progress_acknowledgement(
        self, message: str, on_cancel: Callable[[], None]
    ) -> None:
        """Hold a terminal source message in the radio display until Cancel."""
        cleaned = " ".join(str(message or "").split()) or "Target not found."
        self._ellipsis_timer.stop()
        self._progress_notice_timer.stop()
        self._progress_confirmation_callback = None
        self._progress_acknowledgement_callback = on_cancel
        self._progress_preserve_url = True
        self._cancel_enabled = False
        self._recording_active = False
        self._status_suffix = ""
        self._stage = cleaned
        self._set_progress_visible(True)
        self.progress_bar.set_indeterminate(False)
        self.progress_bar.reset()
        self.progress_status.setText(cleaned)
        self._log_message(cleaned)
        self._sync_download_validation()

    def show_transient_status(self, message: str, duration_ms: int = 1500) -> bool:
        """Show a short hint in the existing radio/progress message area.

        A running operation keeps its stage, bar and cancel state; the hint only
        replaces the text until it expires. Returns False when that area is not
        on screen (launch handoff or an application confirmation), so the caller
        can use another channel.
        """
        if self._launch_handoff_phase or self._application_confirmation_visible:
            return False
        cleaned = " ".join(str(message or "").split())
        if not cleaned:
            return False
        if not self._progress_visible:
            self.finish_progress_notice(cleaned, display_ms=duration_ms)
            return True
        self._transient_status = cleaned
        self._transient_status_until = time.monotonic() + duration_ms / 1000.0
        self.progress_status.setText(cleaned)
        QTimer.singleShot(duration_ms, self._render_ellipsis)
        return True

    def _clear_progress_notice(self) -> None:
        self._set_progress_visible(False)
        self.post_message("Ready")

    def end_progress(self, status: str) -> None:
        self._ellipsis_timer.stop()
        self._progress_notice_timer.stop()
        self._progress_confirmation_callback = None
        self._progress_acknowledgement_callback = None
        self._cancel_enabled = False
        self._recording_active = False
        self._progress_preserve_url = False
        self._set_progress_visible(False)
        self.post_message(status)

    def post_message(self, message: str, *, expand: bool = True) -> None:
        cleaned = " ".join(str(message or "").split()) or "Ready"
        self._log_message(cleaned)

    def set_controls_enabled(self, enabled: bool) -> None:
        self._controls_enabled = bool(enabled)
        for button in self.mode_tabs.values():
            button.setEnabled(enabled)
        self.url_bar.setEnabled(enabled)
        self._sync_download_validation()

    def _set_progress_visible(self, visible: bool) -> None:
        changed = bool(visible) != self._progress_visible
        self._progress_visible = bool(visible)
        if not self._progress_visible:
            self._progress_confirmation_callback = None
            self._progress_acknowledgement_callback = None
            self._progress_preserve_url = False
        self._sync_mode_visibility()
        if changed and hasattr(self, "download_card"):
            self.apply_scale(self._scale_factor)
        if changed and hasattr(self, "queue_bar"):
            self._refresh_queue_bar()

    def _sync_mode_visibility(self) -> None:
        if self._launch_handoff_phase:
            # Pass 2 owns visibility manually until the launch indicator has
            # become Audio and the real function bar finishes expanding.
            if self._launch_handoff_phase == "hidden":
                self._apply_launch_handoff_visibility()
            return
        download = self.current_mode == "download"
        available_modes = self.available_modes()
        # Functions are switched from the sigil rail beside the window; the old
        # tab buttons stay as hidden objects so nothing else depends on them.
        for button in self.mode_tabs.values():
            button.setVisible(False)

        if self._application_confirmation_visible:
            for button in self.mode_tabs.values():
                button.hide()
            self.download_card.hide()
            self.url_add_button.hide()
            self.url_history_up_button.hide()
            self.url_history_down_button.hide()
            self.download_step_bar.hide()
            self.folder_picker.hide()
            self.download_complete.hide()
            self.sign_in.hide()
            self.parallel_card.hide()
            self.mini_music_player.hide()
            self.queue_bar.hide()
            self.future_label.hide()
            self.transfer_panel.hide()
            return

        if self._password_mode:
            for button in self.mode_tabs.values():
                button.hide()
            self.url_bar.show()
            self.url_add_button.hide()
            self.url_history_up_button.hide()
            self.url_history_down_button.hide()
            self.invalid_url_label.setVisible(self._password_status_active)
            self.audio_radio.show()
            self.audio_radio.setText("")
            self.video_radio.hide()
            self.progress_bar.hide()
            self.progress_status.hide()
            self.download_button.show()
            self.download_button.setText("Enter")
            self.future_label.hide()
            self.mini_music_player.hide()
            self.download_step_bar.hide()
            self.folder_picker.hide()
            self._sync_download_validation()
            return

        if self._completion_active or self._completion_transitioning:
            for button in self.mode_tabs.values():
                button.hide()
            self.download_card.hide()
            self.url_bar.hide()
            self.url_add_button.hide()
            self.url_history_up_button.hide()
            self.url_history_down_button.hide()
            self.invalid_url_label.hide()
            self.audio_radio.hide()
            self.video_radio.hide()
            self.progress_bar.hide()
            self.progress_status.hide()
            self.download_button.hide()
            self.future_label.hide()
            self.mini_music_player.hide()
            self.queue_bar.hide()
            self.download_step_bar.hide()
            self.folder_picker.hide()
            if self._parallel_mode:
                self.download_complete.hide()
                self.sign_in.hide()
                self.parallel_card.show()
            elif self._signin_mode:
                self.download_complete.hide()
                self.parallel_card.hide()
                self.sign_in.show()
            else:
                self.sign_in.hide()
                self.parallel_card.hide()
                self.download_complete.show()
            return

        folder_visible = bool(
            download
            and not self._password_mode
            and not self._progress_visible
            and (self._folder_picker_active or self._folder_picker_transitioning)
        )
        show_download_step = bool(
            (self._download_step_mode or self._download_step_transitioning)
            and download
            and not self._password_mode
            and not self._progress_visible
            and not folder_visible
        )
        self.download_card.setVisible(True)
        if folder_visible:
            for button in self.mode_tabs.values():
                button.hide()
        self.url_bar.setVisible(
            download
            and not folder_visible
            and not show_download_step
            and (not self._progress_visible or self._progress_preserve_url)
        )
        show_url_aux = bool(
            download
            and not folder_visible
            and (not self._progress_visible or self._progress_preserve_url)
        )
        self.url_add_button.setVisible(show_url_aux)
        self.url_history_up_button.setVisible(show_url_aux)
        self.url_history_down_button.setVisible(show_url_aux)

        inline_visible = bool(
            download
            and not self._progress_visible
            and not folder_visible
            and not show_download_step
            and (self._invalid_url_active or self._password_status_retracting)
        )
        self.invalid_url_label.setVisible(inline_visible)
        message_active = bool(
            download
            and not folder_visible
            and (self._progress_visible or show_download_step)
        )
        self._sync_message_indicator(message_active)
        self.audio_radio.setVisible(
            download
            and not folder_visible
            and (message_active or not self._progress_visible)
            and (message_active or not show_download_step)
        )
        if self._password_status_retracting:
            self.audio_radio.setText("")
        self.video_radio.setVisible(
            download
            and not self._progress_visible
            and not folder_visible
            and not show_download_step
            and not self._password_status_retracting
        )
        self.progress_bar.setVisible(
            download and self._progress_visible and not self._progress_preserve_url
        )
        self.progress_status.setVisible(
            download and (self._progress_visible or show_download_step)
        )
        if not self._progress_visible:
            self.progress_bar.set_indeterminate(False)
        self.download_button.setVisible(
            download and not folder_visible and not show_download_step
        )

        feature = FUNCTION_BY_ID.get(self.current_mode)
        placeholder = feature is not None and not feature.functional
        self.future_label.setText(
            f"{feature.label} is not yet available." if placeholder else ""
        )
        transfer_ready = self.current_mode == "transfer" and self._mode_available("transfer")
        self.future_label.setVisible(not download and placeholder)
        self.transfer_panel.setVisible(transfer_ready)
        if transfer_ready:
            self.transfer_panel.raise_()

        self.download_step_bar.setVisible(show_download_step)
        self.folder_picker.setVisible(folder_visible)
        bar_slot_free = bool(
            download
            and not self._password_mode
            and not show_download_step
            and not folder_visible
        )
        queue_in_slot = bool(bar_slot_free and self._queue_bar_wanted())
        self.queue_bar.setVisible(queue_in_slot)
        self.mini_music_player.setVisible(
            bool(
                self._music_unlocked
                and self._music_player_requested
                and bar_slot_free
                and not queue_in_slot
            )
        )
        if queue_in_slot:
            self.queue_bar.raise_()

        if download:
            if self._progress_visible:
                if self._progress_acknowledgement_callback is not None:
                    self.download_button.setText("Cancel")
                elif self._progress_confirmation_callback is not None:
                    self.download_button.setText("Continue")
                else:
                    self.download_button.setText(
                        "Stop" if self._recording_active else "Cancel"
                    )
            elif self._tab_preview_active:
                self.download_button.setText("Preview")
            else:
                self.download_button.setText(
                    "Record" if self.is_current_live() else "Download"
                )
        self._sync_url_history_buttons()
        self._sync_download_validation()

    def _sync_message_indicator(self, active: bool) -> None:
        """Audio is the one indicator the message display grows from.

        Video hides while a message is up (see _sync_mode_visibility) and the
        Audio dot stays, bare and selected, until the message ends.
        """
        radio = self.audio_radio
        if active:
            radio.setText("")
            radio.set_message_indicator(True)
        elif radio._message_indicator:
            radio.set_message_indicator(False)
            if not (self._password_mode or self._password_status_active
                    or self._password_status_retracting or self._invalid_url_active):
                radio.setText("Audio")

    def _advance_ellipsis(self) -> None:
        self._dot_count = (self._dot_count + 1) % 4
        self._render_ellipsis()

    def _render_ellipsis(self) -> None:
        if not self._progress_visible:
            return
        if time.monotonic() < self._transient_status_until:
            self.progress_status.setText(self._transient_status)
            return
        suffix = self._status_suffix
        stage = self._stage if suffix else self._stage + "." * self._dot_count
        if suffix:
            stage = f"{stage}  •  {suffix}"
        elif self._progress_queue_detail:
            stage = f"{stage}  •  {self._progress_queue_detail}"
        self.progress_status.setText(stage)

    @staticmethod
    def _format_bytes(value: float | int) -> str:
        amount = float(value)
        units = ("B", "KB", "MB", "GB", "TB")
        for unit in units:
            if amount < 1024 or unit == units[-1]:
                return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
            amount /= 1024
        return f"{amount:.1f} TB"

    def shutdown_music(self) -> None:
        self.mini_music_player.shutdown()
