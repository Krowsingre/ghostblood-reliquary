from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, QSizeF, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QIcon, QKeyEvent, QMouseEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsScene,
    QGraphicsView,
    QLabel,
    QPushButton,
    QSlider,
    QWidget,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem


class InteractiveVideoView(QGraphicsView):
    """Graphics-view video surface with the Reliquary player gestures."""

    pointer_moved = Signal()
    pointer_left = Signal()
    video_clicked = Signal()
    video_double_clicked = Signal()
    wheel_scrolled = Signal(int)

    def __init__(self, scene: QGraphicsScene, parent: QWidget | None = None) -> None:
        super().__init__(scene, parent)
        self.setObjectName("MediaGraphicsView")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setBackgroundBrush(QBrush(QColor("#050505")))
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet("QGraphicsView#MediaGraphicsView { background: #050505; border: none; }")

    def enterEvent(self, event) -> None:
        self.pointer_moved.emit()
        super().enterEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self.pointer_moved.emit()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self.pointer_left.emit()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.video_clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.video_double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta:
            self.wheel_scrolled.emit(delta)
            event.accept()
            return
        super().wheelEvent(event)


class GraphicsVideoCanvas(QWidget):
    """Composited Qt Graphics View video surface.

    QGraphicsVideoItem is an official QMediaPlayer video output and remains in
    Qt's normal graphics/widget composition path, allowing ordinary QWidget
    controls and Ghostblood navigation to sit reliably above the picture.
    """

    pointer_moved = Signal()
    pointer_left = Signal()
    video_clicked = Signal()
    video_double_clicked = Signal()
    wheel_scrolled = Signal(int)
    surface_resized = Signal()

    def __init__(self, parent: QWidget | None = None, *, background: str = "#050505") -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"background: {background};")
        self.scene = QGraphicsScene(self)
        self.scene.setBackgroundBrush(QBrush(QColor(background)))
        self.video_item = QGraphicsVideoItem()
        self.video_item.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        self.scene.addItem(self.video_item)
        self.view = InteractiveVideoView(self.scene, self)
        self.view.setBackgroundBrush(QBrush(QColor(background)))
        self.view.pointer_moved.connect(self.pointer_moved)
        self.view.pointer_left.connect(self.pointer_left)
        self.view.video_clicked.connect(self.video_clicked)
        self.view.video_double_clicked.connect(self.video_double_clicked)
        self.view.wheel_scrolled.connect(self.wheel_scrolled)

    def resizeEvent(self, event) -> None:
        self.view.setGeometry(self.rect())
        width = max(1, self.width())
        height = max(1, self.height())
        size = QSizeF(float(width), float(height))
        self.video_item.setSize(size)
        self.scene.setSceneRect(QRectF(0.0, 0.0, float(width), float(height)))
        self.surface_resized.emit()
        super().resizeEvent(event)


class MediaControlsOverlay(QWidget):
    """Transparent full-surface overlay used while controls are visible."""

    pointer_moved = Signal()
    pointer_left = Signal()
    video_clicked = Signal()
    video_double_clicked = Signal()
    wheel_scrolled = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.video_double_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        delta = event.angleDelta().y()
        if delta:
            self.wheel_scrolled.emit(delta)
            event.accept()
            return
        super().wheelEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        self.pointer_moved.emit()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self.pointer_left.emit()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.video_clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class MediaFullscreenWindow(QWidget):
    """Independent borderless surface used for seamless full-screen playback."""

    exit_requested = Signal()

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("MediaFullscreenWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet("QWidget#MediaFullscreenWindow { background: #050505; }")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.video_widget = GraphicsVideoCanvas(self, background="#050505")
        self.video_widget.setObjectName("MediaFullscreenVideo")

    def show_player_fullscreen(self, host: QWidget | None = None) -> None:
        if host is not None and host.screen() is not None:
            self.move(host.screen().geometry().topLeft())
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def set_controls_visible(self, visible: bool) -> None:
        self.setCursor(Qt.CursorShape.ArrowCursor if visible else Qt.CursorShape.BlankCursor)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in {Qt.Key.Key_Escape, Qt.Key.Key_F11}:
            self.exit_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        self.exit_requested.emit()
        event.ignore()

    def resizeEvent(self, event) -> None:
        self.video_widget.setGeometry(self.rect())
        super().resizeEvent(event)


class MediaMiniPlayerWindow(QWidget):
    """Movable compact playback surface with adjustable window behavior."""

    return_requested = Signal()

    def __init__(self) -> None:
        super().__init__(
            None,
            Qt.WindowType.Window | Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint,
        )
        self.setObjectName("MediaMiniPlayerWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(
            "QWidget#MediaMiniPlayerWindow { background: #090909; border: 1px solid #574A46; }"
        )
        self.setMinimumSize(320, 180)
        self.resize(480, 270)
        self.video_widget = GraphicsVideoCanvas(self, background="#090909")
        self.video_widget.setObjectName("MediaMiniPlayerVideo")
        self.video_widget.view.viewport().installEventFilter(self)
        self._drag_press_global: QPoint | None = None
        self._drag_origin: QPoint | None = None
        self._dragging = False
        self._position_initialized = False
        self._always_on_top = False

    def show_mini(self, host: QWidget | None = None) -> None:
        if not self._position_initialized:
            screen = host.screen() if host is not None else QApplication.primaryScreen()
            if screen is not None:
                available = screen.availableGeometry()
                margin = 24
                self.move(
                    available.right() - self.width() - margin + 1,
                    available.bottom() - self.height() - margin + 1,
                )
            self._position_initialized = True
        self.show()
        self.raise_()
        self.activateWindow()

    def set_always_on_top(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._always_on_top:
            return
        was_visible = self.isVisible()
        geometry = self.geometry()
        self._always_on_top = enabled
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, enabled)
        self.setGeometry(geometry)
        if was_visible:
            self.show()
            self.raise_()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.video_widget.view.viewport():
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._drag_press_global = event.globalPosition().toPoint()
                self._drag_origin = self.pos()
                self._dragging = False
            elif (
                event.type() == QEvent.Type.MouseMove
                and self._drag_press_global is not None
                and self._drag_origin is not None
                and bool(event.buttons() & Qt.MouseButton.LeftButton)
            ):
                current = event.globalPosition().toPoint()
                delta = current - self._drag_press_global
                if self._dragging or delta.manhattanLength() >= QApplication.startDragDistance():
                    self._dragging = True
                    self.move(self._drag_origin + delta)
                    event.accept()
                    return True
            elif event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                dragged = self._dragging
                self._drag_press_global = None
                self._drag_origin = None
                self._dragging = False
                if dragged:
                    event.accept()
                    return True
        return super().eventFilter(watched, event)

    def closeEvent(self, event) -> None:
        self.return_requested.emit()
        event.ignore()

    def resizeEvent(self, event) -> None:
        self.video_widget.setGeometry(self.rect())
        super().resizeEvent(event)


class MediaPlayerPage(QWidget):
    """Reliquary player shared by embedded, mini-player, and full-screen surfaces."""

    CONTROL_HIDE_DELAY_MS = 2500
    MODE_EMBEDDED = "embedded"
    MODE_MINI = "mini"
    MODE_FULLSCREEN = "fullscreen"

    # Canonical player composition measured directly from the approved concept.
    # Geometry is scaled from the video surface rather than the application's
    # global DPI scale so the proportions remain stable at every Windows scale.
    CONCEPT_SURFACE_WIDTH = 1468.0
    CONCEPT_SURFACE_HEIGHT = 795.0

    def __init__(
        self,
        close_callback: Callable[[], None],
        restore_callback: Callable[[], None] | None = None,
    ) -> None:
        super().__init__()
        self.setObjectName("MediaPlayerPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMouseTracking(True)
        self._close_callback = close_callback
        self._restore_callback = restore_callback
        self.current_path: Path | None = None
        self._scale = 1.0
        self._navigation_clearance = 0
        self._duration_ms = 0
        self._last_nonzero_volume = 80
        self._presentation_mode = self.MODE_EMBEDDED
        self._fullscreen_return_mode = self.MODE_EMBEDDED
        self._host_was_visible = True
        self._media_icons: dict[str, QIcon] = {}

        self.video_widget = GraphicsVideoCanvas(self, background="#050505")
        self.video_widget.setObjectName("MediaVideoSurface")
        self.fullscreen_window = MediaFullscreenWindow()
        self.fullscreen_window.exit_requested.connect(self.exit_fullscreen)
        self.mini_window = MediaMiniPlayerWindow()
        self.mini_window.return_requested.connect(self.return_to_embedded)

        for surface in (self.video_widget, self.mini_window.video_widget, self.fullscreen_window.video_widget):
            surface.pointer_moved.connect(self._show_controls_from_motion)
            surface.pointer_left.connect(self._pointer_left_video)
            surface.video_clicked.connect(self.toggle_playback)
            surface.surface_resized.connect(self._active_surface_resized)

        self.controls = MediaControlsOverlay(self.video_widget)
        self.controls.setObjectName("MediaPlayerControlsOverlay")
        self.controls.pointer_moved.connect(self._show_controls_from_motion)
        self.controls.pointer_left.connect(self._pointer_left_video)
        self.controls.video_clicked.connect(self.toggle_playback)
        self.controls.setStyleSheet(
            "QWidget#MediaPlayerControlsOverlay { background: transparent; border: none; }"
            "QLabel { color: #F0E9E4; background: transparent; border: none; }"
            "QPushButton#MediaPlayerIconButton, QPushButton#MediaPlayerPlayButton {"
            " background: transparent; border: none; padding: 0px;"
            "}"
            "QPushButton#MediaPlayerIconButton:hover, QPushButton#MediaPlayerPlayButton:hover {"
            " background: transparent; border: none;"
            "}"
        )

        self.media_title = QLabel("No media selected", self.controls)
        self.media_title.setObjectName("MediaPlayerTitle")
        self.media_title.setWordWrap(True)
        self.media_title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.media_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.status = QLabel("", self.controls)
        self.status.setObjectName("MediaPlayerStatus")
        self.status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.status.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.control_capsule = QWidget(self.controls)
        self.control_capsule.setObjectName("MediaControlCapsule")
        self.control_capsule.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.control_capsule.setMouseTracking(True)

        self.volume_button = QPushButton("", self.control_capsule)
        self.volume_button.setObjectName("MediaPlayerIconButton")
        self.volume_button.setToolTip("Mute")
        self.volume_button.clicked.connect(self.toggle_mute)

        self.volume_slider = QSlider(Qt.Orientation.Horizontal, self.control_capsule)
        self.volume_slider.setObjectName("MediaVolumeSlider")
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(80)
        self.volume_slider.setToolTip("Volume")
        self.volume_slider.valueChanged.connect(self._volume_changed)
        self.volume_slider.sliderPressed.connect(self._hold_controls_open)
        self.volume_slider.sliderReleased.connect(self._restart_controls_timer)

        self.previous_button = QPushButton("", self.control_capsule)
        self.previous_button.setObjectName("MediaPlayerIconButton")
        self.previous_button.setToolTip("Back 10 seconds")
        self.previous_button.clicked.connect(lambda: self._seek_relative(-10_000))

        self.play_button = QPushButton("", self.control_capsule)
        self.play_button.setObjectName("MediaPlayerPlayButton")
        self.play_button.setToolTip("Play")
        self.play_button.clicked.connect(self.toggle_playback)

        self.next_button = QPushButton("", self.control_capsule)
        self.next_button.setObjectName("MediaPlayerIconButton")
        self.next_button.setToolTip("Forward 10 seconds")
        self.next_button.clicked.connect(lambda: self._seek_relative(10_000))

        self.mini_button = QPushButton("", self.control_capsule)
        self.mini_button.setObjectName("MediaPlayerIconButton")
        self.mini_button.setToolTip("Open Mini Player")
        self.mini_button.clicked.connect(self.toggle_mini_player)

        self.fullscreen_button = QPushButton("", self.control_capsule)
        self.fullscreen_button.setObjectName("MediaPlayerIconButton")
        self.fullscreen_button.setToolTip("Full Screen")
        self.fullscreen_button.clicked.connect(self.toggle_fullscreen)

        self.position_slider = QSlider(Qt.Orientation.Horizontal, self.controls)
        self.position_slider.setObjectName("MediaPositionSlider")
        self.position_slider.setRange(0, 0)
        self.position_slider.sliderMoved.connect(self._seek)
        self.position_slider.sliderPressed.connect(self._hold_controls_open)
        self.position_slider.sliderReleased.connect(self._restart_controls_timer)

        self.elapsed_label = QLabel("0:00", self.controls)
        self.elapsed_label.setObjectName("MediaElapsedTime")
        self.elapsed_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.duration_label = QLabel("0:00", self.controls)
        self.duration_label.setObjectName("MediaDurationTime")
        self.duration_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.duration_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.mini_settings = QWidget(self.mini_window.video_widget)
        self.mini_settings.setObjectName("MediaMiniSettings")
        self.mini_settings.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.mini_settings.setMouseTracking(True)
        self.mini_settings.setStyleSheet(
            "QWidget#MediaMiniSettings { background: rgba(18, 17, 17, 224); border: 1px solid rgba(116, 99, 92, 205); border-radius: 7px; }"
            "QLabel { color: #F0E9E4; background: transparent; border: none; }"
            "QPushButton { color: #F0E9E4; background: transparent; border: none; padding: 2px 5px; }"
            "QPushButton:checked { background: rgba(111, 33, 31, 170); border-radius: 4px; }"
            "QSlider::groove:horizontal { height: 4px; background: #B8B0AB; border-radius: 2px; }"
            "QSlider::sub-page:horizontal { background: #8B302E; border-radius: 2px; }"
            "QSlider::handle:horizontal { background: #F0E9E4; width: 10px; margin: -3px 0; border-radius: 5px; }"
        )
        self.opacity_label = QLabel("Opacity 100%", self.mini_settings)
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal, self.mini_settings)
        self.opacity_slider.setRange(35, 100)
        self.opacity_slider.setValue(100)
        self.opacity_slider.setToolTip("Mini-player opacity")
        self.opacity_slider.valueChanged.connect(self._mini_opacity_changed)
        self.opacity_slider.sliderPressed.connect(self._hold_controls_open)
        self.opacity_slider.sliderReleased.connect(self._restart_controls_timer)
        self.pin_button = QPushButton("Always on Top", self.mini_settings)
        self.pin_button.setCheckable(True)
        self.pin_button.setToolTip("Keep Mini Player above other windows")
        self.pin_button.toggled.connect(self.mini_window.set_always_on_top)

        self.player: QMediaPlayer | None = None
        self.audio_output: QAudioOutput | None = None

        self._controls_hide_timer = QTimer(self)
        self._controls_hide_timer.setSingleShot(True)
        self._controls_hide_timer.setInterval(self.CONTROL_HIDE_DELAY_MS)
        self._controls_hide_timer.timeout.connect(self._hide_controls_if_idle)

        self._interactive_control_widgets = (
            self.control_capsule,
            self.volume_button,
            self.volume_slider,
            self.previous_button,
            self.play_button,
            self.next_button,
            self.mini_button,
            self.fullscreen_button,
            self.position_slider,
            self.mini_settings,
            self.opacity_label,
            self.opacity_slider,
            self.pin_button,
        )
        for widget in self._interactive_control_widgets:
            widget.setMouseTracking(True)
            widget.installEventFilter(self)

        self._sync_play_icon(QMediaPlayer.PlaybackState.StoppedState)
        self._sync_volume_icon()
        self._sync_presentation_controls()
        self.controls.hide()
        self.mini_settings.hide()

    def configure_visual_assets(self, asset_root: Path) -> None:
        """Load the approved player-control assets extracted from the locked concept."""
        root = Path(asset_root) / "player"
        names = {
            "play": "media_play.png",
            "pause": "media_pause.png",
            "previous": "media_previous.png",
            "next": "media_next.png",
            "volume": "media_volume.png",
            "mute": "media_mute.png",
            "mini": "media_mini.png",
            "fullscreen": "media_fullscreen.png",
        }
        self._media_icons = {
            key: QIcon(str(root / filename))
            for key, filename in names.items()
            if (root / filename).is_file()
        }
        self._apply_static_media_icons()
        if self.player is not None:
            self._sync_play_icon(self.player.playbackState())
        else:
            self._sync_play_icon(QMediaPlayer.PlaybackState.StoppedState)
        self._sync_volume_icon()
        self._sync_presentation_controls()
        self._layout_controls_for_surface(self._active_surface())

    def _apply_static_media_icons(self) -> None:
        if "previous" in self._media_icons:
            self.previous_button.setIcon(self._media_icons["previous"])
        if "next" in self._media_icons:
            self.next_button.setIcon(self._media_icons["next"])
        if "mini" in self._media_icons:
            self.mini_button.setIcon(self._media_icons["mini"])
        if "fullscreen" in self._media_icons:
            self.fullscreen_button.setIcon(self._media_icons["fullscreen"])

    def eventFilter(self, watched, event) -> bool:
        if watched in self._interactive_control_widgets and event.type() in {
            QEvent.Type.Enter,
            QEvent.Type.MouseMove,
            QEvent.Type.HoverMove,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.MouseButtonRelease,
            QEvent.Type.Wheel,
        }:
            self._show_controls(restart_timer=True)
        return super().eventFilter(watched, event)

    @property
    def presentation_mode(self) -> str:
        return self._presentation_mode

    @property
    def fullscreen_open(self) -> bool:
        return self._presentation_mode == self.MODE_FULLSCREEN

    @property
    def mini_player_open(self) -> bool:
        return self._presentation_mode == self.MODE_MINI

    def is_detached(self) -> bool:
        return self._presentation_mode in {self.MODE_MINI, self.MODE_FULLSCREEN}

    def _active_surface(self) -> GraphicsVideoCanvas:
        if self._presentation_mode == self.MODE_FULLSCREEN:
            return self.fullscreen_window.video_widget
        if self._presentation_mode == self.MODE_MINI:
            return self.mini_window.video_widget
        return self.video_widget

    def _host_window(self) -> QWidget | None:
        host = self.window()
        if host is self.fullscreen_window or host is self.mini_window:
            return None
        return host

    def _ensure_player(self) -> QMediaPlayer:
        if self.player is None:
            self.player = QMediaPlayer(self)
            self.audio_output = QAudioOutput(self)
            self.audio_output.setVolume(self.volume_slider.value() / 100.0)
            self.player.setAudioOutput(self.audio_output)
            self.player.setVideoOutput(self.video_widget.video_item)
            self.player.durationChanged.connect(self._duration_changed)
            self.player.positionChanged.connect(self._position_changed)
            self.player.playbackStateChanged.connect(self._state_changed)
            self.player.errorOccurred.connect(lambda _error, message: self.status.setText(message))
        return self.player

    def _switch_video_output(self, surface: GraphicsVideoCanvas) -> None:
        player = self._ensure_player()
        if player.videoOutput() is not surface.video_item:
            player.setVideoOutput(surface.video_item)

    def open_file(self, path: Path) -> None:
        self.unload()
        self.current_path = Path(path)
        self.media_title.setText(self.current_path.stem)
        self.status.setText("")
        self._presentation_mode = self.MODE_EMBEDDED
        player = self._ensure_player()
        self._switch_video_output(self.video_widget)
        player.setSource(QUrl.fromLocalFile(str(self.current_path)))
        player.play()
        self._attach_controls_to(self.video_widget)
        self._sync_presentation_controls()
        self._show_controls(restart_timer=True)

    def toggle_playback(self) -> None:
        player = self._ensure_player()
        if player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            player.pause()
        else:
            player.play()

    def stop(self) -> None:
        if self.player is not None:
            self.player.stop()
        self.position_slider.setValue(0)
        self._update_time_labels(0)

    def unload(self, *, restore_host: bool = True) -> None:
        self._controls_hide_timer.stop()
        self.controls.hide()
        self.mini_settings.hide()
        was_fullscreen = self.fullscreen_open
        self.fullscreen_window.hide()
        self.fullscreen_window.set_controls_visible(True)
        self.mini_window.hide()
        self._presentation_mode = self.MODE_EMBEDDED
        self._fullscreen_return_mode = self.MODE_EMBEDDED
        self._attach_controls_to(self.video_widget)
        if self.player is not None:
            self.player.stop()
            self.player.setVideoOutput(self.video_widget.video_item)
            self.player.setSource(QUrl())
        if was_fullscreen and restore_host:
            self._restore_host_window()
        self.position_slider.setRange(0, 0)
        self.position_slider.setValue(0)
        self._duration_ms = 0
        self.current_path = None
        self.media_title.setText("No media selected")
        self.status.setText("")
        self._update_time_labels(0)
        self._sync_presentation_controls()

    def shutdown(self) -> None:
        self.unload(restore_host=False)
        self.fullscreen_window.hide()
        self.mini_window.hide()
        self.fullscreen_window.deleteLater()
        self.mini_window.deleteLater()

    def close_player(self) -> None:
        self.unload()
        self._close_callback()

    def _seek(self, position: int) -> None:
        if self.player is not None:
            self.player.setPosition(max(0, min(int(position), self._duration_ms or int(position))))

    def _seek_relative(self, delta_ms: int) -> None:
        if self.player is None:
            return
        target = self.player.position() + int(delta_ms)
        if self._duration_ms > 0:
            target = min(target, self._duration_ms)
        self.player.setPosition(max(0, target))
        self._restart_controls_timer()

    def _duration_changed(self, duration: int) -> None:
        self._duration_ms = max(0, int(duration))
        self.position_slider.setRange(0, self._duration_ms)
        position = self.player.position() if self.player is not None else 0
        self._update_time_labels(position)

    def _position_changed(self, position: int) -> None:
        if not self.position_slider.isSliderDown():
            self.position_slider.setValue(position)
        self._update_time_labels(position)

    @staticmethod
    def _format_time(milliseconds: int) -> str:
        total_seconds = max(0, int(milliseconds) // 1000)
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        if hours:
            return f"{hours}:{minutes:02d}:{seconds:02d}"
        return f"{minutes}:{seconds:02d}"

    def _update_time_labels(self, position: int) -> None:
        self.elapsed_label.setText(self._format_time(position))
        self.duration_label.setText(self._format_time(self._duration_ms))

    def _state_changed(self, state) -> None:
        self._sync_play_icon(state)

    def _sync_play_icon(self, state) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        key = "pause" if playing else "play"
        if key in self._media_icons:
            self.play_button.setIcon(self._media_icons[key])
        else:
            self.play_button.setIcon(QIcon())
        self.play_button.setToolTip("Pause" if playing else "Play")

    def _volume_changed(self, value: int) -> None:
        value = max(0, min(100, int(value)))
        if value > 0:
            self._last_nonzero_volume = value
        if self.audio_output is not None:
            self.audio_output.setVolume(value / 100.0)
            self.audio_output.setMuted(value == 0)
        self._sync_volume_icon()

    def toggle_mute(self) -> None:
        if self.audio_output is None:
            self._ensure_player()
        if self.audio_output is None:
            return
        muted = self.audio_output.isMuted() or self.volume_slider.value() == 0
        if muted:
            restore = max(1, self._last_nonzero_volume)
            self.volume_slider.setValue(restore)
            self.audio_output.setMuted(False)
        else:
            if self.volume_slider.value() > 0:
                self._last_nonzero_volume = self.volume_slider.value()
            self.audio_output.setMuted(True)
        self._sync_volume_icon()
        self._restart_controls_timer()

    def _sync_volume_icon(self) -> None:
        muted = self.volume_slider.value() == 0 or bool(
            self.audio_output is not None and self.audio_output.isMuted()
        )
        key = "mute" if muted else "volume"
        if key in self._media_icons:
            self.volume_button.setIcon(self._media_icons[key])
        else:
            self.volume_button.setIcon(QIcon())
        self.volume_button.setToolTip("Unmute" if muted else "Mute")

    def _sync_presentation_controls(self) -> None:
        self.mini_button.setToolTip(
            "Return to Reliquary" if self._presentation_mode == self.MODE_MINI else "Open Mini Player"
        )
        self.fullscreen_button.setToolTip(
            "Exit Full Screen" if self._presentation_mode == self.MODE_FULLSCREEN else "Full Screen"
        )
        self._apply_static_media_icons()

    def toggle_mini_player(self) -> None:
        if self._presentation_mode == self.MODE_MINI:
            self.return_to_embedded()
            return
        self.enter_mini_player()

    def enter_mini_player(self) -> None:
        if self.current_path is None:
            return
        if self._presentation_mode == self.MODE_FULLSCREEN:
            self._leave_fullscreen_for(self.MODE_MINI)
            return
        if self._presentation_mode == self.MODE_MINI:
            return
        self._presentation_mode = self.MODE_MINI
        self._switch_video_output(self.mini_window.video_widget)
        self._attach_controls_to(self.mini_window.video_widget)
        self._sync_presentation_controls()
        self.mini_window.show_mini(self._host_window())
        self._show_controls(restart_timer=True)

    def return_to_embedded(self) -> None:
        if self._presentation_mode == self.MODE_FULLSCREEN:
            self._fullscreen_return_mode = self.MODE_EMBEDDED
            self.exit_fullscreen()
            return
        if self._presentation_mode != self.MODE_MINI:
            return
        self.mini_window.hide()
        self._presentation_mode = self.MODE_EMBEDDED
        self._switch_video_output(self.video_widget)
        self._attach_controls_to(self.video_widget)
        self._sync_presentation_controls()
        if callable(self._restore_callback):
            self._restore_callback()
        host = self._host_window()
        if host is not None and not host.isVisible():
            host.show()
        self._show_controls(restart_timer=True)

    def toggle_fullscreen(self) -> None:
        if self._presentation_mode == self.MODE_FULLSCREEN:
            self.exit_fullscreen()
        else:
            self.enter_fullscreen()

    def enter_fullscreen(self) -> None:
        if self.current_path is None or self._presentation_mode == self.MODE_FULLSCREEN:
            return
        host = self._host_window()
        self._host_was_visible = bool(host is not None and host.isVisible())
        self._fullscreen_return_mode = self._presentation_mode
        if self._presentation_mode == self.MODE_MINI:
            self.mini_window.hide()
        self._presentation_mode = self.MODE_FULLSCREEN
        self._switch_video_output(self.fullscreen_window.video_widget)
        self._attach_controls_to(self.fullscreen_window.video_widget)
        self._sync_presentation_controls()
        self.fullscreen_window.show_player_fullscreen(host)
        self._show_controls(restart_timer=True)
        if host is not None and host.isVisible():
            QTimer.singleShot(0, host.hide)

    def exit_fullscreen(self) -> None:
        if self._presentation_mode != self.MODE_FULLSCREEN:
            return
        self._leave_fullscreen_for(self._fullscreen_return_mode)

    def _leave_fullscreen_for(self, target_mode: str) -> None:
        target_mode = self.MODE_MINI if target_mode == self.MODE_MINI else self.MODE_EMBEDDED
        host = self._host_window()
        self.fullscreen_window.set_controls_visible(True)
        if target_mode == self.MODE_MINI:
            self._presentation_mode = self.MODE_MINI
            self._switch_video_output(self.mini_window.video_widget)
            self._attach_controls_to(self.mini_window.video_widget)
            self._restore_host_window()
            self.mini_window.show_mini(host)
        else:
            self._presentation_mode = self.MODE_EMBEDDED
            self._switch_video_output(self.video_widget)
            self._attach_controls_to(self.video_widget)
            self._restore_host_window()
            if callable(self._restore_callback):
                self._restore_callback()
        self._sync_presentation_controls()
        self.fullscreen_window.hide()
        self._show_controls(restart_timer=True)

    def _restore_host_window(self) -> None:
        host = self._host_window()
        if host is None:
            return
        if self._host_was_visible and not host.isVisible():
            host.show()
        if host.isVisible():
            host.raise_()
            host.activateWindow()

    def _mini_opacity_changed(self, value: int) -> None:
        value = max(35, min(100, int(value)))
        self.opacity_label.setText(f"Opacity {value}%")
        self.mini_window.setWindowOpacity(value / 100.0)
        self._restart_controls_timer()

    def _show_controls_from_motion(self) -> None:
        self._show_controls(restart_timer=True)

    def _show_controls(self, *, restart_timer: bool) -> None:
        if self.current_path is None:
            return
        self.controls.show()
        self.controls.raise_()
        if self._presentation_mode == self.MODE_MINI:
            self.mini_settings.show()
            self.mini_settings.raise_()
        else:
            self.mini_settings.hide()
        if self._presentation_mode == self.MODE_FULLSCREEN:
            self.fullscreen_window.set_controls_visible(True)
        if restart_timer and not self._control_is_being_dragged():
            self._controls_hide_timer.start(self.CONTROL_HIDE_DELAY_MS)

    def _pointer_left_video(self) -> None:
        self._controls_hide_timer.stop()
        if not self.controls.underMouse() and not self.mini_settings.underMouse():
            self._hide_controls()

    def _control_is_being_dragged(self) -> bool:
        return any(
            slider.isSliderDown()
            for slider in (self.position_slider, self.volume_slider, self.opacity_slider)
        )

    def _hold_controls_open(self) -> None:
        self._controls_hide_timer.stop()
        self._show_controls(restart_timer=False)

    def _restart_controls_timer(self) -> None:
        self._show_controls(restart_timer=True)

    def _hide_controls(self) -> None:
        self.controls.hide()
        self.mini_settings.hide()
        if self._presentation_mode == self.MODE_FULLSCREEN:
            self.fullscreen_window.set_controls_visible(False)

    def _hide_controls_if_idle(self) -> None:
        if self._control_is_being_dragged():
            self._controls_hide_timer.start(self.CONTROL_HIDE_DELAY_MS)
            return
        self._hide_controls()

    def _attach_controls_to(self, surface: GraphicsVideoCanvas) -> None:
        if self.controls.parentWidget() is not surface:
            self.controls.setParent(surface)
        self._layout_controls_for_surface(surface)

    def _active_surface_resized(self) -> None:
        surface = self.sender()
        if surface is self._active_surface():
            self._layout_controls_for_surface(self._active_surface())
        if surface is self.mini_window.video_widget:
            self._layout_mini_settings()

    def _apply_concept_control_styles(self, scale: float, capsule_height: int) -> None:
        capsule_radius = max(12, capsule_height // 2)
        self.control_capsule.setStyleSheet(
            "QWidget#MediaControlCapsule {"
            " background: rgba(17, 16, 16, 224);"
            " border: 1px solid rgba(116, 99, 92, 205);"
            f" border-radius: {capsule_radius}px;"
            "}"
        )

        position_groove = max(1, round(3.0 * scale))
        position_handle = max(7, round(17.0 * scale))
        position_margin = -max(3, (position_handle - position_groove) // 2)
        self.position_slider.setStyleSheet(
            "QSlider#MediaPositionSlider::groove:horizontal {"
            f" height: {position_groove}px; background: #D2CCC7; border-radius: {max(1, position_groove // 2)}px;"
            "}"
            "QSlider#MediaPositionSlider::sub-page:horizontal {"
            f" background: #9E3331; border-radius: {max(1, position_groove // 2)}px;"
            "}"
            "QSlider#MediaPositionSlider::handle:horizontal {"
            f" background: #EEE9E5; border: 1px solid #CFC6C1; width: {position_handle}px;"
            f" margin: {position_margin}px 0; border-radius: {max(3, position_handle // 2)}px;"
            "}"
        )

        volume_groove = max(2, round(5.0 * scale))
        volume_handle = max(4, round(7.0 * scale))
        volume_margin = -max(2, (volume_handle - volume_groove) // 2 + 1)
        self.volume_slider.setStyleSheet(
            "QSlider#MediaVolumeSlider::groove:horizontal {"
            f" height: {volume_groove}px; background: rgba(208, 201, 196, 42); border-radius: {max(1, volume_groove // 2)}px;"
            "}"
            "QSlider#MediaVolumeSlider::sub-page:horizontal {"
            f" background: #9E3331; border-radius: {max(1, volume_groove // 2)}px;"
            "}"
            "QSlider#MediaVolumeSlider::handle:horizontal {"
            f" background: #9E3331; border: none; width: {volume_handle}px;"
            f" margin: {volume_margin}px 0; border-radius: {max(2, volume_handle // 2)}px;"
            "}"
        )

    def _layout_controls_for_surface(self, surface: GraphicsVideoCanvas) -> None:
        if surface.width() <= 0 or surface.height() <= 0:
            return
        if surface is self.mini_window.video_widget:
            self._layout_mini_player_controls(surface)
            return

        width = surface.width()
        height = surface.height()
        self.controls.setGeometry(0, 0, width, height)

        scale = min(
            width / self.CONCEPT_SURFACE_WIDTH,
            height / self.CONCEPT_SURFACE_HEIGHT,
        )
        scale = max(0.20, scale)
        design_width = self.CONCEPT_SURFACE_WIDTH * scale
        design_height = self.CONCEPT_SURFACE_HEIGHT * scale
        offset_x = (width - design_width) / 2.0
        offset_y = (height - design_height) / 2.0

        def rect(x: float, y: float, w: float, h: float) -> tuple[int, int, int, int]:
            return (
                round(offset_x + x * scale),
                round(offset_y + y * scale),
                max(1, round(w * scale)),
                max(1, round(h * scale)),
            )

        # Approved upper-left media title. Long titles naturally wrap into a
        # second line, as shown in the locked concept.
        self.media_title.setGeometry(*rect(40, 38, 650, 92))
        self.status.setGeometry(*rect(940, 39, 470, 34))

        title_font = self.media_title.font()
        title_font.setFamily("Georgia")
        title_font.setPixelSize(max(11, round(27 * scale)))
        self.media_title.setFont(title_font)
        status_font = self.status.font()
        status_font.setFamily("Georgia")
        status_font.setPixelSize(max(9, round(14 * scale)))
        self.status.setFont(status_font)

        # Floating capsule placement and dimensions measured from the concept.
        capsule_rect = rect(392, 570, 684, 98)
        self.control_capsule.setGeometry(*capsule_rect)
        capsule_w = capsule_rect[2]
        capsule_h = capsule_rect[3]
        self._apply_concept_control_styles(scale, capsule_h)

        def capsule_rect_at(x: float, y: float, w: float, h: float) -> tuple[int, int, int, int]:
            return (
                round(x * scale),
                round(y * scale),
                max(1, round(w * scale)),
                max(1, round(h * scale)),
            )

        self.volume_button.setGeometry(*capsule_rect_at(28, 31, 38, 38))
        self.volume_slider.setGeometry(*capsule_rect_at(76, 36, 82, 28))
        self.previous_button.setGeometry(*capsule_rect_at(218, 30, 40, 40))
        self.play_button.setGeometry(*capsule_rect_at(296, 9, 80, 80))
        self.next_button.setGeometry(*capsule_rect_at(424, 30, 40, 40))
        self.mini_button.setGeometry(*capsule_rect_at(516, 27, 44, 44))
        self.fullscreen_button.setGeometry(*capsule_rect_at(607, 28, 42, 42))

        self.volume_button.setIconSize(QSize(max(12, round(34 * scale)), max(12, round(34 * scale))))
        self.previous_button.setIconSize(QSize(max(12, round(34 * scale)), max(12, round(34 * scale))))
        self.next_button.setIconSize(QSize(max(12, round(34 * scale)), max(12, round(34 * scale))))
        self.mini_button.setIconSize(QSize(max(13, round(39 * scale)), max(13, round(39 * scale))))
        self.fullscreen_button.setIconSize(QSize(max(13, round(38 * scale)), max(13, round(38 * scale))))
        self.play_button.setIconSize(QSize(max(30, round(80 * scale)), max(30, round(80 * scale))))

        # Thin full-width timeline with time labels beneath it.
        self.position_slider.setGeometry(*rect(55, 704, 1358, 24))
        self.elapsed_label.setGeometry(*rect(55, 736, 120, 30))
        self.duration_label.setGeometry(*rect(1293, 736, 120, 30))

        time_font = self.elapsed_label.font()
        time_font.setFamily("Georgia")
        time_font.setPixelSize(max(9, round(19 * scale)))
        for label in (self.elapsed_label, self.duration_label):
            label.setFont(time_font)

        self.control_capsule.raise_()
        self.position_slider.raise_()
        self.elapsed_label.raise_()
        self.duration_label.raise_()
        self.media_title.raise_()
        self.status.raise_()
        self.controls.raise_()

    def _layout_mini_player_controls(self, surface: GraphicsVideoCanvas) -> None:
        """Compact derivative of the approved layout for the small detached window."""
        width = surface.width()
        height = surface.height()
        self.controls.setGeometry(0, 0, width, height)
        margin = max(8, round(width * 0.025))

        title_font = self.media_title.font()
        title_font.setFamily("Georgia")
        title_font.setPixelSize(max(10, round(width * 0.030)))
        self.media_title.setFont(title_font)
        self.media_title.setGeometry(margin, margin, max(80, width - margin * 2), max(24, round(height * 0.18)))
        self.status.setGeometry(0, 0, 0, 0)

        capsule_w = min(width - margin * 2, max(260, round(width * 0.78)))
        capsule_h = max(44, round(capsule_w / 6.98))
        capsule_x = (width - capsule_w) // 2
        timeline_y = height - max(34, round(height * 0.13))
        capsule_y = max(margin + 26, timeline_y - capsule_h - max(10, round(height * 0.05)))
        self.control_capsule.setGeometry(capsule_x, capsule_y, capsule_w, capsule_h)
        local_scale = capsule_h / 98.0
        self._apply_concept_control_styles(max(0.45, local_scale), capsule_h)

        def cgeom(x: float, y: float, w: float, h: float) -> tuple[int, int, int, int]:
            sx = capsule_w / 684.0
            sy = capsule_h / 98.0
            return (round(x * sx), round(y * sy), max(1, round(w * sx)), max(1, round(h * sy)))

        self.volume_button.setGeometry(*cgeom(28, 31, 38, 38))
        self.volume_slider.setGeometry(*cgeom(76, 36, 82, 28))
        self.previous_button.setGeometry(*cgeom(218, 30, 40, 40))
        self.play_button.setGeometry(*cgeom(296, 9, 80, 80))
        self.next_button.setGeometry(*cgeom(424, 30, 40, 40))
        self.mini_button.setGeometry(*cgeom(516, 27, 44, 44))
        self.fullscreen_button.setGeometry(*cgeom(607, 28, 42, 42))

        small_icon = max(14, round(capsule_h * 0.35))
        for button in (self.volume_button, self.previous_button, self.next_button, self.mini_button, self.fullscreen_button):
            button.setIconSize(QSize(small_icon, small_icon))
        play_icon = max(30, round(capsule_h * 0.80))
        self.play_button.setIconSize(QSize(play_icon, play_icon))

        slider_h = max(14, round(height * 0.055))
        self.position_slider.setGeometry(margin, timeline_y, max(40, width - margin * 2), slider_h)
        label_y = timeline_y + slider_h - 1
        time_font = self.elapsed_label.font()
        time_font.setFamily("Georgia")
        time_font.setPixelSize(max(9, round(width * 0.026)))
        self.elapsed_label.setFont(time_font)
        self.duration_label.setFont(time_font)
        self.elapsed_label.setGeometry(margin, label_y, 72, 20)
        self.duration_label.setGeometry(width - margin - 72, label_y, 72, 20)
        for widget in (
            self.control_capsule,
            self.position_slider,
            self.elapsed_label,
            self.duration_label,
            self.media_title,
            self.controls,
        ):
            widget.raise_()
        self._layout_mini_settings()

    def _layout_mini_settings(self) -> None:
        surface = self.mini_window.video_widget
        if surface.width() <= 0 or surface.height() <= 0:
            return
        margin = 9
        panel_h = 34
        panel_w = min(286, max(210, surface.width() - margin * 2))
        self.mini_settings.setGeometry(
            max(margin, surface.width() - panel_w - margin), margin, panel_w, panel_h
        )
        label_w = 82
        pin_w = 96
        gap = 6
        self.opacity_label.setGeometry(8, 5, label_w, 24)
        slider_x = self.opacity_label.x() + self.opacity_label.width() + gap
        slider_w = max(44, panel_w - slider_x - pin_w - gap - 8)
        self.opacity_slider.setGeometry(slider_x, 5, slider_w, 24)
        self.pin_button.setGeometry(
            self.opacity_slider.x() + self.opacity_slider.width() + gap,
            5,
            pin_w,
            24,
        )
        self.mini_settings.raise_()

    def set_navigation_clearance(self, _height: int) -> None:
        """Compatibility hook: graphics video composes normally under navigation."""
        self._navigation_clearance = 0
        if self._presentation_mode == self.MODE_EMBEDDED:
            self.video_widget.setGeometry(self.rect())
            self._layout_controls_for_surface(self.video_widget)

    def apply_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        self.video_widget.setGeometry(self.rect())
        if self._presentation_mode == self.MODE_EMBEDDED:
            self._layout_controls_for_surface(self.video_widget)
