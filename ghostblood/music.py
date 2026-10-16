from __future__ import annotations

import re
from pathlib import Path
from time import monotonic

from .id3_reader import ID3NoHeaderError, read_id3_text_frames

from PySide6.QtCore import QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import QPushButton, QWidget


def _scaled(value: int, scale: float) -> int:
    return max(1, round(value * scale))


def _filename_title(path: Path) -> str:
    title = path.stem.replace("_", " ").strip()
    title = re.sub(r"^gbr\s+\d+\s+", "", title, flags=re.IGNORECASE)
    title = re.sub(r"\s+", " ", title).strip()
    return title or "Ghostblood Reliquary"


def _track_metadata(path: Path) -> tuple[int | None, str]:
    """Read the embedded numeric track number and title, with safe fallbacks."""
    fallback = _filename_title(path)
    try:
        tags = read_id3_text_frames(path)
    except (OSError, ID3NoHeaderError, ValueError):
        return None, fallback

    title = tags.get("TIT2") or fallback

    number: int | None = None
    raw = tags.get("TRCK", "").split("/", 1)[0].strip()
    if raw:
        try:
            parsed = int(raw)
        except ValueError:
            parsed = 0
        if parsed > 0:
            number = parsed
    return number, title




class MusicControlButton(QPushButton):
    """Transport control for the current compact music player."""

    PREVIOUS = "previous"
    PLAY_PAUSE = "play-pause"
    NEXT = "next"

    _LABELS = {
        PREVIOUS: "Previous",
        PLAY_PAUSE: "Play",
        NEXT: "Next",
    }

    def __init__(self, role: str, parent: QWidget | None = None) -> None:
        super().__init__(self._LABELS.get(role, ""), parent)
        self.role = role
        self._scale = 1.0
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setObjectName("MusicControlButton")
        self.setFlat(True)
        self._text_visible = True

    def set_visual_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        font = QFont("Georgia")
        font.setPixelSize(max(9, round(14 * self._scale)))
        font.setWeight(QFont.Weight.Normal)
        self.setFont(font)
        self.setStyleSheet(
            """
            QPushButton#MusicControlButton {
                color: #E7E0DB;
                background: transparent;
                border: none;
                padding: 0px;
            }
            QPushButton#MusicControlButton:hover,
            QPushButton#MusicControlButton:focus {
                color: #FFF7F1;
            }
            QPushButton#MusicControlButton:pressed {
                color: #B95B56;
            }
            QPushButton#MusicControlButton:disabled {
                color: #817B76;
            }
            """
        )

    def set_text_visible(self, visible: bool) -> None:
        self._text_visible = bool(visible)
        if not self._text_visible:
            self.setText("")
        elif self.role == self.PLAY_PAUSE:
            self.setText("Play")
        else:
            self.setText(self._LABELS.get(self.role, ""))

    def set_playing(self, playing: bool) -> None:
        if self._text_visible:
            self.setText("Pause" if playing else "Play")
        else:
            self.setText("")
        self.setToolTip("Pause" if playing else "Play")


class MusicTitleMarquee(QWidget):
    """Clipped, automatically scrolling title display for the music player."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MusicTitleMarquee")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._scale = 1.0
        self._text = ""
        self._offset = 0.0
        self._pause_ticks = 34
        self._timer = QTimer(self)
        self._timer.setInterval(35)
        self._timer.timeout.connect(self._advance)
        self._progress = 0.0

    @property
    def text(self) -> str:
        return self._text

    def set_text(self, text: str) -> None:
        self._text = text.strip()
        self._offset = 0.0
        self._pause_ticks = 34
        self.update()
        self._sync_timer()

    def set_visual_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        self._offset = 0.0
        self._pause_ticks = 34
        self.update()
        self._sync_timer()

    def set_progress(self, progress: float) -> None:
        self._progress = min(1.0, max(0.0, float(progress)))
        self.update()

    def _font(self) -> QFont:
        font = QFont("Georgia")
        font.setPixelSize(max(9, round(14 * self._scale)))
        font.setWeight(QFont.Weight.Normal)
        font.setCapitalization(QFont.Capitalization.MixedCase)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.0)
        return font

    def _text_width(self) -> int:
        return QFontMetrics(self._font()).horizontalAdvance(self._text)

    def _sync_timer(self) -> None:
        should_run = self.isVisible() and bool(self._text) and self._text_width() > self.width()
        if should_run and not self._timer.isActive():
            self._timer.start()
        elif not should_run and self._timer.isActive():
            self._timer.stop()

    def _advance(self) -> None:
        if not self._text:
            return
        width = self._text_width()
        if width <= self.width():
            self._timer.stop()
            self._offset = 0.0
            self.update()
            return
        if self._pause_ticks > 0:
            self._pause_ticks -= 1
            return
        self._offset += max(0.55, 0.85 * self._scale)
        gap = max(32, _scaled(44, self._scale))
        if self._offset >= width + gap:
            self._offset = 0.0
            self._pause_ticks = 24
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._sync_timer()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setClipRect(self.rect())
        font = self._font()
        painter.setFont(font)
        metrics = QFontMetrics(font)
        baseline = round((self.height() - metrics.height()) / 2 + metrics.ascent())
        text_width = metrics.horizontalAdvance(self._text)

        base_pen = QColor("#EEE7E2")
        progress_pen = QColor("#A58A4A")

        if text_width <= self.width():
            text_x = round((self.width() - text_width) / 2.0)

            def draw_centered(pen: QColor) -> None:
                painter.setPen(pen)
                painter.drawText(text_x, baseline, self._text)

            draw_centered(base_pen)
            progress_width = text_width * self._progress
            if progress_width > 0:
                painter.save()
                painter.setClipRect(
                    QRectF(float(text_x), 0.0, float(progress_width), float(self.height()))
                )
                draw_centered(progress_pen)
                painter.restore()
            return

        gap = max(32, _scaled(44, self._scale))
        x = -round(self._offset)

        def draw_scrolling(pen: QColor) -> None:
            painter.setPen(pen)
            painter.drawText(x, baseline, self._text)
            painter.drawText(x + text_width + gap, baseline, self._text)

        draw_scrolling(base_pen)
        progress_width = self.width() * self._progress
        if progress_width > 0:
            painter.save()
            painter.setClipRect(
                QRectF(0.0, 0.0, float(progress_width), float(self.height()))
            )
            draw_scrolling(progress_pen)
            painter.restore()



class MiniBarBase(QWidget):
    """The compact dark bar shared by the music player and the queue display.

    Previous and Next sections flank a centre title area. Subclasses supply the
    three buttons and the scrolling title; this class owns only the look.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scale = 1.0
        self._texture = QPixmap()

    def set_texture(self, texture_path: Path) -> None:
        self._texture = QPixmap(str(texture_path))
        self.update()

    def _layout_bar(self, scale: float, previous_button, center_button, next_button, marquee) -> None:
        self._scale = max(0.5, float(scale))
        bar_height = max(1, self.height())
        side_width = _scaled(92, self._scale)
        side_width = min(side_width, max(1, self.width() // 3))
        center_x = side_width
        center_width = max(1, self.width() - side_width * 2)

        previous_button.setGeometry(0, 0, side_width, bar_height)
        center_button.setGeometry(center_x, 0, center_width, bar_height)
        next_button.setGeometry(center_x + center_width, 0, side_width, bar_height)
        for button in (previous_button, center_button, next_button):
            button.set_visual_scale(self._scale)
            button.set_text_visible(False)

        marquee_inset = _scaled(14, self._scale)
        marquee.setGeometry(
            center_x + marquee_inset,
            _scaled(4, self._scale),
            max(1, center_width - marquee_inset * 2),
            max(1, bar_height - _scaled(8, self._scale)),
        )
        marquee.set_visual_scale(self._scale)
        marquee.raise_()
        center_button.raise_()
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(0.8, 0.8, self.width() - 1.6, self.height() - 1.6)
        radius = max(6.0, 8.0 * self._scale)
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        gradient.setColorAt(0.0, QColor("#302F2E"))
        gradient.setColorAt(0.52, QColor("#282726"))
        gradient.setColorAt(1.0, QColor("#1F1F1E"))
        painter.fillPath(path, QBrush(gradient))
        if not self._texture.isNull():
            painter.save()
            painter.setClipPath(path)
            painter.setOpacity(0.20)
            painter.drawTiledPixmap(rect.toRect(), self._texture)
            painter.restore()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#5B5551"), max(1.0, self._scale)))
        painter.drawPath(path)

        side_width = _scaled(92, self._scale)
        side_width = min(side_width, max(1, self.width() // 3))
        separator_pen = QPen(QColor(112, 105, 99, 155), max(1.0, self._scale))
        painter.setPen(separator_pen)
        top = _scaled(7, self._scale)
        bottom = self.height() - _scaled(7, self._scale)
        painter.drawLine(side_width, top, side_width, bottom)
        painter.drawLine(self.width() - side_width, top, self.width() - side_width, bottom)

        accent = QColor("#8E3431")
        painter.setPen(QPen(accent, max(1.0, self._scale)))
        cy = round(self.height() / 2.0)
        for x, direction in (
            (round(side_width / 2.0), 1),
            (self.width() - round(side_width / 2.0), -1),
        ):
            arm = _scaled(9, self._scale)
            painter.drawLine(x, cy, x + direction * arm, cy)
            diamond = _scaled(3, self._scale)
            painter.drawLine(x, cy - diamond, x + direction * diamond, cy)
            painter.drawLine(x + direction * diamond, cy, x, cy + diamond)


class MusicMiniPlayer(MiniBarBase):
    """Password-unlocked, title-forward player for the packaged Reliquary OST.

    The visible interface uses one compact bar: icon-only Previous and Next
    sections flank a clickable title marquee that toggles Play and Pause.
    """

    error_message = Signal(str)

    def __init__(self, ost_root: Path | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MusicMiniPlayer")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._scale = 1.0
        self._texture = QPixmap()
        self._tracks: tuple[Path, ...] = ()
        self._track_titles: dict[Path, str] = {}
        self._track_numbers: dict[Path, int | None] = {}
        self._current_index = 0
        self._loaded_index: int | None = None
        self._handling_end = False
        self._duration_ms = 0
        self._reported_position_ms = 0.0
        self._rendered_position_ms = 0.0
        self._position_anchor_time = monotonic()
        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(16)
        self._progress_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._progress_timer.timeout.connect(self._update_progress)

        self.audio_output = QAudioOutput(self)
        self.audio_output.setVolume(0.65)
        self.player = QMediaPlayer(self)
        self.player.setAudioOutput(self.audio_output)
        self.player.playbackStateChanged.connect(self._playback_state_changed)
        self.player.mediaStatusChanged.connect(self._media_status_changed)
        self.player.errorOccurred.connect(self._player_error)
        self.player.positionChanged.connect(self._position_changed)
        self.player.durationChanged.connect(self._duration_changed)

        self.previous_button = MusicControlButton(MusicControlButton.PREVIOUS, self)
        self.play_button = MusicControlButton(MusicControlButton.PLAY_PAUSE, self)
        self.next_button = MusicControlButton(MusicControlButton.NEXT, self)
        for button in (self.previous_button, self.play_button, self.next_button):
            button.set_text_visible(False)
        self.track_marquee = MusicTitleMarquee(self)

        self.previous_button.setToolTip("Previous")
        self.play_button.setToolTip("Play")
        self.next_button.setToolTip("Next")
        self.previous_button.clicked.connect(self.previous_track)
        self.play_button.clicked.connect(self.toggle_playback)
        self.next_button.clicked.connect(self.next_track)

        if ost_root is not None:
            self.set_ost_root(ost_root)
        self._sync_controls()

    @property
    def tracks(self) -> tuple[Path, ...]:
        return self._tracks

    @property
    def current_index(self) -> int:
        return self._current_index

    @property
    def current_title(self) -> str:
        if not self._tracks:
            return ""
        path = self._tracks[self._current_index % len(self._tracks)]
        return self._track_titles.get(path, _filename_title(path))

    def set_ost_root(self, ost_root: Path) -> None:
        try:
            candidates = [
                path.resolve() for path in ost_root.glob("*.mp3") if path.is_file()
            ]
        except OSError:
            candidates = []

        metadata = {path: _track_metadata(path) for path in candidates}
        tracks = tuple(
            sorted(
                candidates,
                key=lambda path: (
                    metadata[path][0] is None,
                    metadata[path][0] if metadata[path][0] is not None else 10**9,
                    path.name.casefold(),
                ),
            )
        )
        self.player.stop()
        self.player.setSource(QUrl())
        self._tracks = tracks
        self._track_numbers = {path: metadata[path][0] for path in tracks}
        self._track_titles = {path: metadata[path][1] for path in tracks}
        self._current_index = 0
        self._loaded_index = None
        self._duration_ms = 0
        self._reset_progress_clock(0.0)
        self._update_title()
        self.track_marquee.set_progress(0.0)
        self._sync_controls()

    def apply_scale(self, scale: float) -> None:
        self._layout_bar(
            scale,
            self.previous_button,
            self.play_button,
            self.next_button,
            self.track_marquee,
        )

    def marquee_bar_rect(self) -> QRectF:
        return QRectF(0.0, 0.0, float(self.width()), float(self.height()))

    def focus_target(self) -> QWidget:
        return self.play_button

    def toggle_playback(self) -> None:
        if not self._tracks:
            self.error_message.emit("The Ghostblood Reliquary OST is unavailable.")
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
            return
        if self._loaded_index != self._current_index:
            self._load_current()
        self.player.play()

    def previous_track(self) -> None:
        if not self._tracks:
            return
        position_getter = getattr(self.player, "position", None)
        position = max(0, int(position_getter())) if callable(position_getter) else 0
        if self._loaded_index == self._current_index and position > 1200:
            setter = getattr(self.player, "setPosition", None)
            if callable(setter):
                setter(0)
            self._reset_progress_clock(0.0)
            self.track_marquee.set_progress(0.0)
            return

        was_playing = (
            self.player.playbackState()
            == QMediaPlayer.PlaybackState.PlayingState
        )
        self._current_index = (self._current_index - 1) % len(self._tracks)
        self._update_title()
        self._load_current()
        if was_playing:
            self.player.play()

    def next_track(self) -> None:
        if not self._tracks:
            return
        was_playing = (
            self.player.playbackState()
            == QMediaPlayer.PlaybackState.PlayingState
        )
        self._current_index = (self._current_index + 1) % len(self._tracks)
        self._update_title()
        self._load_current()
        if was_playing:
            self.player.play()

    def _update_title(self) -> None:
        self.track_marquee.set_text(self.current_title)

    def _reset_progress_clock(self, position_ms: float = 0.0) -> None:
        position = max(0.0, float(position_ms))
        self._reported_position_ms = position
        self._rendered_position_ms = position
        self._position_anchor_time = monotonic()

    def _estimated_position_ms(self) -> float:
        position = self._reported_position_ms
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            position += max(0.0, monotonic() - self._position_anchor_time) * 1000.0
            position = max(position, self._rendered_position_ms)
        if self._duration_ms > 0:
            position = min(position, float(self._duration_ms))
        return max(0.0, position)

    def _update_progress(self) -> None:
        duration = max(0, int(self._duration_ms))
        if duration <= 0:
            self.track_marquee.set_progress(0.0)
            return
        position = self._estimated_position_ms()
        self._rendered_position_ms = position
        self.track_marquee.set_progress(min(1.0, position / duration))


    def _load_current(self) -> None:
        if not self._tracks:
            return
        self._current_index %= len(self._tracks)
        self._update_title()
        self._duration_ms = 0
        self._reset_progress_clock(0.0)
        self.track_marquee.set_progress(0.0)
        self.player.setSource(QUrl.fromLocalFile(str(self._tracks[self._current_index])))
        self._loaded_index = self._current_index

    def _position_changed(self, position: int) -> None:
        reported = max(0.0, float(position))
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            # Backend position notifications can lag slightly behind the smooth
            # clock. Never let a routine update pull the visible progress back.
            reported = max(reported, self._rendered_position_ms)
        self._reported_position_ms = reported
        self._position_anchor_time = monotonic()
        self._update_progress()

    def _duration_changed(self, duration: int) -> None:
        self._duration_ms = max(0, int(duration))
        self._update_progress()

    def _playback_state_changed(self, state: QMediaPlayer.PlaybackState) -> None:
        playing = state == QMediaPlayer.PlaybackState.PlayingState
        self.play_button.set_playing(playing)
        current = max(0.0, float(self.player.position()))
        if playing:
            self._reported_position_ms = max(current, self._rendered_position_ms)
            self._position_anchor_time = monotonic()
            if not self._progress_timer.isActive():
                self._progress_timer.start()
        else:
            self._progress_timer.stop()
            self._reset_progress_clock(current)
        self._update_progress()

    def _media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if status != QMediaPlayer.MediaStatus.EndOfMedia or self._handling_end:
            return
        self._handling_end = True
        try:
            if self._tracks:
                self._current_index = (self._current_index + 1) % len(self._tracks)
                self._update_title()
                self._load_current()
                self.player.play()
        finally:
            self._handling_end = False
        self._duration_ms = 0
        self._reset_progress_clock(0.0)

    def _player_error(self, *_args) -> None:
        message = self.player.errorString().strip()
        self.error_message.emit(message or "The Ghostblood Reliquary OST could not be played.")

    def _sync_controls(self) -> None:
        enabled = bool(self._tracks)
        for button in (self.previous_button, self.play_button, self.next_button):
            button.setEnabled(enabled)
        self.play_button.set_playing(False)
        self._progress_timer.stop()
        self._reset_progress_clock(0.0)
        self.track_marquee.set_progress(0.0)
        self._update_title()

    def shutdown(self) -> None:
        self._progress_timer.stop()
        self.player.stop()
        self._duration_ms = 0
        self._reset_progress_clock(0.0)
        self.track_marquee.set_progress(0.0)
        self.player.setSource(QUrl())


class QueueMiniBar(MiniBarBase):
    """The download queue shown in the music bar's place.

    It reuses the bar's look and controls: Previous and Next browse the queued
    items, the title scrolls "2 of 3 - title - status", and pressing the title
    removes the shown item while it is still waiting.
    """

    previous_requested = Signal()
    next_requested = Signal()
    remove_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("QueueMiniBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.previous_button = MusicControlButton(MusicControlButton.PREVIOUS, self)
        self.title_button = MusicControlButton(MusicControlButton.PLAY_PAUSE, self)
        self.next_button = MusicControlButton(MusicControlButton.NEXT, self)
        for button in (self.previous_button, self.title_button, self.next_button):
            button.set_text_visible(False)
        self.track_marquee = MusicTitleMarquee(self)
        self.previous_button.setToolTip("Previous in queue")
        self.next_button.setToolTip("Next in queue")
        self.previous_button.clicked.connect(self.previous_requested.emit)
        self.next_button.clicked.connect(self.next_requested.emit)
        self.title_button.clicked.connect(self.remove_requested.emit)

    def set_entry(self, text: str, *, removable: bool, browsable: bool) -> None:
        self.track_marquee.set_text(text)
        self.title_button.setEnabled(removable)
        self.title_button.setToolTip("Remove from queue" if removable else "")
        self.title_button.setCursor(
            Qt.CursorShape.PointingHandCursor if removable else Qt.CursorShape.ArrowCursor
        )
        self.previous_button.setEnabled(browsable)
        self.next_button.setEnabled(browsable)

    def apply_scale(self, scale: float) -> None:
        self._layout_bar(
            scale,
            self.previous_button,
            self.title_button,
            self.next_button,
            self.track_marquee,
        )
