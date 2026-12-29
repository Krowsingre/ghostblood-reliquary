from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor,
    QIcon,
    QKeyEvent,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer
from PySide6.QtWidgets import QLabel, QMenu, QPushButton, QSlider, QStyle, QWidget

from .config import APP_NAME
from .download_queue import QUALITY_LEVELS
from .video_player import (
    GraphicsVideoCanvas,
    MediaControlsOverlay,
    MediaFullscreenWindow,
    MediaMiniPlayerWindow,
)

CONTROL_HIDE_DELAY_MS = 2500
SKIP_MS = 10_000
SPEEDS = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)
_GLYPH_COLOR = QColor("#F0E9E4")


def glyph_icon(kind: str, color: QColor | str = _GLYPH_COLOR, px: int = 96) -> QIcon:
    """Draw a control glyph (no image assets needed, crisp at any scale)."""
    pixmap = QPixmap(px, px)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    ink = QColor(color)
    pen = QPen(ink, px * 0.075, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(ink)
    u = px / 100.0

    def poly(points: list[tuple[float, float]]) -> QPainterPath:
        path = QPainterPath(QPointF(points[0][0] * u, points[0][1] * u))
        for x, y in points[1:]:
            path.lineTo(x * u, y * u)
        path.closeSubpath()
        return path

    def stroke_only() -> None:
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    if kind == "play":
        painter.drawPath(poly([(32, 20), (32, 80), (82, 50)]))
    elif kind == "pause":
        painter.drawRoundedRect(QRectF(27 * u, 20 * u, 14 * u, 60 * u), 3 * u, 3 * u)
        painter.drawRoundedRect(QRectF(59 * u, 20 * u, 14 * u, 60 * u), 3 * u, 3 * u)
    elif kind == "previous":
        painter.drawRoundedRect(QRectF(22 * u, 24 * u, 9 * u, 52 * u), 3 * u, 3 * u)
        painter.drawPath(poly([(78, 24), (78, 76), (38, 50)]))
    elif kind == "next":
        painter.drawRoundedRect(QRectF(69 * u, 24 * u, 9 * u, 52 * u), 3 * u, 3 * u)
        painter.drawPath(poly([(22, 24), (22, 76), (62, 50)]))
    elif kind in {"volume", "volume_low", "mute"}:
        painter.drawPath(poly([(14, 38), (30, 38), (50, 20), (50, 80), (30, 62), (14, 62)]))
        stroke_only()
        if kind == "mute":
            painter.drawLine(QPointF(62 * u, 38 * u), QPointF(84 * u, 62 * u))
            painter.drawLine(QPointF(84 * u, 38 * u), QPointF(62 * u, 62 * u))
        else:
            painter.drawArc(QRectF(42 * u, 34 * u, 28 * u, 32 * u), -55 * 16, 110 * 16)
            if kind == "volume":
                painter.drawArc(QRectF(38 * u, 20 * u, 46 * u, 60 * u), -55 * 16, 110 * 16)
    elif kind in {"fullscreen", "fullscreen_exit"}:
        stroke_only()
        if kind == "fullscreen":
            for (cx, cy, dx, dy) in ((18, 18, 1, 1), (82, 18, -1, 1), (18, 82, 1, -1), (82, 82, -1, -1)):
                painter.drawLine(QPointF(cx * u, cy * u), QPointF((cx + 20 * dx) * u, cy * u))
                painter.drawLine(QPointF(cx * u, cy * u), QPointF(cx * u, (cy + 20 * dy) * u))
        else:
            for (cx, cy, dx, dy) in ((36, 36, -1, -1), (64, 36, 1, -1), (36, 64, -1, 1), (64, 64, 1, 1)):
                painter.drawLine(QPointF(cx * u, cy * u), QPointF((cx + 20 * dx) * u, cy * u))
                painter.drawLine(QPointF(cx * u, cy * u), QPointF(cx * u, (cy + 20 * dy) * u))
    elif kind == "mini":
        stroke_only()
        painter.drawRoundedRect(QRectF(14 * u, 22 * u, 72 * u, 56 * u), 8 * u, 8 * u)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ink)
        painter.drawRoundedRect(QRectF(50 * u, 48 * u, 28 * u, 22 * u), 4 * u, 4 * u)
    elif kind in {"collapse", "expand"}:
        stroke_only()
        y0, y1 = (36, 62) if kind == "collapse" else (62, 36)
        painter.drawLine(QPointF(24 * u, y0 * u), QPointF(50 * u, y1 * u))
        painter.drawLine(QPointF(50 * u, y1 * u), QPointF(76 * u, y0 * u))
    painter.end()
    return QIcon(pixmap)


class PreviewMiniWindow(MediaMiniPlayerWindow):
    """Compact floating Preview: drag to move, play/pause and return to Preview."""

    play_toggled = Signal()
    expand_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("MediaMiniPlayerWindow")
        self.strip = QWidget(self)
        self.strip.setStyleSheet("background: rgba(12, 11, 11, 205);")
        self.play_button = QPushButton("", self.strip)
        self.expand_button = QPushButton("", self.strip)
        for button, tip in ((self.play_button, "Play / Pause"), (self.expand_button, "Back to Preview")):
            button.setToolTip(tip)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet(
                "QPushButton { background: transparent; border: none; border-radius: 6px; }"
                "QPushButton:hover { background: rgba(255, 255, 255, 36); }"
            )
            button.setIconSize(QSize(20, 20))
        self.play_button.clicked.connect(self.play_toggled)
        self.expand_button.clicked.connect(self.expand_requested)
        self.expand_button.setIcon(glyph_icon("fullscreen"))
        self.set_playing(False)

    def set_playing(self, playing: bool) -> None:
        self.play_button.setIcon(glyph_icon("pause" if playing else "play"))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in {Qt.Key.Key_Space, Qt.Key.Key_K}:
            self.play_toggled.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        strip_h = 34
        self.strip.setGeometry(0, self.height() - strip_h, self.width(), strip_h)
        self.play_button.setGeometry(6, 3, 34, 28)
        self.expand_button.setGeometry(self.width() - 40, 3, 34, 28)
        self.strip.raise_()


def format_clock(milliseconds: int) -> str:
    seconds = max(0, int(milliseconds)) // 1000
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


class SeekSlider(QSlider):
    """Position slider: click jumps, drag scrubs, release asks for the seek."""

    seek_requested = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._dragging = False

    def _value_at(self, x: float) -> int:
        return QStyle.sliderValueFromPosition(
            self.minimum(), self.maximum(), int(x), max(1, self.width())
        )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.maximum() > 0:
            self._dragging = True
            self.setSliderDown(True)
            self.setValue(self._value_at(event.position().x()))
            event.accept()
            return
        event.ignore()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._dragging:
            self.setValue(self._value_at(event.position().x()))
            event.accept()
            return
        event.ignore()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.setSliderDown(False)
            self.seek_requested.emit(self.value())
            event.accept()
            return
        event.ignore()


class PreviewScrim(QWidget):
    """Soft top and bottom shading behind the autohiding controls."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        height = self.height()
        top_h = max(1, round(height * 0.28))
        top = QLinearGradient(0, 0, 0, top_h)
        top.setColorAt(0.0, QColor(0, 0, 0, 150))
        top.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillRect(QRect(0, 0, self.width(), top_h), top)
        bottom_h = max(1, round(height * 0.42))
        bottom = QLinearGradient(0, height - bottom_h, 0, height)
        bottom.setColorAt(0.0, QColor(0, 0, 0, 0))
        bottom.setColorAt(1.0, QColor(0, 0, 0, 180))
        painter.fillRect(QRect(0, height - bottom_h, self.width(), bottom_h), bottom)


class PreviewFullscreenWindow(MediaFullscreenWindow):
    """Full-screen Preview surface; keys other than exit go to the page."""

    key_pressed = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("PreviewFullscreenWindow")
        self.setWindowTitle(f"{APP_NAME} Preview")

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in {Qt.Key.Key_Escape, Qt.Key.Key_F11}:
            self.exit_requested.emit()
            event.accept()
            return
        self.key_pressed.emit(int(event.key()))
        event.accept()


class PreviewPage(QWidget):
    """Minimal original-source Preview with the player's autohiding controls."""

    prepare_requested = Signal()
    download_requested = Signal()
    close_requested = Signal()
    error_reported = Signal(str)
    item_requested = Signal(int)
    quality_requested = Signal(int, str)
    expand_requested = Signal()
    diagnostic = Signal(str)
    # "Sign in" on the picker's restriction line: sign in to that player's site.
    snatch_sign_in_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PreviewPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.scale_factor = 1.0
        self.media_url = QUrl()
        self.media_mode = "video"
        self._stream_url = ""
        self._base_ms = 0
        self._duration_ms = 0
        self._loading = False
        self._buffering = False
        self._ended = False
        self._buffer_frame = 0
        self._progress_text = ""
        self._last_error = ""
        self._download_active = False
        self._resume_after_reopen = False
        self._stop_on_close = True
        self._resume_on_open = False
        self._continue_during_download = False
        self._quality = "Highest"
        self._fullscreen_open = False
        self._is_live = False
        self._items: list[str] = []
        self._index = 0
        self._default_quality = "Highest"
        self._shown_quality = "Highest"
        self._icons: dict[str, QIcon] = {}
        self._last_nonzero_volume = 80
        self._style_key: tuple[int, bool] | None = None
        self._title_text = ""
        self._snatch_mode = False
        self._collapsed = False
        self._mini_open = False
        self._speed = 1.0

        self.canvas = GraphicsVideoCanvas(self, background="#050505")
        self.canvas.setObjectName("PreviewVideo")
        self.fullscreen_window = PreviewFullscreenWindow()
        self.fullscreen_window.exit_requested.connect(self.exit_fullscreen)
        self.fullscreen_window.key_pressed.connect(self.handle_key)
        self.miniplayer = PreviewMiniWindow()
        self.miniplayer.set_always_on_top(True)
        self.miniplayer.return_requested.connect(self.exit_miniplayer)
        self.miniplayer.expand_requested.connect(self._mini_expand)
        self.miniplayer.play_toggled.connect(self.toggle_playback)
        for surface in (self.canvas, self.fullscreen_window.video_widget):
            surface.pointer_moved.connect(self._show_controls_from_motion)
            surface.pointer_left.connect(self._pointer_left)
            surface.video_double_clicked.connect(self.toggle_fullscreen)
            surface.wheel_scrolled.connect(self._wheel_volume)
            surface.surface_resized.connect(self._surface_resized)
            surface.view.installEventFilter(self)

        self.chrome = MediaControlsOverlay(self.canvas)
        self.chrome.setObjectName("PreviewChrome")
        self.chrome.pointer_moved.connect(self._show_controls_from_motion)
        self.chrome.pointer_left.connect(self._pointer_left)
        # A click on the picture does nothing: only the Play button or Space
        # (or K) pauses. Double-click is full screen, the wheel is volume.
        self.chrome.video_double_clicked.connect(self.toggle_fullscreen)
        self.chrome.wheel_scrolled.connect(self._wheel_volume)

        # Always-visible layer: progress, errors and the audio title.
        self.audio_title = QLabel("", self.chrome)
        self.audio_title.setObjectName("PreviewAudioTitle")
        self.audio_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.audio_title.setWordWrap(True)
        self.audio_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.error_label = QLabel("", self.chrome)
        self.error_label.setObjectName("PreviewError")
        self.error_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.error_label.setWordWrap(True)
        self.error_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.status_label = QLabel("", self.chrome)
        self.status_label.setObjectName("PreviewStatus")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.status_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.error_label.hide()
        self.status_label.hide()
        self.audio_title.hide()

        # Autohiding layer.
        self.controls = PreviewScrim(self.chrome)
        self.controls.setObjectName("PreviewControls")
        self.title_label = QLabel("", self.controls)
        self.title_label.setObjectName("PreviewTitle")
        self.title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.prompt_label = QLabel("", self.controls)
        self.prompt_label.setObjectName("PreviewPrompt")
        self.prompt_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.prompt_label.setTextFormat(Qt.TextFormat.RichText)
        self.prompt_label.linkActivated.connect(self._prompt_link)
        self.prompt_label.hide()

        self.all_button = self._text_button("Download all")
        self.all_button.setCheckable(True)
        self.all_button.hide()
        self.all_button.toggled.connect(self._all_toggled)
        self.quality_button = self._text_button("High ▾")
        self.quality_button.clicked.connect(self._open_quality_menu)
        self.download_button = self._text_button("Download")
        self.download_button.setProperty("primary", True)
        self.download_button.clicked.connect(self.download_requested)
        self.close_button = self._text_button("Back")
        self.close_button.clicked.connect(self.close_requested)

        self.capsule = QWidget(self.controls)
        self.capsule.setObjectName("PreviewCapsule")
        self.capsule.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.capsule.setMouseTracking(True)
        self.volume_button = self._icon_button("Mute", self.capsule)
        self.volume_button.clicked.connect(self.toggle_mute)
        self.volume_slider = QSlider(Qt.Orientation.Horizontal, self.capsule)
        self.volume_slider.setObjectName("PreviewVolumeSlider")
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(80)
        self.volume_slider.setToolTip("Volume")
        self.volume_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.previous_button = self._icon_button("Previous video", self.capsule)
        self.previous_button.clicked.connect(lambda: self.cycle(-1))
        self.play_button = self._icon_button("Play", self.capsule)
        self.play_button.setObjectName("PreviewPlayButton")
        self.play_button.clicked.connect(self.toggle_playback)
        self.next_button = self._icon_button("Next video", self.capsule)
        self.next_button.clicked.connect(lambda: self.cycle(1))
        self.fullscreen_button = self._icon_button("Full screen (F)", self.capsule)
        self.fullscreen_button.clicked.connect(self.toggle_fullscreen)
        self.mini_button = self._icon_button("Miniplayer (I)", self.capsule)
        self.mini_button.clicked.connect(self.toggle_miniplayer)
        self.collapse_button = self._icon_button("Hide controls (C)", self.capsule)
        self.collapse_button.clicked.connect(lambda: self.set_collapsed(True))
        self.speed_button = QPushButton("1×", self.capsule)
        self.speed_button.setObjectName("PreviewSpeedButton")
        self.speed_button.setToolTip("Playback speed")
        self.speed_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.speed_button.clicked.connect(self._open_speed_menu)
        # Shown instead of the bar while collapsed.
        self.expand_button = self._icon_button("Show controls (C)", self.controls)
        self.expand_button.clicked.connect(lambda: self.set_collapsed(False))
        self.expand_button.hide()
        self.progress_line = QWidget(self.chrome)
        self.progress_line.setObjectName("PreviewProgressLine")
        self.progress_line.setStyleSheet("background: #9E3331;")
        self.progress_line.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.progress_line.hide()
        self.mini_note = QLabel("Playing in the miniplayer", self.chrome)
        self.mini_note.setObjectName("PreviewAudioTitle")
        self.mini_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mini_note.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.mini_note.hide()

        self.position_slider = SeekSlider(self.controls)
        self.position_slider.setObjectName("PreviewPositionSlider")
        self.position_slider.setRange(0, 0)
        self.position_slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.position_slider.valueChanged.connect(self._slider_value_changed)
        self.position_slider.seek_requested.connect(self._seek_to_ms)
        self.elapsed_label = QLabel("0:00", self.controls)
        self.elapsed_label.setObjectName("PreviewElapsed")
        self.elapsed_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.duration_label = QLabel("", self.controls)
        self.duration_label.setObjectName("PreviewDuration")
        self.duration_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.duration_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        for widget in (
            self.capsule,
            self.volume_button,
            self.volume_slider,
            self.previous_button,
            self.play_button,
            self.next_button,
            self.fullscreen_button,
            self.mini_button,
            self.collapse_button,
            self.speed_button,
            self.expand_button,
            self.position_slider,
            self.quality_button,
            self.download_button,
            self.close_button,
        ):
            widget.setMouseTracking(True)

        default_audio_device = QMediaDevices.defaultAudioOutput()
        self.audio_output = QAudioOutput(default_audio_device, self)
        self.audio_output.setMuted(False)
        self.audio_output.setVolume(0.80)
        self._media_devices = QMediaDevices(self)
        self._media_devices.audioOutputsChanged.connect(self._follow_default_audio_device)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.setVideoOutput(self.canvas.video_item)
        self.player.playbackStateChanged.connect(self._playback_state_changed)
        self.player.mediaStatusChanged.connect(self._media_status_changed)
        self.player.errorOccurred.connect(self._player_error)
        self.player.positionChanged.connect(self._position_changed)
        self.volume_slider.valueChanged.connect(self._volume_changed)

        self.buffer_timer = QTimer(self)
        self.buffer_timer.setInterval(360)
        self.buffer_timer.timeout.connect(self._advance_buffering_text)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(CONTROL_HIDE_DELAY_MS)
        self._hide_timer.timeout.connect(self._hide_controls_if_idle)

        self._sync_icons()
        self._sync_nav()
        self._sync_surface()
        self._layout_chrome()

    # ----- construction helpers -------------------------------------------------

    def _text_button(self, text: str) -> QPushButton:
        button = QPushButton(text, self.controls)
        button.setObjectName("PreviewTextButton")
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return button

    def _icon_button(self, tip: str, parent: QWidget) -> QPushButton:
        button = QPushButton("", parent)
        button.setObjectName("PreviewIconButton")
        button.setToolTip(tip)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return button

    def configure_visual_assets(self, asset_root: Path) -> None:
        """Controls are drawn, not loaded from images; kept for callers."""
        self._sync_icons()
        self._layout_chrome()

    def _set_icon(self, button: QPushButton, kind: str) -> None:
        button.setIcon(glyph_icon(kind))
        button.setText("")

    def _sync_icons(self) -> None:
        playing = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        # The Play button is a light disc, so its glyph is dark.
        self.play_button.setIcon(glyph_icon("pause" if playing else "play", "#1B1414"))
        self.play_button.setText("")
        self.play_button.setToolTip("Pause (Space)" if playing else "Play (Space)")
        self.miniplayer.set_playing(playing)
        muted = self.volume_slider.value() == 0 or self.audio_output.isMuted()
        if muted:
            kind = "mute"
        elif self.volume_slider.value() < 40:
            kind = "volume_low"
        else:
            kind = "volume"
        self._set_icon(self.volume_button, kind)
        self.volume_button.setToolTip("Unmute (M)" if muted else "Mute (M)")
        self._set_icon(self.previous_button, "previous")
        self._set_icon(self.next_button, "next")
        self._set_icon(
            self.fullscreen_button, "fullscreen_exit" if self._fullscreen_open else "fullscreen"
        )
        self._set_icon(self.mini_button, "mini")
        self._set_icon(self.collapse_button, "collapse")
        self._set_icon(self.expand_button, "expand")

    def _follow_default_audio_device(self) -> None:
        """Keep sound on the system's current output (headphones, Bluetooth)."""
        try:
            self.audio_output.setDevice(QMediaDevices.defaultAudioOutput())
        except RuntimeError:
            pass

    # ----- public properties ------------------------------------------------------

    @property
    def fullscreen_open(self) -> bool:
        return self._fullscreen_open

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def current_index(self) -> int:
        return self._index

    @property
    def current_quality(self) -> str:
        return self._shown_quality

    @property
    def item_count(self) -> int:
        return len(self._items)

    @property
    def current_position_ms(self) -> int:
        if self._is_live:
            return 0
        return self._base_ms + max(0, int(self.player.position()))

    def set_preferences(
        self,
        *,
        stop_on_close: bool,
        resume_on_open: bool,
        continue_during_download: bool,
        quality: str,
    ) -> None:
        self._stop_on_close = stop_on_close
        self._resume_on_open = resume_on_open
        self._continue_during_download = continue_during_download
        self._quality = quality

    def set_download_active(self, active: bool) -> None:
        self._download_active = active
        # While confirming a found file the inspection that found it is still
        # "active", but Download is exactly what the user is being asked for.
        self.download_button.setEnabled(self._snatch_mode or not active)

    def set_live(self, is_live: bool) -> None:
        self._is_live = bool(is_live)
        self.download_button.setText("Record" if self._is_live else "Download")
        self._sync_time_controls()
        self._layout_chrome()

    # ----- queue ------------------------------------------------------------------

    def set_queue(self, titles: list[str], index: int, default_quality: str) -> None:
        self._items = [str(title or "") for title in titles]
        self._default_quality = (
            default_quality if default_quality in QUALITY_LEVELS else "Highest"
        )
        self.set_current_item(index)

    def set_current_item(self, index: int) -> None:
        if self._items:
            index = max(0, min(len(self._items) - 1, int(index)))
        else:
            index = 0
        self._index = index
        # Every video starts at the queue-wide quality.
        self._shown_quality = self._default_quality
        self._refresh_title()
        self._sync_nav()
        self._layout_chrome()

    def clear_queue(self) -> None:
        self._items = []
        self._index = 0
        self._refresh_title()
        self._sync_nav()

    @property
    def download_all(self) -> bool:
        return self._snatch_mode and self.all_button.isChecked() and len(self._items) > 1

    def set_snatch_mode(
        self,
        active: bool,
        notes: list[str] | tuple[str, ...] = (),
        *,
        sign_in_line: int = -1,
    ) -> None:
        """Confirm-and-pick mode for media found on a page: no quality menu.

        ``notes`` are short information lines shown under the prompt, such as
        how many files were found and which players couldn't be offered. The
        note at ``sign_in_line`` gets a "Sign in" link, which only ever acts
        when the user clicks it.
        """
        self._snatch_mode = bool(active)
        self.all_button.blockSignals(True)
        self.all_button.setChecked(False)
        self.all_button.blockSignals(False)
        lines = [html.escape("Is this the file you want? Download confirms it.")] if active else []
        has_link = False
        if active:
            for index, line in enumerate(notes):
                text = str(line).strip()
                if not text:
                    continue
                text = html.escape(text)
                if index == sign_in_line:
                    text += ' <a href="sign-in" style="color:#E9C77B;">Sign in</a>'
                    has_link = True
                lines.append(text)
        self._prompt_lines = max(1, len(lines))
        self._prompt_has_link = has_link
        self.prompt_label.setText("<br>".join(lines))
        # Only a label with a link takes clicks; otherwise the video stays clickable.
        self.prompt_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, not has_link)
        self.prompt_label.setVisible(active)
        self.download_button.setEnabled(True if active else not self._download_active)
        self._sync_time_controls()
        self._sync_nav()
        self._layout_chrome()

    def _prompt_link(self, target: str) -> None:
        if target == "sign-in" and self._snatch_mode:
            self.snatch_sign_in_requested.emit()

    def _all_toggled(self, checked: bool) -> None:
        self.download_button.setText(
            "Download all" if checked else ("Record" if self._is_live else "Download")
        )
        self.all_button.setText("All \u2713" if checked else "Download all")
        self._layout_chrome()

    def cycle(self, step: int) -> None:
        count = len(self._items)
        if count < 2:
            return
        self.item_requested.emit((self._index + step) % count)

    def _refresh_title(self) -> None:
        title = self._items[self._index] if self._items else ""
        if len(self._items) > 1:
            label = f"{self._index + 1} of {len(self._items)}  ·  {title}"
        else:
            label = title
        self._title_text = label
        self.audio_title.setText(title)
        self.quality_button.setText(f"{self._shown_quality} ▾")
        self._elide_title()

    def _elide_title(self) -> None:
        text = self._title_text
        width = max(40, self.title_label.width())
        self.title_label.setText(self.title_label.fontMetrics().elidedText(
            text, Qt.TextElideMode.ElideRight, width
        ))

    def _sync_nav(self) -> None:
        multiple = len(self._items) > 1
        self.previous_button.setVisible(multiple)
        self.next_button.setVisible(multiple)
        self.all_button.setVisible(multiple and self._snatch_mode)

    def _open_quality_menu(self) -> None:
        menu = QMenu(self)
        for level in reversed(QUALITY_LEVELS):
            action = menu.addAction(level)
            action.setCheckable(True)
            action.setChecked(level == self._shown_quality)
            action.triggered.connect(lambda _c=False, value=level: self._quality_chosen(value))
        self._hide_timer.stop()
        menu.exec(self.quality_button.mapToGlobal(QPoint(0, self.quality_button.height())))
        self._restart_hide_timer()

    def _quality_chosen(self, level: str) -> None:
        if level not in QUALITY_LEVELS or level == self._shown_quality:
            return
        self._shown_quality = level
        self.quality_button.setText(f"{level} ▾")
        self.quality_requested.emit(self._index, level)

    # ----- loading and stream ---------------------------------------------------

    def set_loading(self, loading: bool, status: str = "Preparing") -> None:
        self._loading = loading
        self._progress_text = status
        if loading:
            self._clear_error()
            self._start_buffering()
        else:
            self._stop_buffering()

    def set_progress_text(self, text: str) -> None:
        # Resolver details are retained for diagnostics but intentionally not
        # displayed on the minimal Preview screen.
        self._progress_text = text

    def set_stream(
        self,
        url: str,
        mode: str,
        *,
        duration_s: float = 0.0,
        start_ms: int = 0,
    ) -> None:
        self._stream_url = str(url)
        self.media_mode = mode
        self._last_error = ""
        self._clear_error()
        self._loading = False
        self._duration_ms = 0 if self._is_live else max(0, int(float(duration_s or 0) * 1000))
        self._sync_time_controls()
        self._sync_surface()
        self._load_stream(max(0, int(start_ms)))

    def _load_stream(self, start_ms: int) -> None:
        self._base_ms = 0 if self._is_live else start_ms
        self._ended = False
        url = self._stream_url
        if self._base_ms > 0:
            url = f"{url}?start={self._base_ms / 1000:.3f}"
        self.media_url = QUrl(url)
        self.player.stop()
        self.player.setSource(self.media_url)
        self._set_slider_position(self._base_ms)
        self._start_buffering()
        self.player.play()

    def set_error(self, message: str) -> None:
        self._loading = False
        self._last_error = str(message or "Preview unavailable")
        self.media_url = QUrl()
        self._stream_url = ""
        self.player.stop()
        self.player.setSource(QUrl())
        self.set_live(False)
        self._stop_buffering()
        self.error_label.setText(self._last_error)
        self.error_label.show()
        self.error_label.raise_()
        self._sync_surface()
        self._show_controls(restart_timer=False)
        self.error_reported.emit(self._last_error)

    def _clear_error(self) -> None:
        self.error_label.hide()
        self.error_label.setText("")

    # ----- playback -------------------------------------------------------------

    def toggle_playback(self) -> None:
        if self._loading:
            return
        if self.media_url.isEmpty():
            if self._items and not self._last_error:
                self.prepare_requested.emit()
            return
        if self._ended:
            self._load_stream(0)
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self._start_buffering()
            self.player.play()
        self._restart_hide_timer()

    def seek_relative(self, delta_ms: int) -> None:
        if self.media_url.isEmpty() or self._is_live or self._duration_ms <= 0:
            return
        self._seek_to_ms(self.current_position_ms + delta_ms)

    def _seek_to_ms(self, position_ms: int) -> None:
        if self.media_url.isEmpty() and not self._stream_url:
            return
        if self._is_live or self._duration_ms <= 0:
            return
        position_ms = max(0, min(self._duration_ms - 1000, int(position_ms)))
        self._load_stream(position_ms)
        self._restart_hide_timer()

    def _position_changed(self, position: int) -> None:
        if not self.position_slider.isSliderDown():
            self._set_slider_position(self._base_ms + int(position))

    def _set_slider_position(self, total_ms: int) -> None:
        self.position_slider.blockSignals(True)
        self.position_slider.setValue(max(0, min(self.position_slider.maximum(), int(total_ms))))
        self.position_slider.blockSignals(False)
        self._update_time_labels(total_ms)
        self._sync_progress_line(total_ms)

    def _sync_progress_line(self, total_ms: int | None = None) -> None:
        position = self.position_slider.value() if total_ms is None else int(total_ms)
        maximum = self.position_slider.maximum()
        width = self.chrome.width()
        thickness = max(2, round(3 * self._surface_scale(width, max(1, self.chrome.height()))))
        fill = 0 if maximum <= 0 else round(width * max(0, min(maximum, position)) / maximum)
        self.progress_line.setGeometry(0, self.chrome.height() - thickness, fill, thickness)

    def _slider_value_changed(self, value: int) -> None:
        self._update_time_labels(value)

    def _update_time_labels(self, position_ms: int) -> None:
        if self._is_live:
            self.elapsed_label.setText("LIVE")
        else:
            self.elapsed_label.setText(format_clock(position_ms))

    def _sync_time_controls(self) -> None:
        has_duration = self._duration_ms > 0 and not self._is_live
        self.position_slider.setRange(0, self._duration_ms if has_duration else 0)
        self.position_slider.setVisible(has_duration)
        self.duration_label.setText(format_clock(self._duration_ms) if has_duration else "")
        self.quality_button.setVisible(not self._is_live and not self._snatch_mode)
        self._update_time_labels(self.current_position_ms)

    def _volume_changed(self, value: int) -> None:
        value = max(0, min(100, int(value)))
        if value > 0:
            self._last_nonzero_volume = value
        self.audio_output.setVolume(value / 100.0)
        self.audio_output.setMuted(value == 0)
        self._sync_icons()

    def toggle_mute(self) -> None:
        muted = self.audio_output.isMuted() or self.volume_slider.value() == 0
        if muted:
            self.volume_slider.setValue(max(1, self._last_nonzero_volume))
            self.audio_output.setMuted(False)
        else:
            self._last_nonzero_volume = max(1, self.volume_slider.value())
            self.audio_output.setMuted(True)
        self._sync_icons()
        self._restart_hide_timer()

    def handle_key(self, key: int) -> bool:
        """Standard media-player keys, shared by the page, full screen and mini."""
        digits = {
            Qt.Key.Key_0: 0, Qt.Key.Key_1: 1, Qt.Key.Key_2: 2, Qt.Key.Key_3: 3,
            Qt.Key.Key_4: 4, Qt.Key.Key_5: 5, Qt.Key.Key_6: 6, Qt.Key.Key_7: 7,
            Qt.Key.Key_8: 8, Qt.Key.Key_9: 9,
        }
        if key in (Qt.Key.Key_Space, Qt.Key.Key_K):
            self.toggle_playback()
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_J):
            self.seek_relative(-SKIP_MS)
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_L):
            self.seek_relative(SKIP_MS)
        elif key == Qt.Key.Key_Home:
            self._seek_to_ms(0)
        elif key == Qt.Key.Key_End:
            self._seek_to_ms(max(0, self._duration_ms - 1000))
        elif key in digits:
            self._seek_to_ms(int(self._duration_ms * digits[key] / 10)) if self._duration_ms > 0 else None
        elif key == Qt.Key.Key_Up:
            self.volume_slider.setValue(min(100, self.volume_slider.value() + 5))
        elif key == Qt.Key.Key_Down:
            self.volume_slider.setValue(max(0, self.volume_slider.value() - 5))
        elif key == Qt.Key.Key_M:
            self.toggle_mute()
        elif key == Qt.Key.Key_F:
            self.toggle_fullscreen()
        elif key == Qt.Key.Key_I:
            self.toggle_miniplayer()
        elif key == Qt.Key.Key_C:
            self.set_collapsed(not self._collapsed)
        elif key == Qt.Key.Key_BracketLeft:
            self._step_speed(-1)
        elif key == Qt.Key.Key_BracketRight:
            self._step_speed(1)
        elif key == Qt.Key.Key_PageUp:
            self.cycle(-1)
        elif key == Qt.Key.Key_PageDown:
            self.cycle(1)
        else:
            return False
        self._show_controls(restart_timer=True)
        return True

    # ----- speed, wheel, collapse, miniplayer -------------------------------------

    def _wheel_volume(self, delta: int) -> None:
        step = 5 if delta > 0 else -5
        self.volume_slider.setValue(max(0, min(100, self.volume_slider.value() + step)))
        self._show_controls(restart_timer=True)

    def set_speed(self, speed: float) -> None:
        self._speed = min(SPEEDS, key=lambda value: abs(value - float(speed)))
        self.player.setPlaybackRate(self._speed)
        label = f"{self._speed:g}×"
        self.speed_button.setText(label)
        self.speed_button.setToolTip(f"Playback speed ({label})")

    def _step_speed(self, step: int) -> None:
        if self._is_live:
            return
        index = SPEEDS.index(self._speed)
        self.set_speed(SPEEDS[max(0, min(len(SPEEDS) - 1, index + step))])

    def _open_speed_menu(self) -> None:
        menu = QMenu(self)
        for value in SPEEDS:
            action = menu.addAction(f"{value:g}×" + ("  ✓" if value == self._speed else ""))
            action.triggered.connect(lambda _checked=False, v=value: self.set_speed(v))
        menu.exec(self.speed_button.mapToGlobal(QPoint(0, -menu.sizeHint().height())))
        self._show_controls(restart_timer=True)

    def set_collapsed(self, collapsed: bool) -> None:
        collapsed = bool(collapsed)
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        self._layout_chrome()
        self._show_controls(restart_timer=True)

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    @property
    def miniplayer_open(self) -> bool:
        return self._mini_open

    def toggle_miniplayer(self) -> None:
        if self._mini_open:
            self.exit_miniplayer()
        else:
            self.enter_miniplayer()

    def enter_miniplayer(self) -> None:
        if self.media_url.isEmpty() or self._mini_open or self.media_mode == "audio":
            return
        self.exit_fullscreen()
        self._mini_open = True
        self.player.setVideoOutput(self.miniplayer.video_widget.video_item)
        self.miniplayer.show_mini(self.window())
        self.mini_note.show()
        self._layout_chrome()
        self._show_controls(restart_timer=True)

    def exit_miniplayer(self) -> None:
        if not self._mini_open:
            self.miniplayer.hide()
            return
        self._mini_open = False
        self.miniplayer.hide()
        self.player.setVideoOutput(self.canvas.video_item)
        self.mini_note.hide()
        self._layout_chrome()

    def _mini_expand(self) -> None:
        self.exit_miniplayer()
        self.expand_requested.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self.handle_key(int(event.key())):
            event.accept()
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.KeyPress and isinstance(event, QKeyEvent):
            if event.key() in {Qt.Key.Key_Escape, Qt.Key.Key_F11}:
                return False
            if self.handle_key(int(event.key())):
                return True
        return super().eventFilter(watched, event)

    def _playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        self._sync_icons()
        if self.media_url.isEmpty():
            return
        if state == QMediaPlayer.PlaybackState.PlayingState:
            if self.player.mediaStatus() in {
                QMediaPlayer.MediaStatus.BufferedMedia,
                QMediaPlayer.MediaStatus.LoadedMedia,
            }:
                self._stop_buffering()
        elif state == QMediaPlayer.PlaybackState.PausedState:
            self._stop_buffering()
            self._show_controls(restart_timer=False)

    def _media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        buffering_statuses = {
            QMediaPlayer.MediaStatus.LoadingMedia,
            QMediaPlayer.MediaStatus.BufferingMedia,
            QMediaPlayer.MediaStatus.StalledMedia,
        }
        if status in buffering_statuses and not self.media_url.isEmpty():
            self._start_buffering()
            return
        if status == QMediaPlayer.MediaStatus.InvalidMedia:
            if self._ended:
                return
            self.set_error(self.player.errorString() or "Preview unavailable")
            return
        if status in {
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
        }:
            if not self._loading:
                self._stop_buffering()
            self.player.setPlaybackRate(self._speed)
            if (
                status == QMediaPlayer.MediaStatus.LoadedMedia
                and self.media_mode == "video"
                and not self.player.hasAudio()
            ):
                self.diagnostic.emit(
                    "Preview stream loaded without an audio track "
                    f"(source={self._title_text!r}, muted={self.audio_output.isMuted()}, "
                    f"volume={self.audio_output.volume():.2f})"
                )
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._finish_playback()

    def _player_error(self, _error, message: str) -> None:
        if self._ended or self.media_url.isEmpty():
            return
        # The stream has no length, so Qt can report its natural end (and a live
        # stream that stops) as a demuxing error. Treat both as "finished".
        position = self.current_position_ms
        duration = self._duration_ms
        # The length from the site can be a little off the real one, so "near the
        # end" is the last few seconds or the last few percent.
        near_end = duration > 0 and position >= duration - max(3000, int(duration * 0.04))
        if near_end or (self._is_live and self.player.position() > 0):
            self._finish_playback()
            return
        completed = False
        check = self.stream_completed_check
        if callable(check):
            try:
                completed = bool(check())
            except Exception:  # noqa: BLE001 - a check must never break playback
                completed = False
        if completed and position > 0 and not self._is_live:
            if duration <= 0 or position >= duration * 0.5:
                # The source delivered everything and playback got well into it:
                # this is the end of the video, not a failure.
                self.diagnostic.emit(
                    f"Preview reported '{message}' after the stream finished cleanly at "
                    f"{position / 1000:.1f}s of {duration / 1000:.1f}s; treated as the end"
                )
                self._finish_playback()
                return
            if position - self._recovery_from_ms >= 2000:
                # Stopped part-way although the whole stream arrived: carry on from here once.
                self._recovery_from_ms = position
                self.diagnostic.emit(
                    f"Preview stopped part-way ('{message}') at {position / 1000:.1f}s; resuming from there"
                )
                self._load_stream(position)
                return
        if message:
            self.set_error(message)

    def _finish_playback(self) -> None:
        self._ended = True
        self._stop_buffering()
        self._sync_icons()
        self._show_controls(restart_timer=False)

    # ----- buffering text -------------------------------------------------------

    def _start_buffering(self) -> None:
        self._buffering = True
        self._buffer_frame = 0
        self._advance_buffering_text()
        if not self.buffer_timer.isActive():
            self.buffer_timer.start()
        self._show_controls(restart_timer=False)

    def _advance_buffering_text(self) -> None:
        if not (self._buffering or self._loading):
            return
        dots = "." * ((self._buffer_frame % 3) + 1)
        self._buffer_frame += 1
        word = "Preparing" if self._loading and self.media_url.isEmpty() else "Buffering"
        self.status_label.setText(f"{word}{dots}")
        self.status_label.show()
        self.status_label.raise_()

    def _stop_buffering(self) -> None:
        self._buffering = False
        if self._loading:
            return
        self.buffer_timer.stop()
        self.status_label.hide()
        self.status_label.setText("")
        self.elapsed_label.setVisible(not self._collapsed)
        self._restart_hide_timer()

    @property
    def status_text(self) -> str:
        return self.status_label.text() if not self.status_label.isHidden() else ""

    # ----- surfaces -------------------------------------------------------------

    def _active_canvas(self) -> GraphicsVideoCanvas:
        return self.fullscreen_window.video_widget if self._fullscreen_open else self.canvas

    def _sync_surface(self) -> None:
        is_audio = self.media_mode == "audio"
        self.audio_title.setVisible(is_audio and not self.error_label.isVisible())
        for canvas in (self.canvas, self.fullscreen_window.video_widget):
            canvas.video_item.setVisible(not is_audio)
        self.chrome.raise_()

    def toggle_fullscreen(self) -> None:
        if self._fullscreen_open:
            self.exit_fullscreen()
        else:
            self.enter_fullscreen()

    def enter_fullscreen(self) -> None:
        if self.media_url.isEmpty() or self._fullscreen_open:
            return
        self.exit_miniplayer()
        self._fullscreen_open = True
        window = self.window()
        self.player.setVideoOutput(self.fullscreen_window.video_widget.video_item)
        self.chrome.setParent(self.fullscreen_window.video_widget)
        self.chrome.show()
        self.fullscreen_window.show_player_fullscreen(window)
        self._sync_surface()
        self._sync_icons()
        self._layout_chrome()
        self._show_controls(restart_timer=True)

    def exit_fullscreen(self) -> None:
        if not self._fullscreen_open:
            return
        self._fullscreen_open = False
        self.fullscreen_window.hide()
        self.fullscreen_window.set_controls_visible(True)
        self.player.setVideoOutput(self.canvas.video_item)
        self.chrome.setParent(self.canvas)
        self.chrome.show()
        self._sync_surface()
        self._sync_icons()
        self._layout_chrome()
        self._show_controls(restart_timer=True)

    # ----- autohide -------------------------------------------------------------

    def _must_hold_controls(self) -> bool:
        if self._loading or self._buffering or self.error_label.isVisible():
            return True
        if self.media_url.isEmpty() or self._ended:
            return True
        if self.player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            return True
        if self.position_slider.isSliderDown() or self.volume_slider.isSliderDown():
            return True
        return self.capsule.underMouse() or self.expand_button.underMouse()

    def _show_controls_from_motion(self) -> None:
        self._show_controls(restart_timer=True)

    def _show_controls(self, *, restart_timer: bool) -> None:
        self.controls.show()
        self.controls.raise_()
        self.status_label.raise_()
        self.error_label.raise_()
        if self._fullscreen_open:
            self.fullscreen_window.set_controls_visible(True)
        if restart_timer:
            self._restart_hide_timer()

    def _restart_hide_timer(self) -> None:
        if self.controls.isHidden():
            return
        self._hide_timer.start(CONTROL_HIDE_DELAY_MS)

    def _pointer_left(self) -> None:
        self._hide_timer.stop()
        if not self.controls.underMouse() and not self._must_hold_controls():
            self._hide_controls()

    def _hide_controls_if_idle(self) -> None:
        if self._must_hold_controls():
            self._hide_timer.start(CONTROL_HIDE_DELAY_MS)
            return
        self._hide_controls()

    def _hide_controls(self) -> None:
        self.controls.hide()
        if self._fullscreen_open:
            self.fullscreen_window.set_controls_visible(False)

    # ----- layout ---------------------------------------------------------------

    def _surface_resized(self) -> None:
        if self.sender() is self._active_canvas():
            self._layout_chrome()

    def _surface_scale(self, width: int, height: int) -> float:
        return max(0.55, min(2.6, min(width / 720.0, height / 390.0)))

    def _apply_styles(self, scale: float) -> None:
        key = (round(scale * 20), bool(self._icons))
        if key == self._style_key:
            return
        self._style_key = key
        px = lambda value: max(1, round(value * scale))  # noqa: E731
        groove = max(2, px(4))
        handle = max(8, px(14))
        vgroove = max(2, px(5))
        vhandle = max(5, px(9))
        self.chrome.setStyleSheet(
            "QWidget#PreviewChrome, QWidget#PreviewControls { background: transparent; border: none; }"
            "QLabel { color: #F0E9E4; background: transparent; border: none;"
            f" font-family: Georgia; font-size: {px(13)}px; }}"
            f"QLabel#PreviewTitle {{ font-size: {px(18)}px; }}"
            f"QLabel#PreviewPrompt {{ font-size: {px(13)}px; color: #E7DFDA; }}"
            f"QLabel#PreviewAudioTitle {{ font-size: {px(28)}px; padding: {px(40)}px; }}"
            f"QLabel#PreviewStatus {{ font-size: {px(14)}px; color: #E7DFDA; }}"
            "QLabel#PreviewError { color: #F7E9E5; background: rgba(17, 16, 16, 230);"
            f" border: 1px solid #9E3331; border-radius: {px(12)}px; padding: {px(10)}px {px(18)}px;"
            f" font-size: {px(15)}px; }}"
            "QSlider { background: transparent; }"
            "QPushButton#PreviewIconButton { background: transparent; border: none; padding: 0px;"
            f" color: #F0E9E4; border-radius: {px(8)}px; }}"
            "QPushButton#PreviewIconButton:hover { background: rgba(255, 255, 255, 36); }"
            "QPushButton#PreviewIconButton:pressed { background: rgba(255, 255, 255, 58); }"
            f"QPushButton#PreviewPlayButton {{ background: #F0E9E4; border: 1px solid #F0E9E4; padding: 0px;"
            f" border-radius: {max(34, round(46 * scale)) // 2 - 1}px; }}"
            "QPushButton#PreviewPlayButton:hover { background: #FFFFFF; border-color: #FFFFFF; }"
            "QPushButton#PreviewPlayButton:pressed { background: #D9D1CC; border-color: #D9D1CC; }"
            "QPushButton#PreviewSpeedButton { background: transparent; border: none; color: #F0E9E4;"
            f" border-radius: {px(8)}px; font-family: Georgia; font-size: {px(14)}px; font-weight: 600; }}"
            "QPushButton#PreviewSpeedButton:hover { background: rgba(255, 255, 255, 36); }"
            "QPushButton#PreviewTextButton { color: #F0E9E4; background: rgba(17, 16, 16, 214);"
            f" border: 1px solid rgba(116, 99, 92, 205); border-radius: {px(8)}px; padding: 0 {px(10)}px;"
            f" font-family: Georgia; font-size: {px(13)}px; }}"
            "QPushButton#PreviewTextButton:hover { border-color: #C0504D; }"
            "QPushButton#PreviewTextButton:disabled { color: #8C8480; }"
            "QPushButton#PreviewTextButton[primary=\"true\"] { background: #7A2523; border-color: #9E3331; }"
            "QWidget#PreviewCapsule { background: transparent; border: none; }"
            f"QSlider#PreviewPositionSlider::groove:horizontal {{ height: {groove}px; background: #D2CCC7;"
            f" border-radius: {max(1, groove // 2)}px; }}"
            f"QSlider#PreviewPositionSlider::sub-page:horizontal {{ background: #9E3331;"
            f" border-radius: {max(1, groove // 2)}px; }}"
            f"QSlider#PreviewPositionSlider::handle:horizontal {{ background: #EEE9E5; border: 1px solid #CFC6C1;"
            f" width: {handle}px; margin: -{max(3, (handle - groove) // 2)}px 0; border-radius: {handle // 2}px; }}"
            f"QSlider#PreviewVolumeSlider::groove:horizontal {{ height: {vgroove}px;"
            f" background: rgba(208, 201, 196, 42); border-radius: {max(1, vgroove // 2)}px; }}"
            f"QSlider#PreviewVolumeSlider::sub-page:horizontal {{ background: #9E3331;"
            f" border-radius: {max(1, vgroove // 2)}px; }}"
            f"QSlider#PreviewVolumeSlider::handle:horizontal {{ background: #9E3331; border: none;"
            f" width: {vhandle}px; margin: -{max(2, (vhandle - vgroove) // 2 + 1)}px 0;"
            f" border-radius: {vhandle // 2}px; }}"
        )

    def _layout_chrome(self) -> None:
        surface = self._active_canvas()
        width = surface.width()
        height = surface.height()
        if width <= 1 or height <= 1:
            return
        if self.chrome.parentWidget() is not surface:
            self.chrome.setParent(surface)
        self.chrome.setGeometry(0, 0, width, height)
        self.controls.setGeometry(0, 0, width, height)
        scale = self._surface_scale(width, height)
        self._apply_styles(scale)
        s = scale
        pad = max(8, round(14 * s))

        # Top row: title at the left, actions at the right.
        button_h = max(26, round(32 * s))
        gap = max(6, round(8 * s))
        back_w = round(70 * s)
        download_w = round(104 * s)
        quality_w = round(98 * s)
        x = width - pad - back_w
        self.close_button.setGeometry(x, pad, back_w, button_h)
        x -= gap + download_w
        self.download_button.setGeometry(x, pad, download_w, button_h)
        x -= gap + quality_w
        self.quality_button.setGeometry(x, pad, quality_w, button_h)
        right_edge = x if not self.quality_button.isHidden() else self.download_button.x()
        if not self.all_button.isHidden():
            all_w = round(112 * s)
            all_x = (x if not self.quality_button.isHidden() else self.download_button.x()) - gap - all_w
            self.all_button.setGeometry(all_x, pad, all_w, button_h)
            right_edge = all_x
        self.title_label.setGeometry(pad, pad, max(40, right_edge - gap - pad), button_h)
        prompt_lines = getattr(self, "_prompt_lines", 1)
        self.prompt_label.setGeometry(
            pad,
            pad + button_h + round(4 * s),
            max(40, width - pad * 2),
            max(16, round(22 * s)) * max(1, prompt_lines),
        )
        self._elide_title()

        # Bottom bar: scrubber row, then transport (left) and tools (right).
        collapsed = self._collapsed
        row_h = max(34, round(44 * s))
        icon_h = max(28, round(36 * s))
        slider_h = max(14, round(18 * s))
        label_w = round(62 * s)
        bar_h = row_h + slider_h + round(14 * s)
        status_h = max(16, round(20 * s))
        bar_y = height - pad - status_h - bar_h
        self.capsule.setGeometry(0, bar_y, width, bar_h)
        self.capsule.setVisible(not collapsed)
        slider_y = bar_y + round(4 * s)
        self.position_slider.setGeometry(pad + label_w, slider_y, max(1, width - (pad + label_w) * 2), slider_h)
        self.elapsed_label.setGeometry(pad, slider_y, label_w, slider_h)
        self.duration_label.setGeometry(width - pad - label_w, slider_y, label_w, slider_h)
        label_y = slider_y
        label_h = slider_h
        for widget in (self.position_slider, self.elapsed_label, self.duration_label):
            widget.raise_()
            widget.setVisible(not collapsed and (widget is not self.position_slider or self._duration_ms > 0 and not self._is_live))
        if collapsed:
            self.elapsed_label.hide()
            self.duration_label.hide()

        row_y = slider_h + round(8 * s)  # relative to the capsule
        play_d = max(34, round(46 * s))
        play_y = row_y + (row_h - play_d) // 2 - round(2 * s)
        icon_y = row_y + (row_h - icon_h) // 2 - round(2 * s)
        gap = max(4, round(8 * s))
        x = pad
        self.previous_button.setGeometry(x, icon_y, icon_h, icon_h)
        x += icon_h + gap
        self.play_button.setGeometry(x, play_y, play_d, play_d)
        x += play_d + gap
        self.next_button.setGeometry(x, icon_y, icon_h, icon_h)
        x += icon_h + gap * 2
        self.volume_button.setGeometry(x, icon_y, icon_h, icon_h)
        x += icon_h
        self.volume_slider.setGeometry(x, icon_y + round(4 * s), round(92 * s), max(20, icon_h - round(8 * s)))
        right = width - pad
        self.fullscreen_button.setGeometry(right - icon_h, icon_y, icon_h, icon_h)
        right -= icon_h + gap
        self.collapse_button.setGeometry(right - icon_h, icon_y, icon_h, icon_h)
        right -= icon_h + gap
        self.mini_button.setGeometry(right - icon_h, icon_y, icon_h, icon_h)
        right -= icon_h + gap
        speed_w = round(52 * s)
        self.speed_button.setGeometry(right - speed_w, icon_y, speed_w, icon_h)
        icon_px = max(14, round(24 * s))
        for button in (
            self.volume_button, self.previous_button, self.next_button,
            self.fullscreen_button, self.mini_button, self.collapse_button,
            self.expand_button,
        ):
            button.setIconSize(QSize(icon_px, icon_px))
        self.play_button.setIconSize(QSize(max(16, round(30 * s)), max(16, round(30 * s))))
        self.mini_button.setVisible(self.media_mode != "audio")
        self.speed_button.setVisible(not self._is_live)
        self.previous_button.setVisible(len(self._items) > 1)
        self.next_button.setVisible(len(self._items) > 1)

        expand_w = round(46 * s)
        self.expand_button.setGeometry((width - expand_w) // 2, height - pad // 2 - icon_h, expand_w, icon_h)
        self.expand_button.setVisible(collapsed)
        self.expand_button.raise_()
        self._sync_progress_line()
        self.progress_line.setVisible(collapsed)
        self.mini_note.setGeometry(pad, pad * 3, max(1, width - pad * 2), max(1, height - pad * 6))
        self.mini_note.setVisible(self._mini_open)
        self.mini_note.raise_()

        # Status sits where the elapsed time would, with equal left/bottom padding.
        self.status_label.setGeometry(pad, height - pad - status_h, round(300 * s), status_h)
        err_w = min(width - pad * 2, round(520 * s))
        self.error_label.setFixedWidth(err_w)
        self.error_label.adjustSize()
        self.error_label.move((width - self.error_label.width()) // 2, (height - self.error_label.height()) // 2)
        self.audio_title.setGeometry(pad, pad * 3, max(1, width - pad * 2), max(1, height - pad * 6))

        self.chrome.show()
        self.controls.raise_()
        self.status_label.raise_()
        self.error_label.raise_()

    def apply_scale(self, scale: float) -> None:
        self.scale_factor = scale
        self.canvas.setGeometry(0, 0, self.width(), self.height())
        self._layout_chrome()

    def resizeEvent(self, event) -> None:
        self.canvas.setGeometry(0, 0, self.width(), self.height())
        self._layout_chrome()
        super().resizeEvent(event)

    # ----- lifecycle ------------------------------------------------------------

    def before_download(self) -> None:
        if (
            not self._continue_during_download
            and self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        ):
            self.player.pause()

    def close_page(self) -> None:
        self.exit_fullscreen()
        self._resume_after_reopen = (
            self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        )
        # The miniplayer keeps playing while you go elsewhere in Ghostblood.
        if self._stop_on_close and self._resume_after_reopen and not self._mini_open:
            self.player.pause()

    def open_page(self) -> None:
        if (
            self._resume_on_open
            and self._resume_after_reopen
            and not self.media_url.isEmpty()
        ):
            self._start_buffering()
            self.player.play()
        self._resume_after_reopen = False
        self._show_controls(restart_timer=True)
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def clear_media(self) -> None:
        self.exit_fullscreen()
        self.exit_miniplayer()
        self.player.stop()
        self.player.setSource(QUrl())
        self.media_url = QUrl()
        self._stream_url = ""
        self._base_ms = 0
        self._duration_ms = 0
        self._recovery_from_ms = -10_000
        self.stream_completed_check = None  # set by the window: did the stream reach its natural end?
        self._ended = False
        self._last_error = ""
        self._loading = False
        self._clear_error()
        self.set_live(False)
        self._stop_buffering()
        self._sync_time_controls()
        self._set_slider_position(0)
        self._sync_surface()

    def shutdown(self) -> None:
        self.exit_fullscreen()
        self.exit_miniplayer()
        self.miniplayer.hide()
        self.buffer_timer.stop()
        self._hide_timer.stop()
        self.player.stop()
        self.player.setSource(QUrl())
        self.fullscreen_window.hide()
