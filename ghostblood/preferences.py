from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from typing import Callable

from PySide6.QtCore import (
    QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSize, QTimer, QUrl, Qt, Signal
)
from PySide6.QtGui import (
    QBrush, QColor, QDesktopServices, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap, QRadialGradient
)
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QFrame, QLabel, QLineEdit,
    QPushButton, QRadioButton, QScrollArea, QWidget
)

from .acceleration import ACCELERATION_CHOICES, ACCELERATION_LEVELS, DEFAULT_ACCELERATION_LEVEL
from .audio_extraction import (
    AUDIO_FORMAT_LABELS,
    AUDIO_FORMATS,
    DEFAULT_AUDIO_FORMAT,
    normalize_audio_format,
)
from .future_features import FUNCTIONS
from .profiles import is_probable_url
from .unlocks import MUSIC_UNLOCK_BIT
from .version import APP_VERSION, FOOTER_VERSION
from .pages import (
    CopyUrlLabel, FolderPickerExtender, GuidePanelHeading, GuideQuickLinkButton,
    GuideReleaseTimeline, GuideStepRow, GuideTopicDelegate, OrnateGhostbloodPanel,
    ToggleSwitch, scaled_rect,
)

UPDATE_ON_STARTUP_KEY = "updates/auto_check"
ASK_EVERY_TIME = "Ask every time"
DOWNLOAD_QUALITY_CHOICES = (ASK_EVERY_TIME, "Highest", "High", "Medium", "Low", "Lowest")
SCROLL_LEFT = 165


class ScrollSidebarPage(QWidget):
    CONTENT_WIDTH = 570
    SIDEBAR_WIDTH = 150
    BODY_HEIGHT = 384
    SCROLL_FOOTER_HEIGHT = 28
    SCROLL_FOOTER_MARGIN = 16
    SCROLL_FOOTER_BOTTOM = 10

    def __init__(self, *, with_sidebar: bool = True) -> None:
        super().__init__()
        self.setObjectName("PageSurface")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("ContentScroll")
        self.scroll.setWidgetResizable(False)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self.content = QWidget()
        self.content.setObjectName("PageSurface")
        self.content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.scroll.setWidget(self.content)

        self.bottom_version = QLabel(FOOTER_VERSION, self.content)
        self.bottom_version.setObjectName("BottomVersionLabel")
        self.bottom_version.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.show_footer = True

        if with_sidebar:
            self.sidebar = QWidget(self)
            self.sidebar.setObjectName("Sidebar")
            self.sidebar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.scale_factor = 1.0

    def apply_shell_scale(
        self,
        scale: float,
        content_height: int,
        *,
        body_height: int | None = None,
    ) -> None:
        self.scale_factor = scale
        viewport_height = max(self.BODY_HEIGHT, int(body_height or self.BODY_HEIGHT))
        if self.show_footer:
            footer_y = max(
                viewport_height - self.SCROLL_FOOTER_HEIGHT - self.SCROLL_FOOTER_BOTTOM,
                content_height + self.SCROLL_FOOTER_MARGIN,
            )
            total_height = max(
                viewport_height,
                footer_y + self.SCROLL_FOOTER_HEIGHT + self.SCROLL_FOOTER_BOTTOM,
            )
        else:
            footer_y = 0
            total_height = max(viewport_height, content_height)
        self.scroll.setGeometry(
            scaled_rect(scale, 0, 0, self.CONTENT_WIDTH, viewport_height)
        )
        self.content.resize(
            round(self.CONTENT_WIDTH * scale),
            round(total_height * scale),
        )
        self.bottom_version.setVisible(self.show_footer)
        if self.show_footer:
            self.bottom_version.setGeometry(
                scaled_rect(scale, 0, footer_y, self.CONTENT_WIDTH, self.SCROLL_FOOTER_HEIGHT)
            )
            self.bottom_version.raise_()
        self.scroll.verticalScrollBar().setSingleStep(max(12, round(24 * scale)))
        sidebar = getattr(self, "sidebar", None)
        if sidebar is not None:
            sidebar.setGeometry(
                scaled_rect(
                    scale,
                    self.CONTENT_WIDTH,
                    0,
                    self.SIDEBAR_WIDTH,
                    viewport_height,
                )
            )


class PreferencesBackdrop(QWidget):
    """Parchment preferences surface with verified assets and optional motion."""

    REFERENCE_WIDTH = 706.0
    REFERENCE_HEIGHT = 384.0
    MOTION_CYCLE_SECONDS = 96.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._background = QPixmap()
        self._scaled_cache = QPixmap()
        self._bottom_corner_radius = 0.0
        self._right_sigil = QPixmap()
        self._left_sigil = QPixmap()
        self._heading_ornament = QPixmap()
        self._footer_ornament = QPixmap()
        self._active_marker = QPixmap()
        self._active_section = "general"
        self._motion_enabled = True
        self._motion_elapsed = 0.0
        self._motion_last_tick = monotonic()
        self._motion_timer = QTimer(self)
        self._motion_timer.setInterval(50)
        self._motion_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._motion_timer.timeout.connect(self._advance_motion)
        self._motion_timer.start()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)

    def configure_assets(self, asset_root: Path) -> None:
        self._background = QPixmap(
            str(asset_root / "backgrounds" / "preferences_background_parchment.png")
        )
        self._scaled_cache = QPixmap()
        self._right_sigil = QPixmap(
            str(asset_root / "sigils" / "preferences_sigil_right_viewport_4x.png")
        )
        self._left_sigil = QPixmap(
            str(asset_root / "sigils" / "preferences_sigil_left_4x.png")
        )
        self._heading_ornament = QPixmap(
            str(asset_root / "ornaments" / "ornament_section_heading_4x.png")
        )
        self._footer_ornament = QPixmap(
            str(asset_root / "ornaments" / "ornament_footer_center_4x.png")
        )
        self._active_marker = QPixmap(
            str(asset_root / "ornaments" / "ornament_active_navigation_marker_4x.png")
        )
        self.update()

    def set_active_section(self, section_id: str) -> None:
        self._active_section = str(section_id)
        self.update()

    def set_bottom_corner_radius(self, radius: float) -> None:
        """Round the bottom corners to match the window's own corners.

        The parchment reaches the bottom of the window, so without this it
        would paint square corners over the window's rounded ones.
        """
        radius = max(0.0, float(radius))
        if radius != self._bottom_corner_radius:
            self._bottom_corner_radius = radius
            self.update()

    def bottom_corner_radius(self) -> float:
        return self._bottom_corner_radius

    def set_motion_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        was_enabled = self._motion_enabled
        self._motion_enabled = enabled
        self._motion_last_tick = monotonic()
        if enabled:
            if not was_enabled:
                self._motion_elapsed = self.MOTION_CYCLE_SECONDS * 0.46
            if not self._motion_timer.isActive():
                self._motion_timer.start()
        elif self._motion_timer.isActive():
            self._motion_timer.stop()
        self.update()

    def motion_enabled(self) -> bool:
        return self._motion_enabled

    def _advance_motion(self) -> None:
        now = monotonic()
        elapsed = now - self._motion_last_tick
        self._motion_last_tick = now
        top_level = self.window()
        if (
            not self._motion_enabled
            or not self.isVisible()
            or top_level.isMinimized()
            or not top_level.isActiveWindow()
        ):
            return
        self._motion_elapsed = (
            self._motion_elapsed + min(max(elapsed, 0.0), 0.25)
        ) % self.MOTION_CYCLE_SECONDS
        self.update()

    def _paint_motion(self, painter: QPainter, sx: float, sy: float) -> None:
        if not self._motion_enabled or self.width() <= 1 or self.height() <= 1:
            return

        phase = self._motion_elapsed / self.MOTION_CYCLE_SECONDS
        angle = phase * math.tau
        width = float(self.width())
        height = float(self.height())

        haze = QRadialGradient(
            width * (0.22 + 0.035 * math.sin(angle)),
            height * (0.24 + 0.025 * math.cos(angle)),
            max(width, height) * 0.58,
        )
        haze.setColorAt(0.0, QColor(255, 252, 247, 15))
        haze.setColorAt(0.48, QColor(244, 238, 230, 7))
        haze.setColorAt(1.0, QColor(244, 238, 230, 0))
        painter.fillRect(self.rect(), QBrush(haze))

        glow_wave = max(0.0, math.sin(angle - math.pi * 0.35)) ** 4
        glow = QRadialGradient(
            width * (0.78 + 0.025 * math.cos(angle)),
            height * (0.72 + 0.02 * math.sin(angle)),
            max(width, height) * 0.50,
        )
        glow.setColorAt(0.0, QColor(126, 30, 34, round(5 + 19 * glow_wave)))
        glow.setColorAt(0.48, QColor(112, 25, 29, round(2 + 8 * glow_wave)))
        glow.setColorAt(1.0, QColor(112, 25, 29, 0))
        painter.fillRect(self.rect(), QBrush(glow))

        gloss_center = width * (0.50 + 0.70 * math.sin(angle))
        gloss_span = max(70.0, width * 0.22)
        gloss = QLinearGradient(
            gloss_center - gloss_span,
            0.0,
            gloss_center + gloss_span,
            height,
        )
        gloss.setColorAt(0.0, QColor(255, 255, 255, 0))
        gloss.setColorAt(0.42, QColor(255, 255, 255, 4))
        gloss.setColorAt(0.50, QColor(255, 255, 255, 17))
        gloss.setColorAt(0.58, QColor(255, 255, 255, 4))
        gloss.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(self.rect(), QBrush(gloss))


    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        radius = self._bottom_corner_radius
        if radius > 0:
            # The same antialiased rounded rectangle the window body uses,
            # extended above the top so only the bottom corners are rounded.
            clip = QPainterPath()
            clip.addRoundedRect(
                QRectF(0, -2 * radius, self.width() - 1, self.height() - 1 + 2 * radius),
                radius,
                radius,
            )
            painter.setClipPath(clip)

        if not self._background.isNull():
            target_size = self._background.size().scaled(
                self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding
            )
            # Scaled once per size: this repaints on every resize step.
            if self._scaled_cache.isNull() or self._scaled_cache.size() != target_size:
                self._scaled_cache = self._background.scaled(
                    target_size,
                    Qt.AspectRatioMode.IgnoreAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            scaled = self._scaled_cache
            painter.drawPixmap(
                (self.width() - scaled.width()) // 2,
                (self.height() - scaled.height()) // 2,
                scaled,
            )
        else:
            painter.fillRect(self.rect(), QColor("#F1EEE9"))

        # Ornaments are drawn at their native size. The sidebar ornaments stay
        # where the sidebar is; the large sigil stays in the top-right corner.
        sx = sy = 1.0
        right_x = max(460.0, self.width() - (self.REFERENCE_WIDTH - 460.0))

        self._paint_motion(painter, sx, sy)
        phase = self._motion_elapsed / self.MOTION_CYCLE_SECONDS
        angle = phase * math.tau
        right_dx = (1.7 * math.sin(angle)) if self._motion_enabled else 0.0
        right_dy = (1.2 * math.cos(angle)) if self._motion_enabled else 0.0
        left_dx = (0.8 * math.cos(angle)) if self._motion_enabled else 0.0
        left_dy = (0.7 * math.sin(angle)) if self._motion_enabled else 0.0

        if not self._right_sigil.isNull():
            target = QRectF(
                right_x + right_dx * sx,
                right_dy * sy,
                246 * sx,
                315 * sy,
            )
            painter.save()
            center = target.center()
            painter.translate(center.x(), center.y())
            painter.rotate(0.45 * math.sin(angle) if self._motion_enabled else 0.0)
            painter.translate(-center.x(), -center.y())
            painter.drawPixmap(target, self._right_sigil, QRectF(self._right_sigil.rect()))
            painter.restore()
        if not self._left_sigil.isNull():
            target = QRectF(
                (42 + left_dx) * sx,
                (260 + left_dy) * sy,
                65 * sx,
                65 * sy,
            )
            painter.drawPixmap(target, self._left_sigil, QRectF(self._left_sigil.rect()))

        logical_height = self.height() / sx if sx > 0 else self.REFERENCE_HEIGHT
        sidebar_end_y = max(330.0, logical_height - 8.0)

        painter.setPen(QPen(QColor("#D8D2CC"), max(1.0, sx)))
        painter.drawLine(
            QPointF(155 * sx, 8 * sy),
            QPointF(155 * sx, sidebar_end_y * sy),
        )

        marker_index = {
            "general": 0,
            "downloads": 1,
            "maintenance": 2,
        }.get(self._active_section)
        if marker_index is not None and not self._active_marker.isNull():
            marker_target = QRectF(14 * sx, (47 + marker_index * 45) * sy, 4 * sx, 32 * sy)
            painter.drawPixmap(
                marker_target,
                self._active_marker,
                QRectF(self._active_marker.rect()),
            )

        painter.end()
        super().paintEvent(event)


class PreferencesSidebarButton(QPushButton):
    """Minimal sidebar action with independent active and inactive icon assets."""

    def __init__(self, text: str, section_id: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.section_id = section_id
        self._active_icon = QIcon()
        self._inactive_icon = QIcon()
        self.setObjectName("PreferencesSidebarButton")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def configure_icons(self, active_path: Path, inactive_path: Path) -> None:
        self._active_icon = QIcon(str(active_path))
        self._inactive_icon = QIcon(str(inactive_path))
        self._sync_icon()

    def set_selected(self, selected: bool) -> None:
        selected = bool(selected)
        self.setChecked(selected)
        self.setProperty("selected", selected)
        self._sync_icon()
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _sync_icon(self) -> None:
        self.setIcon(self._active_icon if self.isChecked() else self._inactive_icon)


class MinimalPreferenceRow(QWidget):
    """One approved preference row with icon, explanation, and compact switch."""

    def __init__(
        self,
        title: str,
        description: str,
        parent: QWidget | None = None,
        *,
        compact: bool = False,
    ) -> None:
        super().__init__(parent)
        self.compact = compact
        self.icon = QLabel(self)
        self._source_pixmap = QPixmap()
        self.icon.setObjectName("MinimalPreferenceIcon")
        self.icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = QLabel(title, self)
        self.title.setObjectName("MinimalPreferenceTitle")
        self.description = QLabel(description, self)
        self.description.setObjectName("MinimalPreferenceDescription")
        self.description.setWordWrap(True)
        self.toggle = ToggleSwitch(self)
        self._alternate_control: QWidget | None = None
        self._toggle_hidden = False
        self.toggle.toggled.connect(self._sync_state_surface)

    @property
    def label(self) -> QLabel:
        return self.title

    def set_icon(self, icon_path: Path | None) -> None:
        if icon_path is None or not icon_path.is_file():
            self._source_pixmap = QPixmap()
            self.icon.clear()
            self.icon.hide()
            return
        self._source_pixmap = QPixmap(str(icon_path))
        self.icon.setPixmap(self._source_pixmap)
        self.icon.show()

    def set_alternate_control(
        self, control: QWidget, *, always_visible: bool = False, beside_switch: bool = False
    ) -> None:
        """Place a control where the switch would be; with always_visible the switch is dropped.

        With beside_switch the control is always shown, left of the switch."""
        self._alternate_control = control
        self._alternate_beside_switch = beside_switch
        control.setParent(self)
        if always_visible:
            self._toggle_hidden = True
            self.toggle.hide()
        self._sync_state_surface()

    def set_checked(self, checked: bool) -> None:
        self.toggle.setChecked(bool(checked))
        self._sync_state_surface()

    def _sync_state_surface(self, _checked: bool | None = None) -> None:
        if self._alternate_control is not None:
            self._alternate_control.setVisible(
                self._toggle_hidden
                or getattr(self, "_alternate_beside_switch", False)
                or not self.toggle.isChecked()
            )

    def set_visual_scale(self, scale: float) -> None:
        self.toggle.set_visual_scale(scale)
        icon_size = max(20, round((26 if self.compact else 34) * scale))
        if not self._source_pixmap.isNull():
            self.icon.setPixmap(
                self._source_pixmap.scaled(
                    icon_size,
                    icon_size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        self._layout_children(scale)

    def _layout_children(self, scale: float) -> None:
        logical_width = round(self.width() / scale) if scale > 0 else self.width()
        logical_height = round(self.height() / scale) if scale > 0 else self.height()
        has_icon = self.icon.isVisible()
        icon_width = 40 if has_icon and not self.compact else (30 if has_icon else 0)
        text_x = icon_width + (8 if has_icon else 0)
        toggle_width = 54
        alternate_width = 132
        reserved = 0 if self._toggle_hidden else toggle_width + 10
        if self._alternate_control is not None and not self._alternate_control.isHidden():
            reserved += alternate_width + 10
        text_width = max(40, logical_width - text_x - max(64, reserved))
        self.icon.setGeometry(scaled_rect(scale, 0, 3, icon_width, max(26, logical_height - 6)))
        if self.description.isVisible() and self.description.text().strip():
            self.title.setGeometry(scaled_rect(scale, text_x, 0, text_width, 21))
            self.description.setGeometry(
                scaled_rect(scale, text_x, 21, text_width, max(20, logical_height - 21))
            )
        else:
            self.title.setGeometry(
                scaled_rect(scale, text_x, max(0, (logical_height - 22) // 2), text_width, 22)
            )
            self.description.hide()
        self.toggle.setGeometry(
            scaled_rect(scale, max(0, logical_width - toggle_width), max(0, (logical_height - 28) // 2), 54, 28)
        )
        if self._alternate_control is not None:
            reserved = 0 if self._toggle_hidden else toggle_width + 8
            self._alternate_control.setGeometry(
                scaled_rect(
                    scale,
                    max(text_x + 160, logical_width - reserved - alternate_width),
                    max(0, (logical_height - 28) // 2),
                    alternate_width,
                    28,
                )
            )


class MinimalActionRow(QWidget):
    """Maintenance action row with a concise explanation and explicit button."""

    def __init__(
        self,
        title: str,
        description: str,
        button_text: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.title = QLabel(title, self)
        self.title.setObjectName("MinimalPreferenceTitle")
        self.description = QLabel(description, self)
        self.description.setObjectName("MinimalPreferenceDescription")
        self.description.setWordWrap(True)
        self.button = QPushButton(button_text, self)
        self.button.setObjectName("PreferencesMaintenanceButton")

    def set_visual_scale(self, scale: float) -> None:
        logical_width = round(self.width() / scale) if scale > 0 else self.width()
        logical_height = round(self.height() / scale) if scale > 0 else self.height()
        self.title.setGeometry(scaled_rect(scale, 0, 4, max(60, logical_width - 145), 22))
        self.description.setGeometry(
            scaled_rect(scale, 0, 27, max(60, logical_width - 145), max(24, logical_height - 28))
        )
        self.button.setGeometry(
            scaled_rect(scale, max(0, logical_width - 132), max(0, (logical_height - 32) // 2), 132, 32)
        )


class PreferenceSubsectionHeading(QWidget):
    """Compact title and ornament used inside a Preferences destination."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._visual_scale = 1.0
        self.label = QLabel(text, self)
        self.label.setObjectName("PreferencesSubsectionTitle")

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = max(0.5, float(scale))
        logical_width = round(self.width() / scale) if scale > 0 else self.width()
        self.label.setGeometry(scaled_rect(scale, 0, 0, logical_width, 17))
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        scale = self._visual_scale
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        y = self.height() - max(3, round(4 * scale))
        color = QColor("#B56C66")
        painter.setPen(QPen(color, 1.0))
        line_end = min(self.width() - 2, max(72, round(self.width() * 0.36)))
        diamond_x = min(line_end - 18, max(34, round(line_end * 0.55)))
        painter.drawLine(0, y, diamond_x - 7, y)
        painter.drawLine(diamond_x + 7, y, line_end, y)
        diamond = QPainterPath()
        diamond.moveTo(diamond_x, y - 5)
        diamond.lineTo(diamond_x + 5, y)
        diamond.lineTo(diamond_x, y + 5)
        diamond.lineTo(diamond_x - 5, y)
        diamond.closeSubpath()
        painter.drawPath(diamond)


def _history_media_detail(record: dict) -> str:
    requested = record.get("requested_output")
    if not isinstance(requested, dict):
        requested = record.get("output_contract") if isinstance(record.get("output_contract"), dict) else {}
    produced = record.get("produced_output") if isinstance(record.get("produced_output"), dict) else {}

    requested_type = str(requested.get("media_type") or requested.get("mode") or record.get("mode") or "media").title()
    quality = str(requested.get("quality") or record.get("quality") or "").strip()
    lines = [f"Requested: {requested_type}" + (f" ({quality})" if quality else "")]

    if produced:
        produced_type = str(produced.get("media_type") or "unknown").title()
        details: list[str] = [produced_type]
        extension = str(produced.get("extension") or "").strip().upper()
        container = str(produced.get("container") or "").strip().upper()
        if extension:
            details.append(extension)
        elif container:
            details.append(container)
        width = produced.get("width")
        height = produced.get("height")
        if width and height:
            details.append(f"{width}x{height}")
        video_codecs = [str(value).upper() for value in produced.get("video_codecs", []) if str(value).strip()]
        audio_codecs = [str(value).upper() for value in produced.get("audio_codecs", []) if str(value).strip()]
        codecs = video_codecs + audio_codecs
        if codecs:
            details.append("/".join(codecs))
        lines.append("Produced: " + ", ".join(details))
    elif record.get("_history_status") == "completed":
        lines.append("Produced: verification details were not recorded by this older build.")

    if bool(record.get("live_stopped")):
        if record.get("_history_status") == "completed" and bool(record.get("output_verified")):
            lines.append("Live recording was stopped by the user, finalized, verified, and preserved.")
        else:
            lines.append("A graceful live-recording stop was requested before this result.")
    error = str(record.get("error") or "").strip()
    if error:
        lines.append(f"Result: {error}")
    return "\n".join(lines)


class HistoryTableRow(QWidget):
    """One compact, functional row in the redesigned Downloads history table."""

    def __init__(
        self,
        record: dict,
        quick_callback: Callable[[dict], None],
        custom_callback: Callable[[dict], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.record = dict(record)
        self.setObjectName("HistoryTableRow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.date_label = QLabel(self._date_text(), self)
        self.date_label.setObjectName("HistoryTableCell")
        self.type_label = QLabel(str(self.record.get("mode", "")).title() or "Media", self)
        self.type_label.setObjectName("HistoryTableCell")
        self.url_label = CopyUrlLabel(str(self.record.get("url", "")), self)
        self.url_label.setObjectName("HistoryTableUrl")
        self.status_label = QLabel(self._status_text(), self)
        self.status_label.setObjectName("HistoryStatus")
        self.status_label.setProperty("status", self.status_id())
        self.size_label = QLabel(self._size_text(), self)
        self.size_label.setObjectName("HistoryTableCell")
        detail = _history_media_detail(self.record)
        self.type_label.setToolTip(detail)
        self.status_label.setToolTip(detail)
        self.size_label.setToolTip(detail)

        self.copy_button = QPushButton("⧉", self)
        self.copy_button.setObjectName("HistoryActionButton")
        self.copy_button.setToolTip("Copy URL")
        self.copy_button.clicked.connect(self._copy_url)

        self.retry_button = QPushButton("↻", self)
        self.retry_button.setObjectName("HistoryActionButton")
        self.retry_button.setToolTip("Quick redownload")
        self.retry_button.clicked.connect(
            lambda _checked=False: quick_callback(dict(self.record))
        )
        self.retry_button.setVisible(self.status_id() == "completed")

        self.more_button = QPushButton("•••", self)
        self.more_button.setObjectName("HistoryActionButton")
        self.more_button.setToolTip("Custom redownload")
        self.more_button.clicked.connect(
            lambda _checked=False: custom_callback(dict(self.record))
        )

    def status_id(self) -> str:
        value = str(self.record.get("_history_status", "completed")).lower()
        return value if value in {"completed", "failed", "cancelled"} else "completed"

    def _status_text(self) -> str:
        if self.status_id() == "completed" and bool(self.record.get("output_verified")):
            return "✓  Verified"
        return {
            "completed": "✓  Successful",
            "failed": "×  Failed",
            "cancelled": "−  Cancelled",
        }[self.status_id()]

    def _date_text(self) -> str:
        raw = (
            self.record.get("completed_at")
            or self.record.get("failed_at")
            or self.record.get("cancelled_at")
            or self.record.get("timestamp")
            or self.record.get("date")
        )
        if not raw:
            return "Unknown"
        try:
            stamp = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            if stamp.tzinfo is not None:
                stamp = stamp.astimezone()
            return stamp.strftime("%b %-d, %Y  %-I:%M %p")
        except (ValueError, OSError):
            try:
                return stamp.strftime("%b %d, %Y  %I:%M %p").replace(" 0", " ")
            except Exception:
                return str(raw)

    def _size_text(self) -> str:
        produced = self.record.get("produced_output")
        size = produced.get("size_bytes") if isinstance(produced, dict) else None
        if not isinstance(size, int) or size < 0:
            output = str(self.record.get("output_path", "") or "").strip()
            if not output:
                return "—"
            try:
                size = Path(output).stat().st_size
            except OSError:
                return "—"
        amount = float(size)
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if amount < 1024 or unit == "TB":
                return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
            amount /= 1024
        return "—"

    def _copy_url(self) -> None:
        url = str(self.record.get("url", ""))
        if url:
            QApplication.clipboard().setText(url)

    def set_visual_scale(self, scale: float, extra_width: int = 0) -> None:
        # extra_width is how much wider than its 526-pixel design the table
        # is. The URL column takes all of it.
        extra = max(0, int(extra_width))
        self.date_label.setGeometry(scaled_rect(scale, 8, 0, 94, 29))
        self.type_label.setGeometry(scaled_rect(scale, 105, 0, 55, 29))
        self.url_label.set_base_geometry(scaled_rect(scale, 162, 0, 168 + extra, 29))
        self.status_label.setGeometry(scaled_rect(scale, 332 + extra, 0, 82, 29))
        self.size_label.setGeometry(scaled_rect(scale, 416 + extra, 0, 52, 29))
        self.copy_button.setGeometry(scaled_rect(scale, 470 + extra, 3, 20, 23))
        self.retry_button.setGeometry(scaled_rect(scale, 491 + extra, 3, 20, 23))
        self.more_button.setGeometry(scaled_rect(scale, 512 + extra, 3, 22, 23))


class PreferencesPage(ScrollSidebarPage):
    """Unified Preferences hub matching the approved Ghostblood layout."""

    SECTION_IDS = ("general", "downloads", "maintenance", "info")
    tool_status_requested = Signal()
    app_update_check_requested = Signal()
    app_update_install_requested = Signal()
    CONTENT_WIDTH = 706
    SIDEBAR_WIDTH = 0
    BODY_HEIGHT = 384

    def __init__(
        self,
        settings,
        history_action: Callable[[str], None],
        history_file: Path | None = None,
        quick_redownload_callback: Callable[[dict], None] | None = None,
        custom_redownload_callback: Callable[[dict], None] | None = None,
        cache_status_callback: Callable[[], tuple[int, int]] | None = None,
        motion_callback: Callable[[bool], None] | None = None,
        close_callback: Callable[[], None] | None = None,
        sign_ins_callback: Callable[[], list[str]] | None = None,
    ) -> None:
        super().__init__(with_sidebar=False)
        self.setProperty("preferencesPage", True)
        self.bottom_version.setParent(self)
        self.show_footer = False
        self.bottom_version.hide()
        self.settings = settings
        self.history_action = history_action
        self.history_file = history_file
        self.quick_redownload_callback = quick_redownload_callback or (lambda _record: None)
        self.custom_redownload_callback = custom_redownload_callback or (lambda _record: None)
        self.cache_status_callback = cache_status_callback or (lambda: (0, 0))
        self.motion_callback = motion_callback or (lambda _enabled: None)
        self.sign_ins_callback = sign_ins_callback or (lambda: [])
        self._unlock_mask = 0
        self._functional_secret_bits: tuple[int, ...] = (MUSIC_UNLOCK_BIT,)
        self._invalid_url_active = False
        self.active_section = "general"
        self.active_guide_info_panel = "whats_new"
        self.active_history_filter = "all"
        self.history_cards: list[QWidget] = []

        self._syncing_preferences = False
        self._settings_snapshot: dict[str, object] | None = None
        self.close_callback = close_callback or (lambda: None)

        # The parchment, side menu and Restore Defaults stay fixed on the page;
        # only the section content inside the scroll area moves.
        self.preferences_surface = PreferencesBackdrop(self)
        self.preferences_surface.setObjectName("PreferencesSurface")

        self.sidebar_title = QLabel("", self.preferences_surface)
        self.sidebar_title.hide()
        self.section_title = QLabel("", self.preferences_surface)
        self.section_title.hide()

        self.section_buttons: dict[str, PreferencesSidebarButton] = {}
        for section_id, label in (
            ("general", "General"),
            ("downloads", "Downloads"),
            ("maintenance", "Maintenance"),
        ):
            button = PreferencesSidebarButton(label, section_id, self.preferences_surface)
            button.clicked.connect(
                lambda _checked=False, current=section_id: self.show_section(current)
            )
            self.section_buttons[section_id] = button

        self.restore_defaults_button = QPushButton("Restore Defaults", self.preferences_surface)
        self.restore_defaults_button.setObjectName("PreferencesRestoreButton")
        self.restore_defaults_button.clicked.connect(self._restore_defaults)

        # GENERAL
        self.general_container = QWidget(self.content)
        self.general_container.setObjectName("PreferencesSectionSurface")

        # General has no section headings: groups are separated by a line.
        self.general_group_lines: list[QFrame] = []
        self.general_row_lines: list[QFrame] = []

        self.background_motion_row = MinimalPreferenceRow(
            "Background Motion",
            "",
            self.general_container,
        )
        self.background_motion_label = self.background_motion_row.title
        self.background_motion_toggle = self.background_motion_row.toggle
        self.background_motion_toggle.setChecked(
            self.settings.value("appearance/background_motion", True, type=bool)
        )
        self.background_motion_toggle.toggled.connect(self._background_motion_toggled)
        self.preferences_surface.set_motion_enabled(
            self.background_motion_toggle.isChecked()
        )

        self.folder_behavior = MinimalPreferenceRow(
            "Default Download Folder",
            "",
            self.general_container,
        )
        self.default_folder_button = QPushButton("Choose Folder", self.folder_behavior)
        self.default_folder_button.setObjectName("PreferenceDefaultFolderControl")
        self.default_folder_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.default_folder_button.clicked.connect(self._show_preference_folder_picker)
        self.folder_behavior.set_alternate_control(self.default_folder_button, always_visible=True)

        self.quality_behavior = MinimalPreferenceRow(
            "Download Quality",
            "",
            self.general_container,
        )
        self.default_quality_combo = QComboBox(self.quality_behavior)
        self.default_quality_combo.setObjectName("PreferenceDefaultQualityControl")
        self.default_quality_combo.addItems(list(DOWNLOAD_QUALITY_CHOICES))
        self.default_quality_delegate = GuideTopicDelegate(self.default_quality_combo)
        self.default_quality_combo.setItemDelegate(self.default_quality_delegate)
        self.default_quality_combo.view().setMouseTracking(True)
        self._set_quality_combo_from_settings()
        self.default_quality_combo.currentTextChanged.connect(
            self._download_quality_changed
        )
        self.quality_behavior.set_alternate_control(
            self.default_quality_combo, always_visible=True
        )

        # Directly under Download Quality, so the two download-shaping controls
        # sit together. No description (General has none).
        self.audio_format_row = MinimalPreferenceRow(
            "Audio Format",
            "",
            self.general_container,
        )
        self.audio_format_combo = QComboBox(self.audio_format_row)
        self.audio_format_combo.setObjectName("PreferenceAudioFormatControl")
        for key in AUDIO_FORMATS:
            self.audio_format_combo.addItem(AUDIO_FORMAT_LABELS[key], key)
        self.audio_format_delegate = GuideTopicDelegate(self.audio_format_combo)
        self.audio_format_combo.setItemDelegate(self.audio_format_delegate)
        self.audio_format_combo.view().setMouseTracking(True)
        self._set_audio_format_combo_from_settings()
        self.audio_format_combo.currentIndexChanged.connect(self._audio_format_changed)
        self.audio_format_row.set_alternate_control(self.audio_format_combo, always_visible=True)

        self.parallel_row = MinimalPreferenceRow(
            "Simultaneous Downloads",
            "",
            self.general_container,
        )
        self.parallel_combo = QComboBox(self.parallel_row)
        self.parallel_combo.setObjectName("PreferenceParallelControl")
        self.parallel_combo.addItems(["1", "2", "3"])
        self.parallel_combo.setToolTip(
            "How many queue items download at the same time. Single downloads are not affected."
        )
        self.parallel_delegate = GuideTopicDelegate(self.parallel_combo)
        self.parallel_combo.setItemDelegate(self.parallel_delegate)
        self.parallel_combo.view().setMouseTracking(True)
        self._set_parallel_combo_from_settings()
        self.parallel_combo.currentTextChanged.connect(self._parallel_count_changed)
        self.parallel_row.set_alternate_control(self.parallel_combo, always_visible=True)

        self.validate_downloads_row = MinimalPreferenceRow(
            "Validate Downloads",
            "",
            self.general_container,
        )
        self.validate_downloads_toggle = self.validate_downloads_row.toggle
        self.validate_downloads_toggle.setChecked(
            self.settings.value("downloads/validate_completed", True, type=bool)
        )
        self.validate_downloads_toggle.toggled.connect(self._validate_downloads_toggled)

        self.start_minimized_row = MinimalPreferenceRow(
            "Start in Minimized Mode",
            "",
            self.general_container,
        )
        self.start_minimized_toggle = self.start_minimized_row.toggle
        self.start_minimized_toggle.setChecked(
            self.settings.value("startup/start_minimized", False, type=bool)
        )
        self.start_minimized_toggle.toggled.connect(self._start_minimized_toggled)

        # Plan 4.7 / GB-028: opt-in, off by default. Takes effect the next time
        # no task is running.
        self.strict_coordination_row = MinimalPreferenceRow(
            "Stricter Task Coordination (Experimental)",
            "",
            self.general_container,
        )
        self.strict_coordination_toggle = self.strict_coordination_row.toggle
        self.strict_coordination_row.setToolTip(
            "Stops conflicting tasks from overlapping; some actions may wait or refuse to start. "
            "A change takes effect the next time no task is running."
        )
        self.strict_coordination_toggle.setChecked(
            self.settings.value("advanced/strict_coordination", False, type=bool)
        )
        self.strict_coordination_toggle.toggled.connect(self._strict_coordination_toggled)

        self.check_updates_row = MinimalPreferenceRow(
            "Update on Startup",
            "",
            self.general_container,
        )
        self.check_updates_toggle = self.check_updates_row.toggle
        self.check_updates_toggle.setChecked(
            self.settings.value(UPDATE_ON_STARTUP_KEY, True, type=bool)
        )
        self.check_updates_toggle.toggled.connect(
            lambda checked: self._set_bool_setting(UPDATE_ON_STARTUP_KEY, checked)
        )
        # Check for Updates: checks now, downloads a newer version, then offers
        # Restart to Update.
        self.check_updates_button = QPushButton("Check for Updates", self.check_updates_row)
        self.check_updates_button.setObjectName("PreferenceDefaultFolderControl")
        self.check_updates_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check_updates_button.clicked.connect(self._check_updates_clicked)
        self.check_updates_row.set_alternate_control(self.check_updates_button, beside_switch=True)
        self._app_update_state = "idle"
        self._app_update_reset_timer = QTimer(self)
        self._app_update_reset_timer.setSingleShot(True)
        self._app_update_reset_timer.timeout.connect(lambda: self.set_app_update_state("idle"))

        self.preference_folder_picker = FolderPickerExtender(self)
        self.preference_folder_picker.folder_confirmed.connect(
            self._preference_folder_confirmed
        )
        self.preference_folder_picker.cancelled.connect(
            self._hide_preference_folder_picker
        )
        self.preference_folder_picker.hide()
        self._preference_folder_picker_animation: QPropertyAnimation | None = None
        self._sync_default_folder_button()

        self.default_folder_button.show()


        # Behavior controls are merged into General. The compatibility
        # container remains hidden so older integrations do not crash.
        self.behavior_container = QWidget(self.content)
        self.behavior_container.setObjectName("PreferencesSectionSurface")
        self.behavior_container.hide()

        self.acceleration_behavior = MinimalPreferenceRow(
            "Accelerate Compatible Downloads",
            "",
            self.general_container,
        )
        # One dropdown instead of a switch plus a hidden level (decided 25 Dec).
        self.acceleration_combo = QComboBox(self.acceleration_behavior)
        self.acceleration_combo.setObjectName("PreferenceAccelerationControl")
        self.acceleration_combo.addItems(list(ACCELERATION_CHOICES))
        self.acceleration_combo.setToolTip(
            "How many pieces of a download are fetched at once. Off fetches one at a time."
        )
        self.acceleration_delegate = GuideTopicDelegate(self.acceleration_combo)
        self.acceleration_combo.setItemDelegate(self.acceleration_delegate)
        self.acceleration_combo.view().setMouseTracking(True)
        self._set_acceleration_combo_from_settings()
        self.acceleration_combo.currentTextChanged.connect(self._acceleration_level_changed)
        self.acceleration_behavior.set_alternate_control(self.acceleration_combo, always_visible=True)

        self.general_rows = (
            self.background_motion_row,
            self.folder_behavior,
            self.quality_behavior,
            self.audio_format_row,
            self.acceleration_behavior,
            self.parallel_row,
            self.start_minimized_row,
            self.check_updates_row,
            self.validate_downloads_row,
            self.strict_coordination_row,
        )
        # MAINTENANCE
        self.maintenance_container = QWidget(self.content)
        self.maintenance_container.setObjectName("PreferencesSectionSurface")
        self.history_maintenance = MinimalActionRow(
            "Clear Download History",
            "Remove saved download records without deleting downloaded media.",
            "Clear History",
            self.maintenance_container,
        )
        self.history_maintenance.button.clicked.connect(lambda: self.history_action("clear"))
        self.cache_maintenance = MinimalActionRow(
            "Clear Temporary Files & Cache",
            "Remove disposable preview, processing, and cached data.",
            "Clear Cache",
            self.maintenance_container,
        )
        self.cache_maintenance.button.clicked.connect(self._request_cache_clear)
        # Sign-ins are memory only; this row shows which sites have one this
        # run and forgets them all at once (no confirmation, decided 25 Dec).
        self.sign_ins_maintenance = MinimalActionRow(
            "Sign-ins",
            "None this session",
            "Clear Sign-ins",
            self.maintenance_container,
        )
        self.sign_ins_maintenance.button.clicked.connect(
            lambda: self.history_action("clear_sign_ins")
        )
        self.diagnostics_maintenance = MinimalActionRow(
            "Diagnostics Bundle",
            "Save the message log, startup report and tool versions in one zip for support. No cookies or passwords are included.",
            "Create Bundle",
            self.maintenance_container,
        )
        self.diagnostics_maintenance.button.clicked.connect(
            lambda: self.history_action("diagnostics")
        )
        self.tools_heading = PreferenceSubsectionHeading("Tools", self.maintenance_container)
        self.tool_rows: dict[str, MinimalActionRow] = {}
        for key, label, importance, purpose in (
            ("yt-dlp", "yt-dlp", "Required", ""),
            ("ffmpeg", "FFmpeg", "Recommended", ""),
            ("deno", "Deno", "Recommended", ""),
            ("gallery-dl", "gallery-dl", "Optional", ""),
        ):
            row = MinimalActionRow(label, "Checking...", "Install", self.maintenance_container)
            row.button.setEnabled(False)
            row.button.clicked.connect(lambda _c=False, k=key: self._tool_button_clicked(k))
            self.tool_rows[key] = row

        # Compatibility aliases used by existing development and integration checks.
        self.interface_panel = self.general_container
        self.behavior_panel = self.behavior_container
        self.maintenance_panel = self.maintenance_container


        # DOWNLOAD HISTORY DESTINATION
        self.history_container = QWidget(self.content)
        self.history_container.setObjectName("PreferencesSectionSurface")
        self.history_heading = PreferenceSubsectionHeading(
            "Download History", self.history_container
        )

        self.history_filter_group = QButtonGroup(self)
        self.history_filter_group.setExclusive(True)
        self.history_filter_buttons: dict[str, QPushButton] = {}
        for filter_id, label in (
            ("all", "All"),
            ("completed", "Successful"),
            ("failed", "Failed"),
            ("cancelled", "Cancelled"),
        ):
            button = QPushButton(label, self.history_container)
            button.setObjectName("HistoryFilterButton")
            button.setCheckable(True)
            button.clicked.connect(
                lambda _checked=False, current=filter_id: self._set_history_status_filter(current)
            )
            self.history_filter_group.addButton(button)
            self.history_filter_buttons[filter_id] = button
        self.history_filter_buttons["all"].setChecked(True)

        self.clear_history = QPushButton("⌫  Clear History", self.history_container)
        self.clear_history.setObjectName("HistoryOutlineButton")
        self.clear_history.clicked.connect(lambda: self.history_action("clear"))
        self.export_history = QPushButton("⇧  Export History", self.history_container)
        self.export_history.setObjectName("HistoryOutlineButton")
        self.export_history.clicked.connect(lambda: self.history_action("export"))

        self.history_table = QWidget(self.history_container)
        self.history_table.setObjectName("HistoryTablePanel")
        self.history_table.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.history_header_labels: dict[str, QLabel] = {}
        for key, label in (
            ("date", "Date & Time"),
            ("type", "Type"),
            ("url", "URL"),
            ("status", "Status"),
            ("size", "Size"),
            ("actions", "Actions"),
        ):
            header = QLabel(label, self.history_table)
            header.setObjectName("HistoryTableHeader")
            self.history_header_labels[key] = header

        self.history_empty = QLabel("No download history", self.history_table)
        self.history_empty.setObjectName("HistoryEmptyLabel")
        self.history_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.history_page = 0
        self.history_page_size = 5
        self.history_first_button = QPushButton("≪", self.history_container)
        self.history_previous_button = QPushButton("‹", self.history_container)
        self.history_page_label = QLabel("1 / 1", self.history_container)
        self.history_page_label.setObjectName("HistoryPageLabel")
        self.history_page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.history_next_button = QPushButton("›", self.history_container)
        self.history_last_button = QPushButton("≫", self.history_container)
        for button in (
            self.history_first_button,
            self.history_previous_button,
            self.history_next_button,
            self.history_last_button,
        ):
            button.setObjectName("HistoryPageButton")
        self.history_first_button.clicked.connect(lambda: self._set_history_page(0))
        self.history_previous_button.clicked.connect(lambda: self._set_history_page(self.history_page - 1))
        self.history_next_button.clicked.connect(lambda: self._set_history_page(self.history_page + 1))
        self.history_last_button.clicked.connect(lambda: self._set_history_page(10**9))

        self.quick_redownload_heading = PreferenceSubsectionHeading(
            "Quick Redownload", self.history_container
        )
        self.quick_redownload_input = QLineEdit(self.history_container)
        self.quick_redownload_input.setObjectName("QuickRedownloadInput")
        self.quick_redownload_input.setPlaceholderText("Enter URL here...")
        self.quick_redownload_input.textChanged.connect(self._quick_redownload_url_changed)
        self.quick_redownload_input.returnPressed.connect(self._submit_quick_redownload_url)
        self.quick_redownload_add = QPushButton("+", self.quick_redownload_input)
        self.quick_redownload_add.setObjectName("QuickRedownloadAdd")
        self.quick_redownload_add.clicked.connect(self._submit_quick_redownload_url)
        self.quick_redownload_add.setEnabled(False)
        self.quick_redownload_or = QLabel("OR", self.history_container)
        self.quick_redownload_or.setObjectName("HistoryOrLabel")
        self.quick_redownload_or.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.custom_redownload_url_button = QPushButton(
            "⇧  Custom Redownload", self.history_container
        )
        self.custom_redownload_url_button.setObjectName("HistoryOutlineButton")
        self.custom_redownload_url_button.clicked.connect(
            self._submit_custom_redownload_url
        )

        # GUIDE DESTINATION
        #
        # Guide topics occupy the left panel. The right panel is an internal
        # information stack whose visible selectors are the Quick Links below it.
        # There are no conventional or hidden-on-screen tab buttons.
        # Guide is a fixed, no-scroll destination. Keep it outside the shared
        # Preferences QScrollArea so wheel state, scrollbar ranges, or content
        # heights from General can never move the Guide composition.
        self.info_container = QWidget(self)
        self.info_container.setObjectName("GuidePageSurface")
        self.info_container.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.guide_left_panel = OrnateGhostbloodPanel(self.info_container)
        self.guide_left_panel.setObjectName("GuideOrnatePanel")
        self.guide_heading = GuidePanelHeading("Guide", "book", self.guide_left_panel)
        self.guide_topic = QComboBox(self.guide_left_panel)
        self.guide_topic.setObjectName("GuideTopicCombo")
        self.guide_topic_delegate = GuideTopicDelegate(self.guide_topic)
        self.guide_topic.setItemDelegate(self.guide_topic_delegate)
        self.guide_topic.view().setMouseTracking(True)
        self.guide_topic.currentIndexChanged.connect(self._guide_topic_changed)
        self.guide_intro = QLabel("", self.guide_left_panel)
        self.guide_intro.setObjectName("GuideIntroduction")
        self.guide_intro.setWordWrap(True)
        self.guide_separator = QFrame(self.guide_left_panel)
        self.guide_separator.setObjectName("GuideSeparator")
        self.guide_separator.setFrameShape(QFrame.Shape.HLine)
        self.guide_steps = [GuideStepRow(self.guide_left_panel) for _ in range(4)]
        self.guide_information_panel = OrnateGhostbloodPanel(self.info_container)
        self.guide_information_panel.setObjectName("GuideOrnatePanel")
        self.guide_information_heading = GuidePanelHeading(
            "What's New", "spark", self.guide_information_panel
        )

        self.guide_whats_new_content = QWidget(self.guide_information_panel)
        self.guide_whats_new_content.setObjectName("GuideInformationContent")
        self.guide_release_timeline = GuideReleaseTimeline(self.guide_whats_new_content)
        self.guide_release_timeline.setObjectName("GuideReleaseTimeline")
        self.current_release_title = QLabel(APP_VERSION, self.guide_whats_new_content)
        self.current_release_title.setObjectName("GuideReleaseTitle")
        self.current_release_date = QLabel("August 25, 2026", self.guide_whats_new_content)
        self.current_release_date.setObjectName("GuideReleaseDate")
        self.current_release_date.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.current_release_copy = QLabel(
            "• `unseal. retrieve. preserve.` now occupies the exact Home footer location used by the version information\n"
            "• Launch flavor ellipses now animate symmetrically on both sides without shifting the centered phrase\n"
            "• The launch button now renders as native antialiased geometry instead of a quantized-alpha raster surface",
            self.guide_whats_new_content,
        )
        self.current_release_copy.setObjectName("GuideReleaseBody")
        self.current_release_copy.setWordWrap(True)
        self.guide_release_timeline.lower()

        self.guide_license_content = QWidget(self.guide_information_panel)
        self.guide_license_content.setObjectName("GuideInformationContent")
        self.license_copy = QLabel(
            "Ghostblood Reliquary license information will be displayed here before "
            "public release. Peripheral notices will cover Qt/PySide6, Mutagen, and the "
            "media profiles/runtime components installed into Ghostblood's private sandbox.\n\n"
            "The complete license texts will be stored with "
            "the release rather than fetched from the internet.",
            self.guide_license_content,
        )
        self.license_copy.setObjectName("GuideInformationBody")
        self.license_copy.setWordWrap(True)

        self.guide_support_content = QWidget(self.guide_information_panel)
        self.guide_support_content.setObjectName("GuideInformationContent")
        self.support_copy = QLabel(
            "Support tools are reserved for a future update. This panel will provide "
            "direct options to email support, file a bug report, or submit a feature "
            "request without changing the active Guide topic.",
            self.guide_support_content,
        )
        self.support_copy.setObjectName("GuideInformationBody")
        self.support_copy.setWordWrap(True)

        self.guide_information_pages = {
            "whats_new": self.guide_whats_new_content,
            "license": self.guide_license_content,
            "support": self.guide_support_content,
        }

        self.guide_quick_links_panel = OrnateGhostbloodPanel(self.info_container)
        self.guide_quick_links_panel.setObjectName("GuideOrnatePanel")
        self.guide_quick_links_heading = GuidePanelHeading(
            "Quick Links", "link", self.guide_quick_links_panel
        )
        self.guide_whats_new_link = GuideQuickLinkButton(
            "What's New", "whats_new", self.guide_quick_links_panel
        )
        self.guide_license_link = GuideQuickLinkButton(
            "License", "license", self.guide_quick_links_panel
        )
        self.guide_website_link = GuideQuickLinkButton(
            "Official Website", "website", self.guide_quick_links_panel
        )
        self.guide_support_link = GuideQuickLinkButton(
            "Support", "support", self.guide_quick_links_panel
        )
        self.guide_whats_new_link.clicked.connect(
            lambda: self.show_guide_info_panel("whats_new")
        )
        self.guide_license_link.clicked.connect(
            lambda: self.show_guide_info_panel("license")
        )
        self.guide_website_link.clicked.connect(self._open_official_website)
        self.guide_support_link.clicked.connect(
            lambda: self.show_guide_info_panel("support")
        )
        self.official_website_url = str(
            self.settings.value("links/official_website", "") or ""
        ).strip()
        self.guide_website_link.setEnabled(bool(self.official_website_url))
        if not self.official_website_url:
            self.guide_website_link.setToolTip(
                "The official website link has not been configured yet."
            )

        self._rebuild_guide_topics()
        self.show_guide_info_panel("whats_new")

        self.refresh_cache_status()
        self.refresh_sign_ins_status()
        self.show_section("general")

    def begin_edit_session(self) -> None:
        # Preferences are intentionally immediate-apply.
        self._settings_snapshot = None

    def commit_edit_session(self) -> None:
        self.settings.sync()
        self._settings_snapshot = None

    def set_unlock_mask(self, mask: int) -> None:
        """Hide behavior controls for still-secret features."""
        self._unlock_mask = int(mask)
        if hasattr(self, "guide_topic"):
            self._rebuild_guide_topics()
        self.apply_scale(self.scale_factor)

    _APP_UPDATE_LABELS = {
        "idle": "Check for Updates",
        "checking": "Checking...",
        "current": "Up to Date",
        "staged": "Restart to Update",
        "unavailable": "Not Available",
        "failed": "Check Failed",
    }

    def _check_updates_clicked(self) -> None:
        if self._app_update_state == "staged":
            self.app_update_install_requested.emit()
        elif self._app_update_state != "checking":
            self.app_update_check_requested.emit()

    def set_app_update_state(self, state: str, version: str = "") -> None:
        """Show the Check for Updates result on its button."""
        state = state if state in self._APP_UPDATE_LABELS else "failed"
        self._app_update_state = state
        self._app_update_reset_timer.stop()
        button = self.check_updates_button
        button.setText(self._APP_UPDATE_LABELS[state])
        button.setEnabled(state != "checking")
        tips = {
            "current": f"Ghostblood {version} is the newest version." if version else "",
            "staged": f"Ghostblood {version} is downloaded. Restart to install it." if version else "",
            "unavailable": "This copy of Ghostblood cannot update itself.",
            "failed": "The check did not finish. The message log has the reason.",
        }
        button.setToolTip(tips.get(state, ""))
        if state in {"current", "unavailable", "failed"}:
            self._app_update_reset_timer.start(5000)

    def _set_bool_setting(self, key: str, checked: bool) -> None:
        if self._syncing_preferences:
            return
        self.settings.setValue(key, bool(checked))
        self.settings.sync()

    def _validate_downloads_toggled(self, checked: bool) -> None:
        self._set_bool_setting("downloads/validate_completed", checked)

    def _start_minimized_toggled(self, checked: bool) -> None:
        self._set_bool_setting("startup/start_minimized", checked)

    def _strict_coordination_toggled(self, checked: bool) -> None:
        self._set_bool_setting("advanced/strict_coordination", checked)


    def _sync_controls_from_settings(self) -> None:
        self._syncing_preferences = True
        try:
            self.background_motion_toggle.setChecked(
                self.settings.value("appearance/background_motion", True, type=bool)
            )
            self.default_folder_button.show()
            self.validate_downloads_toggle.setChecked(
                self.settings.value("downloads/validate_completed", True, type=bool)
            )
            self.start_minimized_toggle.setChecked(
                self.settings.value("startup/start_minimized", False, type=bool)
            )
            self.strict_coordination_toggle.setChecked(
                self.settings.value("advanced/strict_coordination", False, type=bool)
            )
            self.check_updates_toggle.setChecked(
                self.settings.value(UPDATE_ON_STARTUP_KEY, True, type=bool)
            )
            self._set_acceleration_combo_from_settings()
            self._set_audio_format_combo_from_settings()
            self._set_parallel_combo_from_settings()
            self._set_quality_combo_from_settings()
            self.folder_behavior._sync_state_surface()
            self._sync_default_folder_button()
        finally:
            self._syncing_preferences = False

        motion_enabled = self.settings.value(
            "appearance/background_motion", True, type=bool
        )
        self.preferences_surface.set_motion_enabled(bool(motion_enabled))
        self.motion_callback(bool(motion_enabled))

    def _restore_defaults(self) -> None:
        defaults = {
            "appearance/background_motion": True,
            "downloads/ask_quality": True,
            "downloads/default_folder": "",
            "downloads/default_quality": "Highest",
            "downloads/validate_completed": True,
            "downloads/acceleration_level": DEFAULT_ACCELERATION_LEVEL,
            "downloads/audio_format": DEFAULT_AUDIO_FORMAT,
            "downloads/parallel_count": 1,
            "startup/start_minimized": False,
            UPDATE_ON_STARTUP_KEY: True,
            "advanced/strict_coordination": False,
        }
        for key, value in defaults.items():
            self.settings.setValue(key, value)
        self.settings.sync()
        self._sync_controls_from_settings()



    @staticmethod
    def _format_storage_size(byte_count: int) -> str:
        amount = float(max(0, int(byte_count)))
        units = ("B", "KB", "MB", "GB", "TB")
        for unit in units:
            if amount < 1024 or unit == units[-1]:
                if unit == "B":
                    return f"{amount:.0f} {unit}"
                return f"{amount:.1f} {unit}"
            amount /= 1024
        return f"{amount:.1f} TB"

    def refresh_cache_status(self) -> None:
        try:
            file_count, byte_count = self.cache_status_callback()
        except (OSError, TypeError, ValueError):
            file_count, byte_count = 0, 0
        file_count = max(0, int(file_count))
        byte_count = max(0, int(byte_count))
        if file_count:
            noun = "file" if file_count == 1 else "files"
            self.cache_maintenance.description.setText(
                f"{self._format_storage_size(byte_count)} across {file_count} temporary {noun}."
            )
            self.cache_maintenance.button.setEnabled(True)
        else:
            self.cache_maintenance.description.setText(
                "No Ghostblood temporary files or cached data are present."
            )
            self.cache_maintenance.button.setEnabled(False)

    @staticmethod
    def sign_ins_summary(sites: list[str]) -> str:
        if not sites:
            return "None this session"
        count = len(sites)
        shown = ", ".join(sites[:3])
        noun = "site" if count == 1 else "sites"
        more = f" and {count - 3} more" if count > 3 else ""
        return f"{count} {noun} this session: {shown}{more}"

    def refresh_sign_ins_status(self) -> None:
        try:
            sites = list(self.sign_ins_callback() or [])
        except Exception:
            sites = []
        self.sign_ins_maintenance.description.setText(self.sign_ins_summary(sites))
        self.sign_ins_maintenance.button.setEnabled(bool(sites))

    def show_sign_ins_cleared(self, downloads_running: bool = False) -> None:
        self.sign_ins_maintenance.description.setText(
            "Cleared; downloads already running keep their access until they finish."
            if downloads_running
            else "Cleared"
        )
        self.sign_ins_maintenance.button.setEnabled(False)

    def set_tool_status(self, rows: list[dict]) -> None:
        """Show which tools are installed and offer Install for the missing ones."""
        for info in rows:
            row = self.tool_rows.get(str(info.get("key")))
            if row is None:
                continue
            self.set_row_title(row.title, f"{info['label']}  \u00b7  {info['importance']}")
            if info.get("installed"):
                version = f" {info['version']}" if info.get("version") else ""
                state = f"Installed{version}."
            else:
                state = "Not installed."
            row.description.setText(f"{state} {info['purpose']}")
            if info["key"] == "yt-dlp":
                row.button.setText("Check for Update")
                row.button.setEnabled(bool(info.get("installed")))
            elif info.get("installed"):
                row.button.setText("Installed")
                row.button.setEnabled(False)
            else:
                row.button.setText("Install")
                row.button.setEnabled(True)
        self._elide_row_titles()

    def _tool_button_clicked(self, key: str) -> None:
        self.history_action("update_tools" if key == "yt-dlp" else f"install_tool:{key}")

    def _request_cache_clear(self) -> None:
        self.history_action("clear_cache")
        self.refresh_cache_status()

    def _background_motion_toggled(self, checked: bool) -> None:
        if self._syncing_preferences:
            return
        enabled = bool(checked)
        self.settings.setValue("appearance/background_motion", enabled)
        self.settings.sync()
        self.preferences_surface.set_motion_enabled(enabled)
        self.preferences_surface.repaint()
        self.motion_callback(enabled)

    def _set_parallel_combo_from_settings(self) -> None:
        try:
            count = int(self.settings.value("downloads/parallel_count", 1))
        except (TypeError, ValueError):
            count = 1
        self.parallel_combo.blockSignals(True)
        self.parallel_combo.setCurrentIndex(max(1, min(3, count)) - 1)
        self.parallel_combo.blockSignals(False)

    def _parallel_count_changed(self, value: str) -> None:
        if self._syncing_preferences:
            return
        try:
            count = max(1, min(3, int(value)))
        except ValueError:
            return
        self.settings.setValue("downloads/parallel_count", count)
        self.settings.sync()

    def _set_quality_combo_from_settings(self) -> None:
        ask = self.settings.value("downloads/ask_quality", True, type=bool)
        level = str(self.settings.value("downloads/default_quality", "Highest"))
        text = ASK_EVERY_TIME if ask else level
        index = self.default_quality_combo.findText(text)
        self.default_quality_combo.blockSignals(True)
        self.default_quality_combo.setCurrentIndex(index if index >= 0 else 0)
        self.default_quality_combo.blockSignals(False)

    def _download_quality_changed(self, value: str) -> None:
        """One dropdown: Ask every time, or always use the chosen quality."""
        if self._syncing_preferences:
            return
        value = str(value)
        if value == ASK_EVERY_TIME:
            self.settings.setValue("downloads/ask_quality", True)
        elif value in DOWNLOAD_QUALITY_CHOICES:
            self.settings.setValue("downloads/ask_quality", False)
            self.settings.setValue("downloads/default_quality", value)
        else:
            return
        self.settings.sync()

    def _default_folder_path(self) -> Path:
        stored = str(self.settings.value("downloads/default_folder", "") or "").strip()
        return Path(stored).expanduser() if stored else Path.home() / "Downloads"

    def _sync_default_folder_button(self) -> None:
        stored = str(self.settings.value("downloads/default_folder", "") or "").strip()
        path = self._default_folder_path()
        if stored:
            label = path.name or str(path)
            self.default_folder_button.setText(label if label else "Choose Folder")
        else:
            self.default_folder_button.setText("Choose Folder")
        self.default_folder_button.setToolTip(str(path))

    def _preference_folder_target_geometry(self) -> QRect:
        # The folder picker keeps its size and sits in the middle of the page.
        scale = self.scale_factor
        page_width = self._page_logical_width(scale)
        page_height = round(self.height() / scale) if scale > 0 and self.height() else self.BODY_HEIGHT
        x = 50 + max(0, (page_width - self.CONTENT_WIDTH) // 2)
        y = 26 + max(0, (page_height - self.BODY_HEIGHT) // 2)
        return scaled_rect(scale, x, y, 620, 330)

    def _preference_folder_anchor_geometry(self) -> QRect:
        origin = self.default_folder_button.mapTo(self, QPoint(0, 0))
        return QRect(origin, self.default_folder_button.size())

    def _show_preference_folder_picker(self, _checked: bool = False) -> None:
        if self._preference_folder_picker_animation is not None:
            self._preference_folder_picker_animation.stop()
            self._preference_folder_picker_animation.deleteLater()
            self._preference_folder_picker_animation = None
        self.preference_folder_picker.configure(str(self._default_folder_path()))
        self.preference_folder_picker.apply_scale(self.scale_factor)
        self._apply_small_caps(self.scale_factor)
        start = self._preference_folder_anchor_geometry()
        target = self._preference_folder_target_geometry()
        self.preference_folder_picker.setGeometry(start)
        self.preference_folder_picker.show()
        self.preference_folder_picker.raise_()
        animation = QPropertyAnimation(self.preference_folder_picker, b"geometry", self)
        animation.setDuration(300)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.setStartValue(start)
        animation.setEndValue(target)

        def finished() -> None:
            self._preference_folder_picker_animation = None
            self.preference_folder_picker.setGeometry(target)
            self.preference_folder_picker.focus_browser()

        animation.finished.connect(finished)
        self._preference_folder_picker_animation = animation
        animation.start()

    def _hide_preference_folder_picker(self) -> None:
        if not self.preference_folder_picker.isVisible():
            return
        if self._preference_folder_picker_animation is not None:
            self._preference_folder_picker_animation.stop()
            self._preference_folder_picker_animation.deleteLater()
            self._preference_folder_picker_animation = None
        start = self.preference_folder_picker.geometry()
        target = self._preference_folder_anchor_geometry()
        animation = QPropertyAnimation(self.preference_folder_picker, b"geometry", self)
        animation.setDuration(230)
        animation.setEasingCurve(QEasingCurve.Type.InCubic)
        animation.setStartValue(start)
        animation.setEndValue(target)

        def finished() -> None:
            self._preference_folder_picker_animation = None
            self.preference_folder_picker.hide()

        animation.finished.connect(finished)
        self._preference_folder_picker_animation = animation
        animation.start()

    def _preference_folder_confirmed(self, selected: str) -> None:
        path = Path(str(selected)).expanduser()
        if not path.exists() or not path.is_dir():
            return
        self.settings.setValue("downloads/default_folder", str(path))
        self.settings.sync()
        self._sync_default_folder_button()
        self._hide_preference_folder_picker()

    def _set_acceleration_combo_from_settings(self) -> None:
        level = str(self.settings.value("downloads/acceleration_level", DEFAULT_ACCELERATION_LEVEL))
        if level not in ACCELERATION_LEVELS:
            level = DEFAULT_ACCELERATION_LEVEL
        self.acceleration_combo.blockSignals(True)
        self.acceleration_combo.setCurrentText(level)
        self.acceleration_combo.blockSignals(False)

    def _acceleration_level_changed(self, value: str) -> None:
        if self._syncing_preferences or value not in ACCELERATION_LEVELS:
            return
        self.settings.setValue("downloads/acceleration_level", value)
        self.settings.sync()

    def _set_audio_format_combo_from_settings(self) -> None:
        value = normalize_audio_format(self.settings.value("downloads/audio_format", DEFAULT_AUDIO_FORMAT))
        self.audio_format_combo.blockSignals(True)
        self.audio_format_combo.setCurrentIndex(max(0, AUDIO_FORMATS.index(value)))
        self.audio_format_combo.blockSignals(False)

    def _audio_format_changed(self, _index: int) -> None:
        if self._syncing_preferences:
            return
        value = normalize_audio_format(self.audio_format_combo.currentData())
        self.settings.setValue("downloads/audio_format", value)
        self.settings.sync()


    def show_section(self, section_id: str) -> None:
        if section_id == "history":
            section_id = "downloads"
        if section_id == "behavior":
            section_id = "general"
        if section_id not in self.SECTION_IDS:
            return
        if section_id != "general" and hasattr(self, "preference_folder_picker"):
            self.preference_folder_picker.hide()

        self.active_section = section_id
        preferences_visible = section_id != "info"
        # Preferences/Downloads/Maintenance remain in the shared scroll shell.
        # Guide is a sibling fixed viewport and never participates in scrolling.
        self.scroll.setVisible(preferences_visible)
        self.preferences_surface.setVisible(preferences_visible)
        self.info_container.setVisible(section_id == "info")
        if section_id == "info":
            self.info_container.raise_()

        containers = {
            "general": self.general_container,
            "downloads": self.history_container,
            "maintenance": self.maintenance_container,
        }
        for current, container in containers.items():
            container.setVisible(preferences_visible and current == section_id)
        self.behavior_container.hide()

        if section_id == "maintenance":
            self.tool_status_requested.emit()
        if preferences_visible:
            self.preferences_surface.set_active_section(section_id)
        for current, button in self.section_buttons.items():
            button.set_selected(preferences_visible and current == section_id)

        self.restore_defaults_button.setVisible(
            section_id in {"general", "downloads", "maintenance"}
        )

        if section_id == "downloads":
            self.refresh_history()
        elif section_id == "maintenance":
            self.refresh_cache_status()
            self.refresh_sign_ins_status()

        self.scroll.verticalScrollBar().setValue(0)
        self.apply_scale(self.scale_factor)

    @staticmethod
    def _future_guide_visible(feature, unlock_mask: int) -> bool:
        """A peripheral guide topic exists only after its feature is unlocked."""
        return bool(int(unlock_mask) & feature.unlock_bit)

    def _guide_topic_entries(self) -> list[tuple[str, str]]:
        entries: list[tuple[str, str]] = [
            ("getting_started", "Getting Started"),
            ("audio", "Audio Downloads"),
            ("video", "Video Downloads"),
        ]
        entries.append(("preview", "Preview"))
        if self._unlock_mask & MUSIC_UNLOCK_BIT:
            entries.append(("media_player", "Media Player"))
        for feature in FUNCTIONS:
            if self._future_guide_visible(feature, self._unlock_mask):
                entries.append((feature.id, feature.label))
        entries.append(("troubleshooting", "Troubleshooting"))
        return entries

    def _rebuild_guide_topics(self) -> None:
        current_id = self.guide_topic.currentData()
        if not current_id:
            current_id = "getting_started"
        entries = self._guide_topic_entries()
        visible_ids = {topic_id for topic_id, _label in entries}
        if current_id not in visible_ids:
            current_id = "getting_started"
        self.guide_topic.blockSignals(True)
        self.guide_topic.clear()
        selected_index = 0
        for index, (topic_id, label) in enumerate(entries):
            self.guide_topic.addItem(label, topic_id)
            if topic_id == current_id:
                selected_index = index
        self.guide_topic.setCurrentIndex(selected_index)
        self.guide_topic.blockSignals(False)
        self._display_guide_topic(str(self.guide_topic.currentData() or "getting_started"))

    def _guide_topic_changed(self, index: int) -> None:
        if index < 0:
            return
        topic_id = str(self.guide_topic.itemData(index) or "getting_started")
        self._display_guide_topic(topic_id)

    def _guide_content(self, topic_id: str) -> dict[str, object]:
        content: dict[str, dict[str, object]] = {
            "getting_started": {
                "intro": "Welcome to Ghostblood Reliquary. This guide will help you get started with downloading and managing your media.",
                "steps": [
                    ("Add a URL", "Paste a valid URL for audio or video content into the input field on the Home tab.", "link"),
                    ("Choose Options", "Select your preferred media type, quality, and any advanced download options.", "controls"),
                    ("Download", "Press Download to add the item to the queue and begin downloading.", "download"),
                    ("Enjoy", "Find your downloads in the configured folder and manage your library with ease.", "complete"),
                ],
            },
            "audio": {
                "intro": "Audio mode retrieves the most suitable available stream and only extracts or remuxes it when the source requires processing.",
                "steps": [
                    ("Choose Audio", "Select the Audio indicator before starting the request.", "audio"),
                    ("Inspect the Source", "The enabled handlers test the unchanged URL in their configured order.", "search"),
                    ("Confirm Quality", "Choose an available audio quality when confirmation is enabled.", "controls"),
                    ("Save the Result", "Select a destination and allow shared media processing to finish.", "complete"),
                ],
            },
            "video": {
                "intro": "Video mode retrieves the closest matching video and audio streams, then combines them only when the source supplies them separately.",
                "steps": [
                    ("Choose Video", "Select the Video indicator before starting the request.", "video"),
                    ("Inspect Formats", "Ghostblood confirms that downloadable media and formats are available.", "search"),
                    ("Confirm Quality", "Choose the preferred video quality when requested.", "controls"),
                    ("Finalize", "Separate streams are merged before the completed file is delivered.", "complete"),
                ],
            },
            "preview": {
                "intro": "Preview opens the original source stream inside Ghostblood before you commit to the full download.",
                "steps": [
                    ("Open Preview", "Use the discovered Preview control after a URL has been prepared.", "preview"),
                    ("Choose a Stream", "Select an available preview quality when more than one exists.", "controls"),
                    ("Watch or Listen", "Playback remains inside the dedicated Preview page.", "video"),
                    ("Download or Close", "Continue into the download flow or return without saving media.", "complete"),
                ],
            },
            "media_player": {
                "intro": "The compact Media Player carries the Reliquary soundtrack without opening a separate extended interface.",
                "steps": [
                    ("Reveal the Player", "Use Media Player from the Home navigation menu after discovery.", "media_player"),
                    ("Play or Pause", "Select the song title area to change playback state.", "audio"),
                    ("Change Tracks", "Use the left and right controls without forcing playback to start.", "transfer"),
                    ("Hide the Bar", "Closing the visual bar does not interrupt the current track.", "complete"),
                ],
            },
            "convert": {
                "intro": "Convert is planned for changing existing local audio and video files between supported formats. It is not yet functional.",
                "steps": [
                    ("Choose Local Files", "Select one or more existing media files from the computer.", "folder"),
                    ("Choose a Format", "Select a supported output container or codec.", "controls"),
                    ("Process Safely", "Preserve source files by default while shared media tools perform the conversion.", "convert"),
                    ("Save the Result", "Choose where converted files should be written.", "complete"),
                ],
            },
            "transfer": {
                "intro": "Transfer sends files and folders to nearby devices running Ghostblood (or LocalSend) and receives from them. Receiving is off until you turn it on, and every incoming transfer waits for your Accept unless you chose to trust that device. It also browses FTP, FTPS and SFTP servers, can compare a folder with a server folder and copy what is missing or newer (nothing is ever deleted), and can send finished downloads on automatically. Show or hide the sigil rail beside the window with its edge handle or Ctrl+Shift+R.",
                "steps": [
                    ("Choose Media", "Select local files or completed Reliquary downloads.", "folder"),
                    ("Choose a Destination", "Select a configured destination or connected device.", "transfer"),
                    ("Review the Transfer", "Confirm what will move or copy before it begins.", "controls"),
                    ("Complete Safely", "Verify the destination before any optional source cleanup.", "complete"),
                ],
            },
            "search": {
                "intro": "Search is planned as a federated discovery surface for services supported by configured handlers. It is not yet functional.",
                "steps": [
                    ("Enter a Search", "Describe the media you want to discover.", "search"),
                    ("Review Sources", "Compare results returned by available search providers.", "controls"),
                    ("Choose a Result", "Send a selected result into the normal URL gauntlet.", "link"),
                    ("Download Normally", "Quality, destination, progress, and history use the standard flow.", "download"),
                ],
            },
            "troubleshooting": {
                "intro": "When something fails, isolate the stage that failed before changing settings or repeating the request.",
                "steps": [
                    ("Check the URL", "Confirm the address opens and still points to available media.", "link"),
                    ("Check the Runtime", "Verify the two private handlers and FFmpeg tools are present.", "preferences"),
                    ("Read the Message Log", "Use the detailed log to find the failing inspection or processing stage.", "troubleshooting"),
                    ("Retry Deliberately", "Change only the relevant quality, destination, or authentication detail.", "download"),
                ],
            },
        }
        return content.get(topic_id, content["getting_started"])

    def _display_guide_topic(self, topic_id: str) -> None:
        content = self._guide_content(topic_id)
        self.guide_intro.setText(str(content.get("intro", "")))
        steps = list(content.get("steps", []))
        for index, row in enumerate(self.guide_steps):
            if index < len(steps):
                title, description, kind = steps[index]
                row.set_content(index + 1, str(title), str(description), str(kind), index == len(steps) - 1)
                row.show()
            else:
                row.hide()

    def _update_guide_copy(self, topic: str) -> None:
        """Compatibility helper for development smoke tests using a label or ID."""
        requested = str(topic or "").strip()
        for index in range(self.guide_topic.count()):
            if requested in {
                str(self.guide_topic.itemData(index)),
                self.guide_topic.itemText(index),
            }:
                self.guide_topic.setCurrentIndex(index)
                return
        self._display_guide_topic(requested or "getting_started")

    def show_guide_info_panel(self, panel_id: str) -> None:
        if panel_id not in self.guide_information_pages:
            return
        self.active_guide_info_panel = panel_id
        for current, panel in self.guide_information_pages.items():
            panel.setVisible(current == panel_id)
        headings = {
            "whats_new": ("What's New", "spark"),
            "license": ("License", "license"),
            "support": ("Support", "support"),
        }
        heading, kind = headings[panel_id]
        self.guide_information_heading.set_heading(heading, kind)
        self.guide_whats_new_link.setChecked(panel_id == "whats_new")
        self.guide_license_link.setChecked(panel_id == "license")
        self.guide_support_link.setChecked(panel_id == "support")

    def _open_official_website(self) -> None:
        if not self.official_website_url:
            return
        # The website action deliberately leaves the active internal information
        # panel unchanged. It only launches the configured external address.
        QDesktopServices.openUrl(QUrl(self.official_website_url))

    def _set_history_status_filter(self, filter_id: str) -> None:
        if filter_id not in {"all", "completed", "failed", "cancelled"}:
            return
        self.active_history_filter = filter_id
        self.history_page = 0
        for current, button in self.history_filter_buttons.items():
            selected = current == filter_id
            button.setChecked(selected)
            button.setProperty("selected", selected)
            button.style().unpolish(button)
            button.style().polish(button)
        self.refresh_history()

    @staticmethod
    def _record_time(record: dict) -> datetime | None:
        raw = (
            record.get("completed_at")
            or record.get("failed_at")
            or record.get("cancelled_at")
            or record.get("downloaded_at")
            or record.get("timestamp")
            or record.get("date")
        )
        if not raw:
            return None
        try:
            value = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        except ValueError:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def history_records(self) -> list[dict]:
        if self.history_file is None:
            return []
        try:
            data = json.loads(self.history_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        if not isinstance(data, dict):
            return []

        records: list[dict] = []
        for section in ("completed", "failed", "cancelled"):
            values = data.get(section, [])
            if not isinstance(values, list):
                continue
            for value in values:
                if not isinstance(value, dict):
                    continue
                record = dict(value)
                record["_history_status"] = section
                records.append(record)

        if self.active_history_filter != "all":
            records = [
                record
                for record in records
                if record.get("_history_status") == self.active_history_filter
            ]
        records.sort(
            key=lambda record: self._record_time(record)
            or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True,
        )
        return records

    def _set_history_page(self, page: int) -> None:
        records = self.history_records()
        page_count = max(1, math.ceil(len(records) / self.history_page_size))
        self.history_page = max(0, min(int(page), page_count - 1))
        self.refresh_history()

    def _quick_redownload_url_changed(self, value: str) -> None:
        self.quick_redownload_add.setEnabled(is_probable_url(str(value).strip()))

    def _direct_url_record(self) -> dict | None:
        url = self.quick_redownload_input.text().strip()
        if not is_probable_url(url):
            return None
        return {
            "url": url,
            "mode": "audio",
            "quality": str(self.settings.value("downloads/default_quality", "Highest")),
            "destination": str(self._default_folder_path()),
            "_direct_url": True,
        }

    def _submit_quick_redownload_url(self) -> None:
        record = self._direct_url_record()
        if record is None:
            return
        self.quick_redownload_input.clear()
        self.quick_redownload_callback(record)

    def _submit_custom_redownload_url(self) -> None:
        record = self._direct_url_record()
        if record is None:
            self.quick_redownload_input.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self.custom_redownload_callback(record)

    def refresh_history(self) -> None:
        for row in self.history_cards:
            row.hide()
            row.deleteLater()
        self.history_cards.clear()

        records = self.history_records()
        page_count = max(1, math.ceil(len(records) / self.history_page_size))
        self.history_page = max(0, min(self.history_page, page_count - 1))
        start = self.history_page * self.history_page_size
        page_records = records[start : start + self.history_page_size]

        self.history_empty.setVisible(not page_records)
        for record in page_records:
            row = HistoryTableRow(
                record,
                self.quick_redownload_callback,
                self.custom_redownload_callback,
                self.history_table,
            )
            self.history_cards.append(row)
            row.show()

        self.history_page_label.setText(f"{self.history_page + 1} / {page_count}")
        self.history_first_button.setEnabled(self.history_page > 0)
        self.history_previous_button.setEnabled(self.history_page > 0)
        self.history_next_button.setEnabled(self.history_page < page_count - 1)
        self.history_last_button.setEnabled(self.history_page < page_count - 1)
        self.apply_scale(self.scale_factor)

    def configure_visual_assets(self, data_folder: Path) -> None:
        asset_root = data_folder / "preferences"
        self.preferences_surface.configure_assets(asset_root)

        sidebar_icons = asset_root / "icons" / "sidebar"
        for section_id, button in self.section_buttons.items():
            button.configure_icons(
                sidebar_icons / f"sidebar_{section_id}_active_128.png",
                sidebar_icons / f"sidebar_{section_id}_inactive_128.png",
            )

        # The approved General layout uses text-only rows.
        for row in self.general_rows:
            row.set_icon(None)
            row.description.hide()

        dark = data_folder / "ghostblood-dark-stone.png"
        red = data_folder / "ghostblood-red-stone.png"
        for panel in (
            self.guide_left_panel,
            self.guide_information_panel,
            self.guide_quick_links_panel,
        ):
            panel.set_texture(dark)
        self.preference_folder_picker.set_texture(dark, red)
        self.apply_scale(self.scale_factor)

    def _general_groups(self) -> tuple[tuple[QWidget, ...], ...]:
        """General's rows in their four groups, top to bottom."""
        return (
            (self.background_motion_row,),
            (
                self.folder_behavior,
                self.quality_behavior,
                self.audio_format_row,
                self.acceleration_behavior,
                self.parallel_row,
            ),
            (self.start_minimized_row, self.check_updates_row),
            (self.validate_downloads_row, self.strict_coordination_row),
        )

    GENERAL_ROW_HEIGHT = 30
    GENERAL_ROW_STEP = 32
    GENERAL_GROUP_GAP = 14

    def _general_content_height(self) -> int:
        groups = self._general_groups()
        rows = sum(len(group) for group in groups)
        return 4 + rows * self.GENERAL_ROW_STEP + (len(groups) - 1) * self.GENERAL_GROUP_GAP + 8

    def _line(self, pool: list[QFrame], index: int, object_name: str) -> QFrame:
        while len(pool) <= index:
            line = QFrame(self.general_container)
            line.setObjectName(object_name)
            line.setFrameShape(QFrame.Shape.NoFrame)
            line.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            line.setStyleSheet(
                "background: #C9A6A2;" if object_name == "PreferencesGroupLine"
                else "background: #D8D2CC;"
            )
            pool.append(line)
        return pool[index]

    # Settings fills the window. The section column grows with the window
    # up to a readable maximum, so a switch never ends up far from its label.
    DESIGN_COLUMN_WIDTH = 502
    MAX_COLUMN_WIDTH = 900
    COLUMN_LEFT = 180
    COLUMN_RIGHT_MARGIN = 24

    def _page_logical_width(self, scale: float | None = None) -> int:
        actual = self.scale_factor if scale is None else float(scale)
        if actual <= 0 or self.width() <= 0:
            return self.CONTENT_WIDTH
        return max(self.CONTENT_WIDTH, round(self.width() / actual))

    def _column_width(self, scale: float | None = None) -> int:
        available = self._page_logical_width(scale) - self.COLUMN_LEFT - self.COLUMN_RIGHT_MARGIN
        return max(self.DESIGN_COLUMN_WIDTH, min(self.MAX_COLUMN_WIDTH, available))

    def _layout_general(self, scale: float) -> None:
        width = self._column_width(scale)
        y = 4
        row_lines = 0
        for group_index, group in enumerate(self._general_groups()):
            if group_index:
                line = self._line(self.general_group_lines, group_index - 1, "PreferencesGroupLine")
                line.setGeometry(scaled_rect(scale, 0, y + self.GENERAL_GROUP_GAP // 2 - 3, width, 1))
                line.show()
                y += self.GENERAL_GROUP_GAP
            for row_index, row in enumerate(group):
                row.setGeometry(scaled_rect(scale, 0, y, width, self.GENERAL_ROW_HEIGHT))
                row.show()
                if row_index < len(group) - 1:
                    line = self._line(self.general_row_lines, row_lines, "PreferencesRowLine")
                    line.setGeometry(scaled_rect(scale, 0, y + self.GENERAL_ROW_HEIGHT + 1, width, 1))
                    line.show()
                    row_lines += 1
                y += self.GENERAL_ROW_STEP
        for line in self.general_row_lines[row_lines:]:
            line.hide()

    def apply_scale(self, scale: float) -> None:
        general_content_height = 12 + self._general_content_height() + 12
        content_heights = {
            "general": general_content_height,
            "downloads": self.BODY_HEIGHT,
            "maintenance": 660,
            "info": self.BODY_HEIGHT,
        }
        content_height = content_heights[self.active_section]
        viewport_height = max(
            self.BODY_HEIGHT,
            round(self.height() / scale) if scale > 0 and self.height() else self.BODY_HEIGHT,
        )
        self.apply_shell_scale(scale, content_height, body_height=viewport_height)

        # Fixed: parchment, side menu and Restore Defaults fill the page.
        # Scrolling: only the section content, to the right of the menu.
        page_width = self._page_logical_width(scale)
        column_width = self._column_width(scale)
        extra_width = column_width - self.DESIGN_COLUMN_WIDTH
        scroll_width = page_width - SCROLL_LEFT
        self.preferences_surface.setGeometry(
            scaled_rect(scale, 0, 0, page_width, viewport_height)
        )
        self.preferences_surface.lower()
        self.scroll.setGeometry(scaled_rect(scale, SCROLL_LEFT, 0, scroll_width, viewport_height))
        self.content.resize(
            round(scroll_width * scale),
            round(max(viewport_height, content_height) * scale),
        )
        self.scroll.raise_()
        # Guide keeps its two-panel design and sits in the middle of the page.
        guide_x = max(0, (page_width - self.CONTENT_WIDTH) // 2)
        guide_y = max(0, (viewport_height - self.BODY_HEIGHT) // 2)
        self.info_container.setGeometry(
            scaled_rect(scale, guide_x, guide_y, self.CONTENT_WIDTH, self.BODY_HEIGHT)
        )
        self.general_container.setGeometry(
            scaled_rect(
                scale, self.COLUMN_LEFT - SCROLL_LEFT, 12, column_width, self._general_content_height()
            )
        )
        self.maintenance_container.setGeometry(
            scaled_rect(scale, self.COLUMN_LEFT - SCROLL_LEFT, 18, column_width, 620)
        )
        self.behavior_container.hide()
        self.history_container.setGeometry(
            scaled_rect(scale, 170 - SCROLL_LEFT, 13, 526 + extra_width, 342)
        )

        self.scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            if self.active_section == "info"
            else (
                Qt.ScrollBarPolicy.ScrollBarAsNeeded
                if content_height > viewport_height
                else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
        )
        if self.active_section == "info":
            # Guide has one fixed viewport matching the standard Reliquary body.
            # Its parent is the page itself, not the scrolling content widget.
            self.info_container.setGeometry(
                scaled_rect(scale, guide_x, guide_y, self.CONTENT_WIDTH, self.BODY_HEIGHT)
            )
            self.info_container.raise_()
        self.bottom_version.hide()
        self.sidebar_title.hide()
        self.section_title.hide()

        # Minimal three-item sidebar.
        for index, section_id in enumerate(("general", "downloads", "maintenance")):
            button = self.section_buttons[section_id]
            button.setGeometry(scaled_rect(scale, 15, 45 + index * 45, 132, 36))
            button.setIconSize(QSize(round(26 * scale), round(26 * scale)))

        footer_y = viewport_height - 37
        self.restore_defaults_button.setGeometry(scaled_rect(scale, 22, footer_y, 118, 28))

        # General: four groups, no headings, no descriptions.
        self._layout_general(scale)
        for row in self.general_rows:
            row.description.hide()
            row.set_visual_scale(scale)
        if isinstance(self.default_quality_combo.itemDelegate(), GuideTopicDelegate):
            self.default_quality_combo.itemDelegate().set_visual_scale(scale)
        self.parallel_delegate.set_visual_scale(scale)
        self.audio_format_delegate.set_visual_scale(scale)
        self.acceleration_delegate.set_visual_scale(scale)

        # Maintenance actions.
        self.history_maintenance.setGeometry(scaled_rect(scale, 0, 12, column_width, 70))
        self.cache_maintenance.setGeometry(scaled_rect(scale, 0, 91, column_width, 70))
        self.sign_ins_maintenance.setGeometry(scaled_rect(scale, 0, 170, column_width, 70))
        self.diagnostics_maintenance.setGeometry(scaled_rect(scale, 0, 249, column_width, 70))
        self.tools_heading.setGeometry(scaled_rect(scale, 0, 333, 150, 20))
        self.tools_heading.set_visual_scale(scale)
        for index, row in enumerate(self.tool_rows.values()):
            row.setGeometry(scaled_rect(scale, 0, 359 + index * 66, column_width, 62))
            row.set_visual_scale(scale)
        self.history_maintenance.set_visual_scale(scale)
        self.cache_maintenance.set_visual_scale(scale)
        self.sign_ins_maintenance.set_visual_scale(scale)
        self.diagnostics_maintenance.set_visual_scale(scale)

        # Downloads history toolbar.
        self.history_heading.setGeometry(scaled_rect(scale, 2, 0, 190, 22))
        self.history_heading.set_visual_scale(scale)
        filter_widths = (43, 78, 55, 72)
        filter_x = 2
        for (filter_id, _), width in zip(
            (("all", "All"), ("completed", "Successful"), ("failed", "Failed"), ("cancelled", "Cancelled")),
            filter_widths,
        ):
            self.history_filter_buttons[filter_id].setGeometry(
                scaled_rect(scale, filter_x, 28, width, 27)
            )
            filter_x += width
        self.clear_history.setGeometry(scaled_rect(scale, 329 + extra_width, 28, 92, 27))
        self.export_history.setGeometry(scaled_rect(scale, 428 + extra_width, 28, 96, 27))

        self.history_table.setGeometry(scaled_rect(scale, 0, 65, 526 + extra_width, 178))
        header_geometry = {
            "date": (8, 0, 94, 24),
            "type": (105, 0, 55, 24),
            "url": (162, 0, 168 + extra_width, 24),
            "status": (332 + extra_width, 0, 82, 24),
            "size": (416 + extra_width, 0, 52, 24),
            "actions": (470 + extra_width, 0, 56, 24),
        }
        for key, geometry in header_geometry.items():
            self.history_header_labels[key].setGeometry(scaled_rect(scale, *geometry))
        self.history_empty.setGeometry(scaled_rect(scale, 0, 24, 526 + extra_width, 145))
        for index, row in enumerate(self.history_cards):
            row.setGeometry(scaled_rect(scale, 0, 24 + index * 29, 526 + extra_width, 29))
            row.set_visual_scale(scale, extra_width)

        # The pager stays centred under the table.
        pager_x = extra_width // 2
        self.history_first_button.setGeometry(scaled_rect(scale, 205 + pager_x, 247, 28, 24))
        self.history_previous_button.setGeometry(scaled_rect(scale, 235 + pager_x, 247, 28, 24))
        self.history_page_label.setGeometry(scaled_rect(scale, 265 + pager_x, 247, 58, 24))
        self.history_next_button.setGeometry(scaled_rect(scale, 325 + pager_x, 247, 28, 24))
        self.history_last_button.setGeometry(scaled_rect(scale, 355 + pager_x, 247, 28, 24))

        self.quick_redownload_heading.setGeometry(scaled_rect(scale, 2, 275, 190, 22))
        self.quick_redownload_heading.set_visual_scale(scale)
        self.quick_redownload_input.setGeometry(scaled_rect(scale, 0, 300, 300, 30))
        self.quick_redownload_add.setGeometry(scaled_rect(scale, 266, 2, 30, 26))
        self.quick_redownload_or.setGeometry(scaled_rect(scale, 306, 300, 44, 30))
        self.custom_redownload_url_button.setGeometry(scaled_rect(scale, 356, 300, 168, 30))

        # Guide destination remains its existing independent interface.
        self.guide_left_panel.setGeometry(scaled_rect(scale, 10, 8, 334, 368))
        self.guide_heading.setGeometry(scaled_rect(scale, 12, 7, 310, 28))
        self.guide_heading.set_visual_scale(scale)
        self.guide_topic.setGeometry(scaled_rect(scale, 28, 40, 278, 34))
        self.guide_topic_delegate.set_visual_scale(scale)
        self.guide_intro.setGeometry(scaled_rect(scale, 28, 82, 278, 48))
        self.guide_separator.setGeometry(scaled_rect(scale, 28, 138, 278, 1))
        for index, row in enumerate(self.guide_steps):
            row.setGeometry(scaled_rect(scale, 28, 148 + index * 52, 278, 50))
            row.set_visual_scale(scale)

        self.guide_information_panel.setGeometry(scaled_rect(scale, 354, 8, 342, 248))
        self.guide_information_heading.setGeometry(scaled_rect(scale, 12, 7, 318, 28))
        self.guide_information_heading.set_visual_scale(scale)
        for panel in self.guide_information_pages.values():
            panel.setGeometry(scaled_rect(scale, 12, 41, 318, 196))
        self.guide_release_timeline.setGeometry(scaled_rect(scale, 0, 0, 318, 196))
        self.guide_release_timeline.set_visual_scale(scale)
        self.guide_release_timeline.lower()
        self.current_release_title.setGeometry(scaled_rect(scale, 28, 12, 170, 22))
        self.current_release_date.setGeometry(scaled_rect(scale, 202, 12, 100, 22))
        self.current_release_copy.setGeometry(scaled_rect(scale, 30, 42, 270, 140))
        self.license_copy.setGeometry(scaled_rect(scale, 18, 12, 282, 168))
        self.support_copy.setGeometry(scaled_rect(scale, 18, 12, 282, 168))
        self.guide_quick_links_panel.setGeometry(scaled_rect(scale, 354, 264, 342, 112))
        self.guide_quick_links_heading.setGeometry(scaled_rect(scale, 12, 6, 318, 26))
        self.guide_quick_links_heading.set_visual_scale(scale)
        for index, button in enumerate(
            (
                self.guide_whats_new_link,
                self.guide_license_link,
                self.guide_website_link,
                self.guide_support_link,
            )
        ):
            button.setGeometry(scaled_rect(scale, 17 + index * 79, 43, 72, 54))
            button.set_visual_scale(scale)

        self._apply_small_caps(scale)
        self._elide_row_titles()
        if self.preference_folder_picker.isVisible():
            self.preference_folder_picker.apply_scale(scale)
            self.preference_folder_picker.setGeometry(
                self._preference_folder_target_geometry()
            )
            self.preference_folder_picker.raise_()

    def _titled_rows(self) -> list[QWidget]:
        rows: list[QWidget] = list(self.general_rows)
        rows += [
            self.history_maintenance, self.cache_maintenance,
            self.sign_ins_maintenance, self.diagnostics_maintenance,
        ]
        rows += list(self.tool_rows.values())
        return rows

    @staticmethod
    def set_row_title(label: QLabel, text: str) -> None:
        """Set a row title's full text; the layout pass shortens it if needed."""
        label.setProperty("fullText", str(text))
        label.setText(str(text))

    def _elide_row_titles(self) -> None:
        """A title too long for its row ends in an ellipsis and shows in full on hover."""
        for row in self._titled_rows():
            label = getattr(row, "title", None)
            if not isinstance(label, QLabel):
                continue
            full = label.property("fullText")
            if not isinstance(full, str) or not full:
                full = label.text()
                label.setProperty("fullText", full)
            label.ensurePolished()
            available = max(0, label.width() - 2)
            shown = QFontMetrics(label.font()).elidedText(full, Qt.TextElideMode.ElideRight, available)
            label.setText(shown)
            label.setToolTip(full if shown != full else "")

    def _apply_small_caps(self, scale: float) -> None:
        """Keep every Preferences surface in the same restrained small-caps voice."""
        for widget in self.findChildren(QWidget):
            if not isinstance(widget, (QLabel, QPushButton, QComboBox, QRadioButton, QCheckBox)):
                continue
            font = widget.font()
            font.setFamily("Georgia")
            font.setCapitalization(QFont.Capitalization.SmallCaps)
            font.setLetterSpacing(
                QFont.SpacingType.AbsoluteSpacing,
                max(0.2, 0.35 * float(scale)),
            )
            widget.setFont(font)
