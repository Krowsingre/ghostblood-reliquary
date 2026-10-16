from __future__ import annotations

from PySide6.QtCore import QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QKeyEvent
from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QLabel, QPushButton, QWidget

from .config import APP_NAME







class PreviewFullscreenWindow(QWidget):
    """Borderless full-screen surface used only by Preview."""

    play_requested = Signal()
    download_requested = Signal()
    exit_requested = Signal()
    close_preview_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("PreviewFullscreenWindow")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowTitle(f"{APP_NAME} Preview")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.video_widget = QVideoWidget(self)
        self.video_widget.setObjectName("PreviewFullscreenVideo")
        self.video_widget.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)

        self.audio_surface = QLabel("", self)
        self.audio_surface.setObjectName("PreviewFullscreenAudioSurface")
        self.audio_surface.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.control_bar = QWidget(self)
        self.control_bar.setObjectName("PreviewFullscreenControls")
        self.control_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.preview_button = QPushButton("Preview", self.control_bar)
        self.preview_button.setObjectName("PreviewControlButton")
        self.preview_button.clicked.connect(self.play_requested)

        self.download_button = QPushButton("Download", self.control_bar)
        self.download_button.setObjectName("PreviewControlButton")
        self.download_button.setProperty("primary", True)
        self.download_button.clicked.connect(self.download_requested)

        self.fullscreen_button = QPushButton("Exit Full Screen", self.control_bar)
        self.fullscreen_button.setObjectName("PreviewControlButton")
        self.fullscreen_button.clicked.connect(self.exit_requested)

        self.close_button = QPushButton("Close", self.control_bar)
        self.close_button.setObjectName("PreviewControlButton")
        self.close_button.clicked.connect(self.close_preview_requested)

        self._mode = "video"

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        is_audio = mode == "audio"
        self.audio_surface.setVisible(is_audio)
        self.video_widget.setVisible(not is_audio)
        if is_audio:
            self.audio_surface.raise_()
        self.control_bar.raise_()

    def set_preview_text(self, text: str) -> None:
        self.preview_button.setText(text)

    def set_preview_enabled(self, enabled: bool) -> None:
        self.preview_button.setEnabled(enabled)

    def set_download_enabled(self, enabled: bool) -> None:
        self.download_button.setEnabled(enabled)

    def set_download_text(self, text: str) -> None:
        self.download_button.setText(text)

    def show_preview_fullscreen(self) -> None:
        self.showFullScreen()
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() in {Qt.Key.Key_Escape, Qt.Key.Key_F11}:
            self.exit_requested.emit()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Space:
            self.play_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:
        self.exit_requested.emit()
        event.ignore()

    def resizeEvent(self, event) -> None:
        width = self.width()
        height = self.height()
        pad = max(10, round(min(width, height) * 0.014))
        controls_height = max(54, round(height * 0.075))
        media_height = max(1, height - controls_height - pad * 3)

        media_rect = QRect(pad, pad, max(1, width - pad * 2), media_height)
        self.video_widget.setGeometry(media_rect)
        self.audio_surface.setGeometry(media_rect)
        self.control_bar.setGeometry(
            pad,
            media_rect.bottom() + pad + 1,
            max(1, width - pad * 2),
            controls_height,
        )

        gap = max(8, round(width * 0.008))
        button_height = max(36, min(46, controls_height - 14))
        widths = [118, 118, 148, 94]
        scaled_widths = [max(82, round(value * min(1.35, width / 1280))) for value in widths]
        total = sum(scaled_widths) + gap * 3
        x = max(0, (self.control_bar.width() - total) // 2)
        y = max(0, (controls_height - button_height) // 2)
        for button, button_width in zip(
            (
                self.preview_button,
                self.download_button,
                self.fullscreen_button,
                self.close_button,
            ),
            scaled_widths,
        ):
            button.setGeometry(x, y, button_width, button_height)
            x += button_width + gap

        self.control_bar.raise_()
        super().resizeEvent(event)


class PreviewPage(QWidget):
    """Minimal original-source audio/video Preview page."""

    prepare_requested = Signal()
    download_requested = Signal()
    close_requested = Signal()
    error_reported = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PreviewPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.scale_factor = 1.0
        self.media_url = QUrl()
        self.media_mode = "video"
        self._loading = False
        self._buffering = False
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

        self.media_backdrop = QWidget(self)
        self.media_backdrop.setObjectName("PreviewMediaBackdrop")
        self.media_backdrop.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.video_widget = QVideoWidget(self)
        self.video_widget.setObjectName("PreviewVideo")
        self.video_widget.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)

        # The audio surface deliberately contains no label or status copy.
        self.placeholder = QLabel("", self)
        self.placeholder.setObjectName("PreviewAudioSurface")
        self.placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)

        default_audio_device = QMediaDevices.defaultAudioOutput()
        self.audio_output = QAudioOutput(default_audio_device, self)
        self.audio_output.setMuted(False)
        self.audio_output.setVolume(0.80)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.setVideoOutput(self.video_widget)
        self.player.playbackStateChanged.connect(self._playback_state_changed)
        self.player.mediaStatusChanged.connect(self._media_status_changed)
        self.player.errorOccurred.connect(self._player_error)

        self.control_bar = QWidget(self)
        self.control_bar.setObjectName("PreviewControls")
        self.control_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.primary_button = QPushButton("Preview", self.control_bar)
        self.primary_button.setObjectName("PreviewControlButton")
        self.primary_button.clicked.connect(self._primary_clicked)

        self.download_button = QPushButton("Download", self.control_bar)
        self.download_button.setObjectName("PreviewControlButton")
        self.download_button.setProperty("primary", True)
        self.download_button.clicked.connect(self.download_requested)

        self.fullscreen_button = QPushButton("Full Screen", self.control_bar)
        self.fullscreen_button.setObjectName("PreviewControlButton")
        self.fullscreen_button.clicked.connect(self.toggle_fullscreen)
        self.fullscreen_button.setEnabled(False)

        self.close_button = QPushButton("Close", self.control_bar)
        self.close_button.setObjectName("PreviewControlButton")
        self.close_button.clicked.connect(self.close_requested)

        self.buffer_timer = QTimer(self)
        self.buffer_timer.setInterval(360)
        self.buffer_timer.timeout.connect(self._advance_buffering_text)

        self.fullscreen_window = PreviewFullscreenWindow(self)
        self.fullscreen_window.play_requested.connect(self._primary_clicked)
        self.fullscreen_window.download_requested.connect(self.download_requested)
        self.fullscreen_window.exit_requested.connect(self.exit_fullscreen)
        self.fullscreen_window.close_preview_requested.connect(self.close_requested)

    @property
    def fullscreen_open(self) -> bool:
        return self._fullscreen_open

    @property
    def last_error(self) -> str:
        return self._last_error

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
        enabled = not active
        self.download_button.setEnabled(enabled)
        self.fullscreen_window.set_download_enabled(enabled)

    def set_live(self, is_live: bool) -> None:
        self._is_live = bool(is_live)
        text = "Record" if self._is_live else "Download"
        self.download_button.setText(text)
        self.fullscreen_window.set_download_text(text)

    def set_loading(self, loading: bool, status: str = "Preparing preview") -> None:
        self._loading = loading
        self._progress_text = status
        if loading:
            self._start_buffering()
            self.fullscreen_button.setEnabled(False)
        else:
            self._stop_buffering()
            if self.media_url.isEmpty():
                self._set_preview_button("Preview", True)
                self.fullscreen_button.setEnabled(False)

    def set_progress_text(self, text: str) -> None:
        # Resolver details are retained for diagnostics but intentionally not
        # displayed on the minimal Preview screen.
        self._progress_text = text

    def set_stream(self, url: str, mode: str) -> None:
        self.media_url = QUrl(url)
        self.media_mode = mode
        self._last_error = ""
        self.player.stop()
        self.player.setVideoOutput(
            self.fullscreen_window.video_widget if self._fullscreen_open else self.video_widget
        )
        self.player.setSource(self.media_url)
        self._sync_media_surface()
        self.fullscreen_button.setEnabled(True)
        self._loading = False
        self._start_buffering()
        self.player.play()

    def set_error(self, message: str) -> None:
        self._loading = False
        self._last_error = str(message or "Preview unavailable")
        self.media_url = QUrl()
        self.player.stop()
        self.player.setSource(QUrl())
        self.set_live(False)
        self.exit_fullscreen()
        self._stop_buffering()
        self._sync_media_surface()
        self.fullscreen_button.setEnabled(False)
        self._set_preview_button("Preview", True)
        self.error_reported.emit(self._last_error)

    def _primary_clicked(self) -> None:
        if self._loading:
            return
        if self.media_url.isEmpty():
            self.set_loading(True, "Resolving original source")
            self.prepare_requested.emit()
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self._start_buffering()
            self.player.play()

    def _playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        if self.media_url.isEmpty():
            return
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self._stop_buffering("Pause")
        elif state == QMediaPlayer.PlaybackState.PausedState:
            self._stop_buffering("Preview")
        elif not self._loading and not self._buffering:
            self._set_preview_button("Preview", True)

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
            self.set_error(self.player.errorString() or "Preview unavailable")
            return
        if status in {
            QMediaPlayer.MediaStatus.LoadedMedia,
            QMediaPlayer.MediaStatus.BufferedMedia,
        }:
            if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self._stop_buffering("Pause")
            elif not self._loading:
                self._stop_buffering("Preview")
        elif status == QMediaPlayer.MediaStatus.EndOfMedia:
            self._stop_buffering("Preview")

    def _player_error(self, _error, message: str) -> None:
        if message:
            self.set_error(message)

    def _start_buffering(self) -> None:
        self._buffering = True
        self._buffer_frame = 0
        self._advance_buffering_text()
        if not self.buffer_timer.isActive():
            self.buffer_timer.start()
        self._set_preview_enabled(False)

    def _advance_buffering_text(self) -> None:
        if not self._buffering:
            return
        dots = "." * ((self._buffer_frame % 3) + 1)
        self._buffer_frame += 1
        self._set_preview_button(f"Buffering{dots}", False)

    def _stop_buffering(self, text: str | None = None) -> None:
        self._buffering = False
        self.buffer_timer.stop()
        if text is None:
            text = (
                "Pause"
                if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
                else "Preview"
            )
        self._set_preview_button(text, True)

    def _set_preview_enabled(self, enabled: bool) -> None:
        self.primary_button.setEnabled(enabled)
        self.fullscreen_window.set_preview_enabled(enabled)

    def _set_preview_button(self, text: str, enabled: bool) -> None:
        self.primary_button.setText(text)
        self.primary_button.setEnabled(enabled)
        self.fullscreen_window.set_preview_text(text)
        self.fullscreen_window.set_preview_enabled(enabled)

    def _sync_media_surface(self) -> None:
        is_audio = self.media_mode == "audio"
        self.placeholder.setVisible(is_audio)
        self.video_widget.setVisible(not is_audio)
        self.fullscreen_window.set_mode(self.media_mode)
        self.media_backdrop.lower()
        self.video_widget.raise_()
        if is_audio:
            self.placeholder.raise_()
        self.control_bar.raise_()

    def toggle_fullscreen(self) -> None:
        if self._fullscreen_open:
            self.exit_fullscreen()
        else:
            self.enter_fullscreen()

    def enter_fullscreen(self) -> None:
        if self.media_url.isEmpty() or self._fullscreen_open:
            return
        self._fullscreen_open = True
        self.fullscreen_window.set_mode(self.media_mode)
        self.fullscreen_window.set_preview_text(self.primary_button.text())
        self.fullscreen_window.set_preview_enabled(self.primary_button.isEnabled())
        self.fullscreen_window.set_download_enabled(not self._download_active)
        self.fullscreen_window.set_download_text(
            "Record" if self._is_live else "Download"
        )
        self.player.setVideoOutput(self.fullscreen_window.video_widget)
        self.fullscreen_window.show_preview_fullscreen()

    def exit_fullscreen(self) -> None:
        if not self._fullscreen_open:
            return
        self._fullscreen_open = False
        self.fullscreen_window.hide()
        self.player.setVideoOutput(self.video_widget)
        self._sync_media_surface()

    def before_download(self) -> None:
        if (
            not self._continue_during_download
            and self.player.playbackState()
            == QMediaPlayer.PlaybackState.PlayingState
        ):
            self.player.pause()

    def close_page(self) -> None:
        self.exit_fullscreen()
        self._resume_after_reopen = (
            self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        )
        if self._stop_on_close and self._resume_after_reopen:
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

    def clear_media(self) -> None:
        self.exit_fullscreen()
        self.player.stop()
        self.player.setSource(QUrl())
        self.media_url = QUrl()
        self._last_error = ""
        self._loading = False
        self.set_live(False)
        self._stop_buffering("Preview")
        self._sync_media_surface()
        self.fullscreen_button.setEnabled(False)

    def shutdown(self) -> None:
        self.exit_fullscreen()
        self.buffer_timer.stop()
        self.player.stop()
        self.player.setSource(QUrl())
        self.fullscreen_window.hide()

    def apply_scale(self, scale: float) -> None:
        self.scale_factor = scale
        width = self.width()
        height = self.height()
        pad = max(10, round(14 * scale))
        controls_height = max(46, round(52 * scale))
        media_height = max(1, height - controls_height - pad * 3)

        media_rect = QRect(
            pad,
            pad,
            max(1, width - pad * 2),
            media_height,
        )
        self.media_backdrop.setGeometry(media_rect)
        self.video_widget.setGeometry(media_rect)
        self.placeholder.setGeometry(media_rect)
        self.control_bar.setGeometry(
            pad,
            media_rect.bottom() + pad + 1,
            max(1, width - pad * 2),
            controls_height,
        )

        gap = max(7, round(8 * scale))
        button_height = max(32, round(36 * scale))
        button_widths = [round(value * scale) for value in (112, 112, 126, 84)]
        total_width = sum(button_widths) + gap * 3
        x = max(0, (self.control_bar.width() - total_width) // 2)
        y = max(0, (controls_height - button_height) // 2)
        for button, button_width in zip(
            (
                self.primary_button,
                self.download_button,
                self.fullscreen_button,
                self.close_button,
            ),
            button_widths,
        ):
            button.setGeometry(x, y, button_width, button_height)
            x += button_width + gap

        self._sync_media_surface()

    def resizeEvent(self, event) -> None:
        self.apply_scale(self.scale_factor)
        super().resizeEvent(event)

