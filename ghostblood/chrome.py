from __future__ import annotations

import math
from pathlib import Path
from time import monotonic

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRect, QRectF, QTimer, Qt
from PySide6.QtGui import (
    QAction, QBrush, QColor, QFont, QLinearGradient, QMouseEvent, QPainter,
    QPainterPath, QPalette, QPen, QPixmap, QRadialGradient
)
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from .config import APP_NAME, WINDOW
from .unlocks import MUSIC_UNLOCK_BIT

class TintedIconLabel(QWidget):
    def __init__(self, mask_path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("AppIcon")
        self._mask = QPixmap(str(mask_path))

    def paintEvent(self, _event) -> None:
        if self._mask.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        scaled = self._mask.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        x = (self.width() - scaled.width()) // 2
        y = (self.height() - scaled.height()) // 2
        tinted = QPixmap(scaled.size())
        tinted.fill(Qt.GlobalColor.transparent)
        tint_painter = QPainter(tinted)
        tint_painter.drawPixmap(0, 0, scaled)
        tint_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        tint_painter.fillRect(tinted.rect(), self.palette().color(QPalette.ColorRole.Highlight))
        tint_painter.end()
        painter.drawPixmap(x, y, tinted)


def _fills_screen(window) -> bool:
    """Maximized, or the full-screen state Windows reports for it."""
    if hasattr(window, "fills_screen"):
        return bool(window.fills_screen())
    return bool(window.isMaximized() or window.isFullScreen())


class TitleControlButton(QPushButton):
    MENU = "menu"
    MINIMIZE = "minimize"
    MAXIMIZE = "maximize"
    CLOSE = "close"

    def __init__(self, control_type: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.control_type = control_type
        self.setText("")
        self.setObjectName("TitleControlButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        # Qt never gives a title bar control keyboard focus by itself: not
        # when the window opens or is activated (it would pick the first
        # focusable control, which was Close on the launch screen), and not
        # on a mouse click. Ghostblood's own Tab handling still moves focus
        # here explicitly with setFocus().
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        if control_type == self.MENU:
            self.setCheckable(True)

    def keyPressEvent(self, event) -> None:
        if self.control_type == self.MENU and event.key() in {
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        }:
            window = getattr(self.parentWidget(), "window_ref", None)
            if window is not None and hasattr(window, "open_navigation_from_keyboard"):
                window.open_navigation_from_keyboard()
                event.accept()
                return
        super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.update()

    # Keyboard focus is shown by colour and weight alone, never by a box. It is
    # deliberately stronger than the hover colour so Tab position is obvious.
    FOCUS_COLOR = "#D1261F"

    def icon_color(self) -> QColor:
        if self.hasFocus():
            return QColor(self.FOCUS_COLOR)
        if self.underMouse() or self.isDown() or (
            self.control_type == self.MENU and self.isChecked()
        ):
            return QColor("#6F211F")
        return QColor("#8E8985")

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        weight = 0.07 if self.hasFocus() else 0.045
        pen = QPen(self.icon_color(), max(2, round(self.height() * weight)))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)

        center_x = self.width() // 2
        center_y = self.height() // 2
        keyboard_focus = self.hasFocus()
        extended = self.control_type == self.MENU and (
            self.underMouse() or self.isChecked() or keyboard_focus
        )
        icon_width = round(self.width() * (0.64 if extended else 0.46))
        half = icon_width // 2

        if self.control_type == self.MENU:
            spacing = max(5, round(self.height() * 0.15))
            for y in (center_y - spacing, center_y, center_y + spacing):
                painter.drawLine(center_x - half, y, center_x + half, y)
        elif self.control_type == self.MINIMIZE:
            painter.drawLine(center_x - half, center_y, center_x + half, center_y)
        elif self.control_type == self.MAXIMIZE:
            # A square, or two overlapping squares (Restore) while maximized,
            # drawn with the same pen as the other controls.
            side = round(icon_width * 0.62)
            box_half = side // 2
            window = self.window()
            if window is not None and _fills_screen(window):
                offset = max(3, round(side * 0.24))
                front = QRect(
                    center_x - box_half - offset // 2,
                    center_y - box_half + offset // 2,
                    side - offset,
                    side - offset,
                )
                painter.drawRect(front)
                back_left = front.left() + offset
                back_top = front.top() - offset
                back_right = front.right() + offset
                back_bottom = front.bottom() - offset
                painter.drawLine(back_left, front.top(), back_left, back_top)
                painter.drawLine(back_left, back_top, back_right, back_top)
                painter.drawLine(back_right, back_top, back_right, back_bottom)
                painter.drawLine(back_right, back_bottom, front.right(), back_bottom)
            else:
                painter.drawRect(QRect(center_x - box_half, center_y - box_half, side, side))
        else:
            cross_half = round(icon_width * 0.36)
            painter.drawLine(
                center_x - cross_half,
                center_y - cross_half,
                center_x + cross_half,
                center_y + cross_half,
            )
            painter.drawLine(
                center_x + cross_half,
                center_y - cross_half,
                center_x - cross_half,
                center_y + cross_half,
            )

    def enterEvent(self, event) -> None:
        if self.control_type == self.MENU:
            title_bar = self.parentWidget()
            window = getattr(title_bar, "window_ref", None)
            if window is not None and hasattr(window, "navigation_panel"):
                window._cancel_navigation_close()
                window.navigation_panel.open_panel()
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if self.control_type == self.MENU:
            title_bar = self.parentWidget()
            window = getattr(title_bar, "window_ref", None)
            if window is not None:
                window._schedule_navigation_close()
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self.control_type == self.MENU:
            event.accept()
            return
        super().mousePressEvent(event)
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self.control_type == self.MENU:
            event.accept()
            return
        super().mouseReleaseEvent(event)
        self.update()


class BodySurface(QWidget):
    MOTION_CYCLE_SECONDS = 96.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._background = QPixmap()
        self._background_path = ""
        self._scaled_cache = QPixmap()
        self._corner_radius = 14.0
        self._motion_enabled = True
        self._motion_elapsed = 0.0
        self._motion_last_tick = monotonic()
        self._motion_timer = QTimer(self)
        self._motion_timer.setInterval(50)
        self._motion_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._motion_timer.timeout.connect(self._advance_background_motion)
        self._motion_timer.start()
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)

    def configure_background(self, background_path: Path | None = None) -> None:
        if background_path is not None:
            path = str(background_path)
            if path != self._background_path:
                self._background_path = path
                self._background = QPixmap(path)
                self._scaled_cache = QPixmap()
        self.update()

    def _scaled_background(self) -> QPixmap:
        """The background scaled to the current size, scaled once per size.

        The background repaints many times a second (motion, and every step of
        a live window resize), so the smooth rescale is cached.
        """
        target = self._background.size().scaled(
            self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding
        )
        if self._scaled_cache.isNull() or self._scaled_cache.size() != target:
            self._scaled_cache = self._background.scaled(
                target,
                Qt.AspectRatioMode.IgnoreAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
        return self._scaled_cache

    def set_corner_radius(self, radius: float) -> None:
        self._corner_radius = max(0.0, float(radius))
        self.update()

    def corner_radius(self) -> float:
        return self._corner_radius

    def set_motion_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        was_enabled = self._motion_enabled
        self._motion_enabled = enabled
        self._motion_last_tick = monotonic()
        if enabled:
            # Resume at a readable part of the cycle when motion is newly enabled
            # so the preference change is immediately visible instead of waiting
            # for an almost transparent opening phase.
            if not was_enabled:
                self._motion_elapsed = self.MOTION_CYCLE_SECONDS * 0.46
            if not self._motion_timer.isActive():
                self._motion_timer.start()
        elif self._motion_timer.isActive():
            self._motion_timer.stop()
        self.update()

    def motion_enabled(self) -> bool:
        return self._motion_enabled

    def _advance_background_motion(self) -> None:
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

    def _paint_background_motion(self, painter: QPainter) -> None:
        if not self._motion_enabled or self.width() <= 1 or self.height() <= 1:
            return

        phase = self._motion_elapsed / self.MOTION_CYCLE_SECONDS
        angle = phase * math.tau
        width = float(self.width())
        height = float(self.height())

        # A cool, almost invisible atmospheric veil drifts independently of
        # the original artwork. The marble pixmap itself is never transformed.
        haze_center_x = width * (0.18 + 0.045 * math.sin(angle))
        haze_center_y = height * (0.23 + 0.035 * math.cos(angle))
        haze = QRadialGradient(
            haze_center_x,
            haze_center_y,
            max(width, height) * 0.62,
        )
        haze.setColorAt(0.0, QColor(248, 244, 237, 14))
        haze.setColorAt(0.48, QColor(235, 230, 222, 7))
        haze.setColorAt(1.0, QColor(235, 230, 222, 0))
        painter.fillRect(self.rect(), QBrush(haze))

        # Faint circular geometry moves by only a few pixels across the entire
        # loop, creating depth without visibly redrawing the approved image.
        painter.save()
        ring_dx = width * 0.006 * math.sin(angle)
        ring_dy = height * 0.008 * math.cos(angle)
        painter.translate(width * 0.56 + ring_dx, height * 0.48 + ring_dy)
        painter.rotate(1.8 * math.sin(angle))
        painter.translate(-width * 0.56, -height * 0.48)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(109, 101, 96, 16), 0.8))
        painter.drawEllipse(
            QRectF(width * 0.17, -height * 0.19, width * 0.88, height * 1.34)
        )
        painter.setPen(QPen(QColor(118, 49, 47, 12), 0.7))
        painter.drawEllipse(
            QRectF(width * 0.31, -height * 0.08, width * 0.59, height * 1.12)
        )
        painter.drawArc(
            QRectF(width * 0.09, height * 0.08, width * 0.96, height * 0.92),
            28 * 16,
            122 * 16,
        )
        painter.restore()

        # The blood-red light remains subdued for most of the cycle and rises
        # briefly, as though it is beneath the marble rather than on top of it.
        glow_wave = max(0.0, math.sin(angle - math.pi * 0.35)) ** 4
        glow_center_x = width * (0.76 + 0.035 * math.cos(angle))
        glow_center_y = height * (0.78 + 0.025 * math.sin(angle))
        glow = QRadialGradient(
            glow_center_x,
            glow_center_y,
            max(width, height) * 0.58,
        )
        glow.setColorAt(0.0, QColor(113, 14, 19, round(6 + 22 * glow_wave)))
        glow.setColorAt(0.42, QColor(93, 10, 15, round(3 + 11 * glow_wave)))
        glow.setColorAt(1.0, QColor(93, 10, 15, 0))
        painter.fillRect(self.rect(), QBrush(glow))

        # One broad resin reflection crosses the surface during the seamless
        # 96-second cycle. Low opacity prevents it from competing with controls.
        painter.save()
        painter.translate(width / 2.0, height / 2.0)
        painter.rotate(-11.0)
        painter.translate(-width / 2.0, -height / 2.0)
        band_center = -width * 0.7 + phase * width * 2.4
        gloss = QLinearGradient(
            band_center - width * 0.28,
            0.0,
            band_center + width * 0.28,
            0.0,
        )
        gloss.setColorAt(0.0, QColor(255, 255, 255, 0))
        gloss.setColorAt(0.34, QColor(255, 252, 246, 5))
        gloss.setColorAt(0.50, QColor(255, 253, 248, 23))
        gloss.setColorAt(0.62, QColor(255, 253, 248, 8))
        gloss.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.fillRect(
            QRectF(-width * 0.4, -height, width * 1.8, height * 3.0),
            QBrush(gloss),
        )
        painter.restore()

        # Sparse suspended grain adds atmosphere without forming a particle
        # effect. Positions are deterministic and return seamlessly each cycle.
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        for index in range(14):
            base_x = ((index * 97) % 701) / 701.0
            base_y = ((index * 53 + 19) % 379) / 379.0
            drift_x = math.sin(angle + index * 0.73) * width * 0.004
            drift_y = math.cos(angle + index * 0.61) * height * 0.006
            alpha = 5 + (index % 4)
            painter.setBrush(QColor(247, 241, 232, alpha))
            particle_size = 0.7 + (index % 2) * 0.4
            painter.drawEllipse(
                QRectF(
                    base_x * width + drift_x,
                    base_y * height + drift_y,
                    particle_size,
                    particle_size,
                )
            )
        painter.restore()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        # Clip the marble surface with an antialiased painter path rather than a
        # binary QRegion mask. This preserves partially transparent edge pixels
        # and keeps the outer frame as smooth as the internal function bars.
        clip_path = QPainterPath()
        clip_path.addRoundedRect(
            self.rect().adjusted(0, 0, -1, -1),
            self._corner_radius,
            self._corner_radius,
        )
        painter.setClipPath(clip_path)

        if not self._background.isNull():
            scaled = self._scaled_background()
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
        else:
            painter.fillPath(
                clip_path,
                self.palette().color(QPalette.ColorRole.Window),
            )
        self._paint_background_motion(painter)
        painter.end()
        super().paintEvent(event)



class NavigationActionButton(QPushButton):
    """Direct navigation action whose only interaction marker is a cutout."""

    def __init__(self, text: str, parent: QWidget | None = None, *, checkable: bool = False) -> None:
        super().__init__(text, parent)
        self.setObjectName("NavigationActionButton")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFlat(True)
        self.setCheckable(checkable)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def selected(self) -> bool:
        return bool(self.property("selected"))

    def marker_active(self) -> bool:
        return bool(
            self.isEnabled()
            and (self.selected() or self.underMouse() or self.hasFocus())
        )

    def cutout_path(self, rect: QRect | None = None) -> QPainterPath:
        area = QRect(self.rect() if rect is None else rect)
        path = QPainterPath()
        path.addRect(area)
        if self.marker_active():
            half = max(5, round(self.height() * 0.14))
            depth = max(4, round(self.height() * 0.16))
            center = area.center().x()
            triangle = QPainterPath()
            triangle.moveTo(center - half, area.bottom() + 1)
            triangle.lineTo(center, area.bottom() - depth)
            triangle.lineTo(center + half, area.bottom() + 1)
            triangle.closeSubpath()
            path = path.subtracted(triangle)
        return path

    def _refresh_navigation_cutout(self) -> None:
        panel = self.parentWidget().parentWidget() if self.parentWidget() is not None else None
        if isinstance(panel, NavigationPanel):
            panel.update()
        self.update()

    def enterEvent(self, event) -> None:
        self._refresh_navigation_cutout()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._refresh_navigation_cutout()
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:
        self._refresh_navigation_cutout()
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:
        self._refresh_navigation_cutout()
        super().focusOutEvent(event)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        # Hover, keyboard focus, pressed, and selected states intentionally keep
        # the exact same fill and text colors. The transparent chevron is the
        # sole visual state marker.
        painter.setPen(QColor("#F4EBE5"))
        painter.setFont(self.font())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.text())



class NavigationPanel(QWidget):
    BASE_HEIGHT = 38

    def __init__(self, window: "GhostbloodWindow") -> None:
        super().__init__(window.navigation_reveal)
        self.window_ref = window
        self.setObjectName("NavigationPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.hide()
        self._scale = 1.0
        self._open = False

        self._animation = QPropertyAnimation(self, b"geometry", self)
        self._animation.setDuration(185)
        self._animation.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._animation.finished.connect(self._animation_finished)

        # The navigation bar is now a flat row of direct actions. There are no
        # dropdown or cascading menus anywhere in the bar.
        self.menu_bar = QWidget(self)
        self.menu_bar.setObjectName("MainMenuBar")
        self.menu_bar.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.preferences_button = self._make_button("Preferences")
        self.downloads_button = self._make_button("Downloads")
        self.guide_button = self._make_button("Guide")
        self.right_action_button = self._make_button("Media Player", checkable=True)

        self.preferences_button.clicked.connect(lambda: self.navigate("preferences"))
        self.downloads_button.clicked.connect(lambda: self.navigate("downloads"))
        self.guide_button.clicked.connect(lambda: self.navigate("guide"))
        self.right_action_button.clicked.connect(self._activate_right_action)

        self._left_buttons = (
            self.preferences_button,
            self.downloads_button,
            self.guide_button,
        )
        self._all_buttons = self._left_buttons + (self.right_action_button,)
        self.menu_bar.setFocusProxy(self.preferences_button)

        # Retain the action object used by the password backend without adding
        # it to the visible navigation bar. The current navigation design has
        # exactly the three requested left actions plus one contextual action:
        # Media Player on Home, and Home throughout Preferences.
        self.password_action = QAction("Password", self)
        self.password_action.triggered.connect(
            lambda: self.perform_and_close(self.window_ref.begin_password_entry)
        )
        self.sync_unlock_actions()

    def _make_button(self, text: str, *, checkable: bool = False) -> NavigationActionButton:
        return NavigationActionButton(text, self.menu_bar, checkable=checkable)

    def _cutout_button(self) -> NavigationActionButton | None:
        # A hovered or keyboard-focused item temporarily owns the chevron. When
        # there is no live interaction, the selected item keeps it. This avoids
        # multiple competing notches while preserving both hover and selection.
        interactive = next(
            (
                button
                for button in self._all_buttons
                if button.isVisible()
                and button.isEnabled()
                and (button.underMouse() or button.hasFocus())
            ),
            None,
        )
        if isinstance(interactive, NavigationActionButton):
            return interactive
        selected = next(
            (
                button
                for button in self._all_buttons
                if button.isVisible() and bool(button.property("selected"))
            ),
            None,
        )
        return selected if isinstance(selected, NavigationActionButton) else None

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        fill_path = QPainterPath()
        fill_path.addRect(self.rect())
        cutout_button = self._cutout_button()
        if cutout_button is not None:
            geometry = cutout_button.geometry()
            half = max(5, round(cutout_button.height() * 0.14))
            depth = max(4, round(cutout_button.height() * 0.16))
            center = geometry.center().x()
            triangle = QPainterPath()
            triangle.moveTo(center - half, self.height() + 1)
            triangle.lineTo(center, self.height() - depth)
            triangle.lineTo(center + half, self.height() + 1)
            triangle.closeSubpath()
            fill_path = fill_path.subtracted(triangle)
        painter.fillPath(fill_path, QColor("#601C1C"))

    def toggle(self) -> None:
        if self._open:
            self.close_panel()
        else:
            self.open_panel()

    def open_panel(self) -> None:
        if self._open:
            return
        self.window_ref._cancel_navigation_close()
        self.sync_unlock_actions()
        self._open = True
        self.window_ref.title_bar.menu_button.setChecked(True)
        target = self.target_geometry()
        self.window_ref._set_player_navigation_clearance(target.height())
        start = self.hidden_geometry()
        self._animation.stop()
        self.setGeometry(start)
        reveal = self.parentWidget()
        if reveal is not None:
            reveal.show()
            reveal.raise_()
        self.show()
        self.raise_()
        self.window_ref.title_bar.raise_()
        self._animation.setStartValue(start)
        self._animation.setEndValue(target)
        self._animation.start()

    def close_panel(self) -> None:
        if not self._open and not self.isVisible():
            return
        self.window_ref._cancel_navigation_close()
        self._open = False
        self.window_ref.title_bar.menu_button.setChecked(False)
        start = self.geometry()
        end = self.hidden_geometry()
        self._animation.stop()
        self._animation.setStartValue(start)
        self._animation.setEndValue(end)
        self._animation.start()

    def _animation_finished(self) -> None:
        if not self._open:
            self.hide()
            reveal = self.parentWidget()
            if reveal is not None:
                reveal.hide()
            self.window_ref._set_player_navigation_clearance(0)

    def sync_password_action(self) -> None:
        self.password_action.setEnabled(True)
        self.sync_unlock_actions()

    def sync_unlock_actions(self) -> None:
        unlocked = self.window_ref.feature_unlocked(MUSIC_UNLOCK_BIT)
        current_page = getattr(self.window_ref, "_current_page_id", "home")
        in_preferences = current_page == "preferences"
        in_player = current_page == "player"
        home = self.window_ref.pages.get("home") if hasattr(self.window_ref, "pages") else None
        requested = False
        if home is not None:
            requested = bool(getattr(home, "music_player_requested", lambda: False)())

        if in_player:
            self.right_action_button.setText("Close")
            self.right_action_button.setVisible(True)
            self.right_action_button.setChecked(False)
            self.right_action_button.setToolTip("Close the player and return to Home")
        elif in_preferences:
            self.right_action_button.setText("Home")
            self.right_action_button.setVisible(True)
            self.right_action_button.setChecked(False)
            self.right_action_button.setToolTip("Return to Home")
        else:
            self.right_action_button.setText("Media Player")
            self.right_action_button.setVisible(unlocked)
            self.right_action_button.setChecked(unlocked and requested)
            self.right_action_button.setToolTip("Show or hide the Media Player")

        selection = getattr(self.window_ref, "_navigation_selection", "")
        selected_map = {
            self.preferences_button: selection == "preferences",
            self.downloads_button: selection == "downloads",
            self.guide_button: selection == "guide",
            self.right_action_button: bool(
                not in_preferences
                and not in_player
                and unlocked
                and requested
                and selection == "media-player"
            ),
        }
        for button, selected in selected_map.items():
            button.setProperty("selected", selected)
            button.update()
        self.update()
        # Text can change while the panel is closing, such as Home returning to
        # Media Player. Always recompute button widths; apply_scale preserves
        # the panel animation geometry while updating its children.
        self.apply_scale(self._scale)

    def refresh_recent(self) -> None:
        # Downloads now opens the existing Download History page directly.
        return

    def navigate(self, page_id: str, remember: bool = False) -> None:
        self.close_panel()
        self.window_ref.show_page(page_id, remember=remember)

    def perform_and_close(self, callback) -> None:
        self.close_panel()
        QTimer.singleShot(0, callback)

    def _activate_right_action(self) -> None:
        self.close_panel()
        current_page = getattr(self.window_ref, "_current_page_id", "home")
        if current_page == "player":
            player = self.window_ref.pages.get("player")
            if player is not None:
                QTimer.singleShot(0, player.close_player)  # type: ignore[attr-defined]
            return
        if current_page == "preferences":
            QTimer.singleShot(0, self.window_ref.show_home)
            return
        QTimer.singleShot(0, self.window_ref.toggle_home_media_player)

    def contains_global_point(self, global_pos: QPoint) -> bool:
        if not self.isVisible():
            return False
        local_point = self.mapFromGlobal(global_pos)
        reveal = self.parentWidget()
        reveal_contains = reveal is None or reveal.rect().contains(
            reveal.mapFromGlobal(global_pos)
        )
        return self.rect().contains(local_point) and reveal_contains

    def sync_font(self) -> None:
        home = self.window_ref.pages.get("home") if hasattr(self.window_ref, "pages") else None
        if home is None:
            return
        font = home.audio_radio.font()  # type: ignore[attr-defined]
        font.setFamily("Georgia")
        font.setCapitalization(QFont.Capitalization.SmallCaps)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, max(0.25, 0.35 * self._scale))
        for button in self._all_buttons:
            button.setFont(font)

    def target_geometry(self) -> QRect:
        height = round(self.BASE_HEIGHT * self._scale)
        return QRect(0, 0, self.window_ref.main_gui_width(), height)

    def hidden_geometry(self) -> QRect:
        target = self.target_geometry()
        return QRect(target.x(), -target.height(), target.width(), target.height())

    def apply_scale(self, scale: float) -> None:
        self._scale = scale
        self.sync_font()
        height = round(self.BASE_HEIGHT * scale)
        width = self.window_ref.main_gui_width()
        self.menu_bar.setGeometry(0, 0, width, height)

        left = round(14 * scale)
        gap = round(2 * scale)
        for button in self._left_buttons:
            text_width = button.fontMetrics().horizontalAdvance(button.text())
            button_width = max(round(64 * scale), text_width + round(24 * scale))
            button.setGeometry(left, 0, button_width, height)
            left += button_width + gap

        if not self.right_action_button.isHidden():
            text_width = self.right_action_button.fontMetrics().horizontalAdvance(
                self.right_action_button.text()
            )
            button_width = max(round(76 * scale), text_width + round(24 * scale))
            self.right_action_button.setGeometry(
                width - round(14 * scale) - button_width,
                0,
                button_width,
                height,
            )

        if self._animation.state() == QPropertyAnimation.State.Running:
            return
        if self._open:
            self.setGeometry(self.target_geometry())
        else:
            self.setGeometry(self.hidden_geometry())


class TitleBar(QWidget):
    def __init__(self, window: "GhostbloodWindow") -> None:
        super().__init__(window.frame)
        self.window_ref = window
        self.setObjectName("TitleBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMouseTracking(True)
        self._drag_origin: QPoint | None = None
        self._window_origin: QPoint | None = None

        self.icon = TintedIconLabel(
            window.paths.packaged_data / "ghostblood-icon-mask.png", self
        )
        self.title = QLabel(APP_NAME, self)
        self.title.setObjectName("AppTitle")

        self.menu_button = TitleControlButton(TitleControlButton.MENU, self)
        self.menu_button.setToolTip("")

        self.divider = QWidget(self)
        self.divider.setObjectName("TitleDivider")

        self.minimize_button = TitleControlButton(TitleControlButton.MINIMIZE, self)
        self.minimize_button.setToolTip("Minimize")
        self.minimize_button.clicked.connect(window.showMinimized)

        self.maximize_button = TitleControlButton(TitleControlButton.MAXIMIZE, self)
        self.maximize_button.setToolTip("Maximize")
        self.maximize_button.clicked.connect(self.toggle_maximized)

        self.close_button = TitleControlButton(TitleControlButton.CLOSE, self)
        self.close_button.setToolTip("Close")
        self.close_button.clicked.connect(window.close)

    def apply_scale(self, scale: float) -> None:
        self.setGeometry(
            0, 0, self.window_ref.main_gui_width(), round(WINDOW.title_bar_height * scale)
        )
        height = round(WINDOW.title_bar_height * scale)
        button_width = round(48 * scale)

        self.icon.setGeometry(
            round(20 * scale), round(7 * scale), round(27 * scale), round(39 * scale)
        )
        self.title.setGeometry(round(62 * scale), 0, round(360 * scale), height)

        # Windows order, right to left: Close, Maximize, Minimize.
        self.close_button.setGeometry(
            self.width() - round(50 * scale), 0, button_width, height
        )
        self.maximize_button.setGeometry(
            self.width() - round(98 * scale), 0, button_width, height
        )
        self.minimize_button.setGeometry(
            self.width() - round(146 * scale), 0, button_width, height
        )
        self.divider.setGeometry(
            self.width() - round(160 * scale),
            round(9 * scale),
            max(1, round(scale)),
            round(36 * scale),
        )
        self.menu_button.setGeometry(
            self.width() - round(222 * scale), 0, button_width, height
        )

    def toggle_maximized(self) -> None:
        window = self.window_ref
        if _fills_screen(window):
            window.showNormal()
        else:
            window.showMaximized()

    def sync_window_state(self) -> None:
        """Show Maximize or Restore to match the window."""
        maximized = _fills_screen(self.window_ref)
        self.maximize_button.setToolTip("Restore" if maximized else "Maximize")
        self.maximize_button.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            child = self.childAt(event.position().toPoint())
            if child in {
                self.menu_button, self.minimize_button, self.maximize_button, self.close_button
            }:
                super().mousePressEvent(event)
                return
            self._drag_origin = event.globalPosition().toPoint()
            self._window_origin = self.window_ref.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_origin is not None and self._window_origin is not None and event.buttons() & Qt.MouseButton.LeftButton:
            global_pos = event.globalPosition().toPoint()
            window = self.window_ref
            if _fills_screen(window):
                # Dragging a maximized window restores it under the pointer,
                # keeping the pointer at the same share of the title bar.
                share = event.position().x() / max(1, self.width())
                window.showNormal()
                self._window_origin = QPoint(
                    global_pos.x() - round(window.width() * share),
                    global_pos.y() - round(event.position().y()) - WINDOW.resize_border,
                )
                self._drag_origin = global_pos
            delta = global_pos - self._drag_origin
            window.move(self._window_origin + delta)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._drag_origin = None
        self._window_origin = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        # Double-clicking the title bar maximizes and restores, as in any
        # Windows app.
        if event.button() == Qt.MouseButton.LeftButton:
            child = self.childAt(event.position().toPoint())
            if child not in {
                self.menu_button, self.minimize_button, self.maximize_button, self.close_button
            }:
                self._drag_origin = None
                self._window_origin = None
                self.toggle_maximized()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)
