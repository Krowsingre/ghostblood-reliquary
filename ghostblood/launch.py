from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QParallelAnimationGroup,
    QPauseAnimation,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSequentialAnimationGroup,
    QThread,
    QTimer,
    Property,
    Qt,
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
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QGraphicsOpacityEffect,
    QLabel,
    QPushButton,
    QWidget,
)

from .config import WINDOW
from .chrome import BodySurface, TitleControlButton
from .function_bar import (
    FunctionBarSurface,
    media_choice_radio_metrics,
    paint_media_choice_radio_node,
    reliquary_font,
)
from .profile_updates import refresh_bundled_profile, set_bundled_profile_root
from .startup_bootstrap import StartupBootstrapError, perform_startup_bootstrap
from .version import FOOTER_VERSION
from .runtime_setup import (
    InitialSetupProgress,
    assess_initial_setup,
    pending_optional_setup,
    perform_tolerant_setup,
    record_existing_initial_setup_state,
)



class StartupRuntimeWorker(QThread):
    """Prepare the current Ghostblood product state before Home is exposed."""

    stage_started = Signal(int, int)
    progress_changed = Signal(int)
    stage_completed = Signal(int)
    completed = Signal(object)
    setup_issues = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        paths,
        parent: QWidget | None = None,
        *,
        install_initial_components: bool = True,
        offer_optional_tools: bool = True,
    ) -> None:
        super().__init__(parent)
        self.paths = paths
        self.offer_optional_tools = bool(offer_optional_tools)
        self.install_initial_components = bool(install_initial_components)

    def run(self) -> None:
        current_stage = ""

        def report(stage: str, value: int) -> None:
            nonlocal current_stage
            windows = {
                "storage": (3, 10),
                "cleanup": (10, 18),
                "runtime": (18, 60),
                "profiles": (60, 70),
                "dependencies": (70, 72),
            }
            if stage != current_stage:
                floor, ceiling = windows.get(stage, (max(3, value - 1), max(value, value + 1)))
                self.stage_started.emit(floor, ceiling)
                current_stage = stage
            self.progress_changed.emit(value)

        try:
            set_bundled_profile_root(Path(self.paths.packaged_data) / "bundled")
            result = perform_startup_bootstrap(self.paths, progress=report)
            self.stage_completed.emit(72)

            profiles_file = self.paths.profiles / "profiles.json"
            assessment = assess_initial_setup(self.paths.app_data, profiles_file)
            self.stage_started.emit(72, 94)
            if assessment.complete:
                record_existing_initial_setup_state(self.paths.app_data, assessment)
                self.progress_changed.emit(94)
                ready_handlers = assessment.ready_handlers
            elif not self.install_initial_components:
                # Automated GUI smoke/screenshot modes deliberately exercise the
                # application shell without downloading first-run network
                # components into the test machine's real application-data tree.
                self.progress_changed.emit(94)
                ready_handlers = assessment.ready_handlers
            else:
                def setup_progress(progress: InitialSetupProgress) -> None:
                    mapped = 72 + round(max(0.0, min(100.0, progress.percent)) * 0.22)
                    self.progress_changed.emit(min(94, mapped))

                # A missing or failed download never stops the app opening:
                # each component installs on its own and problems are shown
                # as a notice after Home appears, with Retry or Continue.
                try:
                    # Only yt-dlp is needed before Home. FFmpeg, Deno and
                    # gallery-dl are offered after Home is showing.
                    if "yt-dlp" in assessment.ready_handlers:
                        setup = None
                        ready_handlers = assessment.ready_handlers
                    else:
                        setup = perform_tolerant_setup(
                            self.paths.app_data,
                            profiles_file,
                            progress_callback=setup_progress,
                            only=("yt-dlp",),
                        )
                        ready_handlers = setup.ready_handlers
                    if setup is not None and setup.failures:
                        self.setup_issues.emit(setup)
                    elif self.offer_optional_tools:
                        offer = pending_optional_setup(
                            self.paths.app_data,
                            profiles_file,
                            core_ready="yt-dlp" in ready_handlers,
                        )
                        if offer.failures:
                            self.setup_issues.emit(offer)
                except Exception:
                    ready_handlers = assess_initial_setup(
                        self.paths.app_data, profiles_file
                    ).ready_handlers
                self.progress_changed.emit(94)

            if self.install_initial_components and "yt-dlp" in ready_handlers:
                # A first install came from the copy shipped with the app, so
                # look for a newer yt-dlp once. Offline or failed: keep it.
                attempted = False
                try:
                    attempted = refresh_bundled_profile(self.paths.app_data) is not None
                except Exception:
                    attempted = True
                if attempted:
                    # Re-check after every attempt, failed ones included, so the
                    # UI never trusts a stale "yt-dlp is ready" answer.
                    try:
                        ready_handlers = assess_initial_setup(
                            self.paths.app_data, profiles_file
                        ).ready_handlers
                    except Exception:
                        pass

            self.stage_completed.emit(94)
            self.completed.emit(ready_handlers)
        except StartupBootstrapError as exc:
            detail = str(exc)
            if exc.diagnostic_file is not None:
                detail += f"\nStartup diagnostic: {exc.diagnostic_file}"
            self.failed.emit(detail)
        except Exception as exc:  # startup must fail visibly rather than disappear
            self.failed.emit(str(exc) or exc.__class__.__name__)


class LaunchOrnament(QWidget):
    """Transparent launch artwork with optional runtime tinting."""

    def __init__(
        self,
        path: Path,
        parent: QWidget | None = None,
        *,
        tint: QColor | None = None,
    ) -> None:
        super().__init__(parent)
        self._pixmap = QPixmap(str(path))
        self._tint = tint
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, _event) -> None:
        if self._pixmap.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        scaled = self._pixmap.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        if self._tint is not None:
            tinted = QPixmap(scaled.size())
            tinted.fill(Qt.GlobalColor.transparent)
            tint_painter = QPainter(tinted)
            tint_painter.drawPixmap(0, 0, scaled)
            tint_painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            tint_painter.fillRect(tinted.rect(), self._tint)
            tint_painter.end()
            scaled = tinted
        painter.drawPixmap(
            (self.width() - scaled.width()) // 2,
            (self.height() - scaled.height()) // 2,
            scaled,
        )


class LaunchDivider(QWidget):
    """Coded Reliquary divider, allowing layout spacing to remain independent."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scale = 1.0
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_visual_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        center = self.width() / 2.0
        y = self.height() / 2.0
        gap = 12.0 * self._scale
        painter.setPen(QPen(QColor(105, 92, 82, 165), max(0.7, 0.75 * self._scale)))
        painter.drawLine(QPoint(round(4 * self._scale), round(y)), QPoint(round(center - gap), round(y)))
        painter.drawLine(QPoint(round(center + gap), round(y)), QPoint(round(self.width() - 4 * self._scale), round(y)))

        size = max(2.5, 3.4 * self._scale)
        diamond = QPainterPath()
        diamond.moveTo(center, y - size)
        diamond.lineTo(center + size, y)
        diamond.lineTo(center, y + size)
        diamond.lineTo(center - size, y)
        diamond.closeSubpath()
        painter.setBrush(QColor(94, 25, 24, 125))
        painter.setPen(QPen(QColor(146, 67, 59, 185), max(0.7, 0.8 * self._scale)))
        painter.drawPath(diamond)


class LaunchTitleBar(QWidget):
    """Transparent launch close overlay. No visible OS/title bar is rendered."""

    def __init__(
        self,
        data_root: Path,
        host_window: QWidget,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._data_root = Path(data_root)
        self._host_window = host_window
        self._scale = 1.0
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        self.close_button = TitleControlButton(TitleControlButton.CLOSE, self)
        self.close_button.setToolTip("Close")
        self.close_button.clicked.connect(self._host_window.close)

    def set_visual_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        self._layout_children()

    def _layout_children(self) -> None:
        if self.width() <= 0 or self.height() <= 0:
            return
        height = max(1, round(WINDOW.title_bar_height * self._scale))
        button_width = max(1, round(48 * self._scale))
        self.close_button.setGeometry(
            self.width() - round(50 * self._scale),
            0,
            button_width,
            height,
        )
        self.close_button.raise_()

    def resizeEvent(self, event) -> None:
        self._layout_children()
        super().resizeEvent(event)

    def paintEvent(self, _event) -> None:
        # Intentionally empty. The launch screen has no visible OS/title bar.
        return


class LaunchProgressBar(FunctionBarSurface):
    """Progress-only launch bar built from the locked v2 progress assets."""

    ready_reached = Signal()
    flavor_index_changed = Signal(int)

    # All progress assets share one native coordinate system and are composed
    # before the finished bar is scaled. The approved frame-to-button width
    # ratio is measured from the locked concept rather than guessed per pass.
    _FRAME_WIDTH = 741
    _FRAME_HEIGHT = 102
    _CHANNEL_LEFT_PX = 61
    _CHANNEL_RIGHT_PX = 680
    _FRAME_TO_BUTTON_WIDTH_RATIO = 1.43

    # Fill speed per 16 ms tick, in percentage points, as (cap, floor, share of
    # the remaining distance). The bar can never pass the real startup progress;
    # these only set how quickly it catches up. While a stage is still working
    # it advances gently; once the work is done it finishes briskly. With no
    # real work the bar still takes about two seconds, so all three flavor lines
    # are seen.
    _OPEN_STAGE_STEP = (0.20, 0.02, 0.03)
    _CLOSED_STAGE_STEP = (1.00, 0.15, 0.12)

    def __init__(self, data_root: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        asset_root = Path(data_root) / "launch" / "v2"
        self._frame = QPixmap(str(asset_root / "progress_bar_frame_clean_v3.png"))
        self._empty_track = QPixmap(str(asset_root / "progress_bar_empty_channel_v3.png"))
        self._fill_texture = QPixmap(str(asset_root / "progress_bar_fill_channel_v3.png"))
        self._progress = 0.0
        self._hard_floor = 0.0
        self._stage_ceiling = 0.0
        self._stage_open = False
        self._ready = False
        self._visual_scale = 1.0
        self._flavor_index = 0

        self._progress_timer = QTimer(self)
        self._progress_timer.setInterval(16)
        self._progress_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._progress_timer.timeout.connect(self._advance_progress)

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    @property
    def progress(self) -> int:
        return 100 if self._ready else min(99, int(self._progress))

    @property
    def is_ready(self) -> bool:
        return self._ready

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = max(0.5, float(scale))
        super().set_visual_scale(scale)
        self.update()

    def begin_stage(self, floor: int, ceiling: int) -> None:
        floor_value = max(0.0, min(99.0, float(floor)))
        ceiling_value = max(floor_value, min(99.0, float(ceiling)))
        self._hard_floor = max(self._hard_floor, floor_value)
        self._stage_ceiling = max(self._hard_floor, ceiling_value)
        self._stage_open = True
        if not self._progress_timer.isActive() and not self._ready:
            self._progress_timer.start()

    def set_progress(self, value: int) -> None:
        value = max(0, min(99, int(value)))
        self._hard_floor = max(self._hard_floor, float(value))
        if not self._stage_open:
            self._stage_ceiling = self._hard_floor
        if not self._progress_timer.isActive() and not self._ready:
            self._progress_timer.start()

    def complete_stage(self, value: int) -> None:
        value = max(0, min(99, int(value)))
        self._hard_floor = max(self._hard_floor, float(value))
        self._stage_ceiling = max(self._stage_ceiling, self._hard_floor)
        self._stage_open = False
        if not self._progress_timer.isActive() and not self._ready:
            self._progress_timer.start()

    def finish_startup(self) -> None:
        self._hard_floor = 100.0
        self._stage_ceiling = 100.0
        self._stage_open = False
        if not self._progress_timer.isActive() and not self._ready:
            self._progress_timer.start()

    def set_unsealing(self) -> None:
        return

    def _advance_progress(self) -> None:
        if self._ready:
            self._progress_timer.stop()
            return
        if self._hard_floor >= 100.0:
            target = 100.0
        elif self._stage_open:
            target = max(self._hard_floor, self._stage_ceiling - 0.08)
        else:
            target = self._hard_floor

        remaining = target - self._progress
        if remaining > 0.0005:
            cap, floor, share = (
                self._OPEN_STAGE_STEP
                if self._stage_open and self._hard_floor < 100.0
                else self._CLOSED_STAGE_STEP
            )
            step = min(cap, max(floor, remaining * share))
            self._progress = min(target, self._progress + step)

        if self._hard_floor >= 100.0 and self._progress >= 99.82:
            self._progress = 100.0
            self._ready = True
            self._progress_timer.stop()
            self.ready_reached.emit()

        flavor = 0 if self._progress < 34.0 else 1 if self._progress < 67.0 else 2
        if flavor != self._flavor_index:
            self._flavor_index = flavor
            self.flavor_index_changed.emit(flavor)
        self.update()

        if (
            not self._stage_open
            and self._hard_floor < 100.0
            and self._progress >= self._hard_floor - 0.001
        ):
            self._progress_timer.stop()

    def paintEvent(self, _event) -> None:
        if self.width() <= 2 or self.height() <= 2:
            return

        # Compose frame, empty channel, and live fill at their one native size.
        # The completed composite is then scaled exactly once into the widget,
        # eliminating independent scaling drift between frame and progress.
        native = QPixmap(self._FRAME_WIDTH, self._FRAME_HEIGHT)
        native.fill(Qt.GlobalColor.transparent)
        p = QPainter(native)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        # Bottom-most launch-progress filter. Match Home's UrlBar pale filtered
        # surface, but clip it to the progress frame's *outer* capsule. The frame
        # artwork owns the visible border, so the filter must never create the
        # larger pale halo that Update 47 exposed outside that border. These
        # bounds are the measured alpha silhouette of progress_bar_frame_clean_v3.
        filter_rect = QRectF(48.0, 18.0, 645.0, 69.0)
        filter_radius = filter_rect.height() / 2.0
        filter_path = QPainterPath()
        filter_path.addRoundedRect(filter_rect, filter_radius, filter_radius)
        filter_gradient = QLinearGradient(filter_rect.topLeft(), filter_rect.bottomLeft())
        filter_gradient.setColorAt(0.0, QColor(236, 233, 231, 252))
        filter_gradient.setColorAt(1.0, QColor(223, 220, 218, 252))
        p.save()
        p.setClipPath(filter_path)
        p.fillPath(filter_path, QBrush(filter_gradient))
        p.restore()

        if not self._empty_track.isNull():
            p.drawPixmap(0, 0, self._empty_track)

        fill_fraction = max(0.0, min(1.0, self._progress / 100.0))
        channel_width = self._CHANNEL_RIGHT_PX - self._CHANNEL_LEFT_PX
        if fill_fraction >= 0.999999 and not self._fill_texture.isNull():
            p.drawPixmap(0, 0, self._fill_texture)
        elif fill_fraction > 0.0 and not self._fill_texture.isNull():
            reveal_right = self._CHANNEL_LEFT_PX + round(channel_width * fill_fraction)
            reveal = QRect(
                0,
                0,
                min(self._FRAME_WIDTH, reveal_right),
                self._FRAME_HEIGHT,
            )
            p.drawPixmap(reveal, self._fill_texture, reveal)

        # The clean alpha frame is always the final native layer.
        if not self._frame.isNull():
            p.drawPixmap(0, 0, self._frame)
        p.end()

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        scaled = native.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        painter.drawPixmap(
            (self.width() - scaled.width()) // 2,
            (self.height() - scaled.height()) // 2,
            scaled,
        )


class LaunchActionButton(QWidget):
    """Launch button beneath progress; owns flavor text until startup is ready."""

    activated = Signal()

    _FLAVORS = (
        "Invoking the Covenant",
        "Exalting the Sacrifice",
        "Consecrating the Ghostblood",
    )

    def __init__(self, data_root: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._scale = 1.0
        self._flavor_index = 0
        self._notice = ""
        self._notice_timer = QTimer(self)
        self._notice_timer.setSingleShot(True)
        self._notice_timer.timeout.connect(self.clear_notice)
        self._dot_count = 0
        self._ready = False
        self._unsealing = False
        self._pressed = False
        self._failure = ""
        self._selected_radio_mode = False
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self._ellipsis_timer = QTimer(self)
        self._ellipsis_timer.setInterval(525)
        self._ellipsis_timer.timeout.connect(self._advance_ellipsis)
        self._ellipsis_timer.start()

    @property
    def is_ready(self) -> bool:
        return self._ready

    def set_visual_scale(self, scale: float) -> None:
        self._scale = max(0.5, float(scale))
        self.update()

    def set_flavor_index(self, index: int) -> None:
        # Flavor copy changes must not restart the ellipsis cadence. The left/right
        # dot animation is one continuous launch-state clock, independent of which
        # flavor phrase is currently displayed.
        self._flavor_index = max(0, min(2, int(index)))
        self.update()

    def show_notice(self, message: str, duration_ms: int = 1500) -> None:
        """Replace the flavor text with a short message while it is live."""
        self._notice = " ".join(str(message or "").split())
        self._notice_timer.start(max(300, int(duration_ms)))
        self.update()

    def clear_notice(self) -> None:
        self._notice_timer.stop()
        if self._notice:
            self._notice = ""
            self.update()

    def set_ready(self) -> None:
        self._selected_radio_mode = False
        self._ready = True
        self._failure = ""
        self._dot_count = 0
        self._ellipsis_timer.stop()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update()

    def set_unsealing(self) -> None:
        self._selected_radio_mode = False
        self._unsealing = True
        self._ready = False
        self._pressed = False
        self._failure = ""
        self._ellipsis_timer.stop()
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def show_failure(self, message: str) -> None:
        self._selected_radio_mode = False
        self._failure = str(message or "Startup failed")
        self._ready = False
        self._unsealing = False
        self._ellipsis_timer.stop()
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def enter_selected_radio_mode(self) -> None:
        """Become the selected transition radio without changing the live Home state."""
        self._selected_radio_mode = True
        self._ready = False
        self._unsealing = False
        self._pressed = False
        self._failure = ""
        self._ellipsis_timer.stop()
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.update()

    def _advance_ellipsis(self) -> None:
        if self._ready or self._unsealing or self._failure:
            return
        self._dot_count = (self._dot_count + 1) % 4
        self.update()

    def _current_phrase(self) -> str:
        if self._failure:
            return self._failure
        if self._notice:
            return self._notice
        if self._unsealing:
            return "Unsealing the Reliquary"
        if self._ready:
            return "UNSEAL THE RELIQUARY"
        return self._FLAVORS[self._flavor_index]

    def _surface_path(self) -> QPainterPath:
        """Return the launch button silhouette in live widget coordinates.

        The previous cleaned PNG had only four alpha levels, so Windows/DPI
        resampling exposed stair-stepped capsule edges.  Keep the same locked
        proportions, but draw the simple button surface natively so its curves
        are antialiased at the actual device resolution.
        """
        if self.width() <= 1 or self.height() <= 1:
            return QPainterPath()
        # These insets are the exact visible-bounds proportions of the locked
        # 519x91 source surface: x=28..491 and y=10..81.
        left = self.width() * (28.0 / 519.0)
        right = self.width() * (27.0 / 519.0)
        top = self.height() * (10.0 / 91.0)
        bottom = self.height() * (9.0 / 91.0)
        rect = QRectF(
            left,
            top,
            max(1.0, self.width() - left - right),
            max(1.0, self.height() - top - bottom),
        )
        radius = rect.height() / 2.0
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        return path

    def _paint_native_surface(self, painter: QPainter) -> None:
        """Paint the locked red launch surface without raster-edge scaling."""
        path = self._surface_path()
        if path.isEmpty():
            return
        bounds = path.boundingRect()
        gradient = QLinearGradient(bounds.left(), bounds.top(), bounds.left(), bounds.bottom())
        gradient.setColorAt(0.0, QColor(119, 24, 21))
        gradient.setColorAt(0.5, QColor(126, 31, 28))
        gradient.setColorAt(1.0, QColor(119, 24, 21))

        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(gradient))
        painter.drawPath(path)

        # Preserve the four-ring treatment sampled from the locked button asset,
        # but render each ring as a live antialiased path instead of quantized
        # raster alpha.
        ring_specs = (
            (0.0, QColor(76, 31, 29, 255), 1.85),
            (2.2, QColor(171, 109, 98, 220), 1.35),
            (4.2, QColor(118, 23, 20, 255), 1.20),
            (5.8, QColor(226, 182, 174, 110), 0.85),
        )
        unit = max(0.75, min(self.width() / 360.0, self.height() / 55.0))
        for inset, color, width in ring_specs:
            ring_rect = bounds.adjusted(
                inset * unit, inset * unit, -inset * unit, -inset * unit
            )
            if ring_rect.width() <= 0 or ring_rect.height() <= 0:
                continue
            ring_radius = ring_rect.height() / 2.0
            ring = QPainterPath()
            ring.addRoundedRect(ring_rect, ring_radius, ring_radius)
            pen = QPen(color)
            pen.setWidthF(max(0.65, width * unit))
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(ring)
        painter.restore()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if self._selected_radio_mode:
            diameter, _left = media_choice_radio_metrics(self._scale)
            circle = QRectF(
                (self.width() - diameter) / 2.0,
                (self.height() - diameter) / 2.0,
                diameter,
                diameter,
            )
            paint_media_choice_radio_node(
                painter,
                circle,
                self._scale,
                selected=True,
            )
            return

        self._paint_native_surface(painter)

        if self._ready and (self.underMouse() or self._pressed or self.hasFocus()):
            # Hover feedback is clipped to the exact native capsule path, so no
            # rectangular backing can appear around the rounded control.
            painter.save()
            painter.setClipPath(self._surface_path())
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen)
            painter.setOpacity(0.11 if not self._pressed else 0.07)
            painter.fillRect(self.rect(), QColor("#A82F2A"))
            painter.restore()

        phrase = self._current_phrase()
        if self._failure:
            font = reliquary_font(max(10, round(11 * self._scale)), letter_spacing=0.15)
            color = QColor("#D6A9A4")
        elif self._ready and not self._notice:
            font = reliquary_font(
                max(12, round(15 * self._scale)),
                letter_spacing=max(1.0, 2.2 * self._scale),
            )
            color = QColor("#E8DFD6")
        else:
            font = reliquary_font(
                max(11, round(14 * self._scale)),
                letter_spacing=max(0.35, 0.65 * self._scale),
            )
            color = QColor("#E2D8D0")

        painter.setFont(font)
        painter.setPen(color)
        fm = QFontMetrics(font)
        phrase_width = fm.horizontalAdvance(phrase)
        x = round((self.width() - phrase_width) / 2.0)
        baseline_rect = self.rect().adjusted(10, 0, -10, 0)
        painter.drawText(baseline_rect, Qt.AlignmentFlag.AlignCenter, phrase)

        # The ellipsis is deliberately excluded from the centered phrase width.
        # Matching right- and left-side groups are anchored to the phrase edges,
        # so 0..3 dots grow outward symmetrically and never move the flavor text.
        if (
            not self._ready
            and not self._unsealing
            and not self._failure
            and not self._notice
            and self._dot_count
        ):
            dots = "." * self._dot_count
            gap = max(3, round(4 * self._scale))
            right_x = x + phrase_width + gap
            right_rect = QRect(
                right_x,
                0,
                max(1, self.width() - right_x - 8),
                self.height(),
            )
            painter.drawText(
                right_rect,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                dots,
            )

            left_right = x - gap
            left_rect = QRect(
                8,
                0,
                max(1, left_right - 8),
                self.height(),
            )
            painter.drawText(
                left_rect,
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                dots,
            )

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._ready
            and not self._unsealing
        ):
            self._pressed = True
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._pressed and event.button() == Qt.MouseButton.LeftButton:
            self._pressed = False
            self.update()
            if self.rect().contains(event.position().toPoint()) and self._ready:
                self.activated.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def enterEvent(self, event) -> None:
        if self._ready:
            self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        if self._ready:
            self.update()
        super().leaveEvent(event)


class FooterDisintegrationLabel(QLabel):
    """Footer inscription that disintegrates and reforms into version text."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._morph_progress = 0.0
        self._morph_active = False
        self._morph_animation: QPropertyAnimation | None = None
        self._source_text = ""
        self._target_text = ""
        self._source_font = QFont()
        self._target_font = QFont()
        self._source_pixmap = QPixmap()
        self._target_pixmap = QPixmap()

    def morph_progress(self) -> float:
        return float(self._morph_progress)

    def set_morph_progress(self, value: float) -> None:
        self._morph_progress = max(0.0, min(1.0, float(value)))
        self.update()

    morphProgress = Property(float, morph_progress, set_morph_progress)

    def _render_text(self, text: str, font: QFont) -> QPixmap:
        if self.width() <= 1 or self.height() <= 1:
            return QPixmap()
        # Render at the screen's device pixel ratio so the particle text is as
        # sharp as the static label it settles into on scaled displays.
        ratio = max(1.0, float(self.devicePixelRatioF()))
        pixmap = QPixmap(
            max(1, round(self.width() * ratio)), max(1, round(self.height() * ratio))
        )
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setFont(font)
        painter.setPen(QColor("#77716D"))
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, text)
        painter.end()
        return pixmap

    @property
    def morph_active(self) -> bool:
        return bool(self._morph_active)

    def start_morph(self, target_text: str, target_font: QFont, duration: int = 1040) -> None:
        # A repeated launch-handoff call must never reset the particle field.
        # The morph starts at the button activation boundary and then runs once.
        target = str(target_text)
        if self._morph_active and target == self._target_text:
            return
        if self._morph_animation is not None:
            self._morph_animation.stop()
            self._morph_animation.deleteLater()
            self._morph_animation = None

        self._source_text = self.text()
        self._target_text = target
        self._source_font = QFont(self.font())
        self._target_font = QFont(target_font)
        self._source_pixmap = self._render_text(self._source_text, self._source_font)
        self._target_pixmap = self._render_text(self._target_text, self._target_font)
        self._morph_active = True
        self.set_morph_progress(0.0)

        animation = QPropertyAnimation(self, b"morphProgress", self)
        animation.setDuration(max(1, int(duration)))
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        # Linear time is intentional. The old InOutCubic curve visually held
        # the source inscription intact for the first quarter-second after the
        # click even though the morph had technically started.
        animation.setEasingCurve(QEasingCurve.Type.Linear)

        def finished() -> None:
            if self._morph_animation is not animation:
                return
            self._morph_animation = None
            self._morph_active = False
            self.setText(self._target_text)
            self._apply_target_font(self._target_font)
            self._source_pixmap = QPixmap()
            self._target_pixmap = QPixmap()
            self.update()
            animation.deleteLater()

        animation.finished.connect(finished)
        self._morph_animation = animation
        animation.start()

    def complete_morph(self, target_text: str, target_font: QFont) -> None:
        if self._morph_animation is not None:
            self._morph_animation.stop()
            self._morph_animation.deleteLater()
            self._morph_animation = None
        self._morph_active = False
        self._morph_progress = 1.0
        self._source_pixmap = QPixmap()
        self._target_pixmap = QPixmap()
        self.setText(str(target_text))
        self._apply_target_font(QFont(target_font))
        self.update()

    def _apply_target_font(self, font: QFont) -> None:
        """Make the finished label use the target font even under the app stylesheet.

        The application stylesheet sets ``font-family``/``font-size`` for every
        widget, which overrides ``setFont``. Without restating the target font in
        this label's own stylesheet it would fall back to the UI font the moment
        the morph ends, a visible change from the reformed text.
        """
        self.setFont(font)
        family = font.family().replace("'", "")
        size = font.pixelSize() if font.pixelSize() > 0 else round(font.pointSizeF() * 96 / 72)
        weight = 700 if font.weight() >= QFont.Weight.Bold else 400
        self.setStyleSheet(
            "color: #77716D; background: transparent; "
            f"font-family: '{family}'; font-size: {int(size)}px; font-weight: {weight};"
        )

    @staticmethod
    def _clamp01(value: float) -> float:
        return max(0.0, min(1.0, value))

    def paintEvent(self, event) -> None:
        if not self._morph_active or self._source_pixmap.isNull() or self._target_pixmap.isNull():
            super().paintEvent(event)
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        progress = self._morph_progress

        # Two deliberately separate phases create the requested physical handoff:
        # the launch inscription starts disintegrating on the first animation
        # tick, reaches a fully broken state, and only then does the version text
        # reform. The old implementation overlapped both strings for roughly half
        # of the transition, which read as doubled or corrupted typography.
        tile_w = max(3, round(self.height() / 6.0))
        tile_h = max(2, round(self.height() / 8.0))
        width = self.width()
        height = self.height()
        center_x = width / 2.0
        disintegration_end = 0.48
        reformation_start = 0.50

        ratio = max(1.0, float(self._source_pixmap.devicePixelRatio()))

        def pixel_rect(rect: QRect) -> QRect:
            return QRect(
                round(rect.x() * ratio), round(rect.y() * ratio),
                max(1, round(rect.width() * ratio)), max(1, round(rect.height() * ratio)),
            )

        for y in range(0, height, tile_h):
            h = min(tile_h, height - y)
            for x in range(0, width, tile_w):
                w = min(tile_w, width - x)
                col = x // tile_w
                row = y // tile_h
                seed_i = (col * 37 + row * 61 + 17) % 101
                seed = seed_i / 100.0
                direction = -1.0 if ((col + row) % 2 == 0) else 1.0
                radial = -1.0 if (x + w / 2.0) < center_x else 1.0
                source_rect = QRect(x, y, w, h)

                # Every source fragment begins during the opening tenth of the
                # morph, with some fragments starting at progress zero. All are
                # completely gone before any version fragment is allowed to form.
                source_start = seed * 0.08
                source_span = max(0.01, disintegration_end - source_start)
                source_break = self._clamp01((progress - source_start) / source_span)
                if source_break < 0.999:
                    drift = source_break * source_break
                    dx = round(radial * drift * (5.0 + seed * 14.0))
                    dy = round(direction * drift * (4.0 + seed * 17.0))
                    target_rect = QRect(x + dx, y + dy, w, h)
                    painter.setOpacity(max(0.0, (1.0 - source_break) ** 1.15))
                    painter.drawPixmap(target_rect, self._source_pixmap, pixel_rect(source_rect))

                # Reformation starts only after the source has fully disintegrated.
                # Version fragments arrive from the same deterministic field and
                # settle back into the exact Home footer pixels.
                target_start = reformation_start + seed * 0.09
                target_span = max(0.01, 1.0 - target_start)
                target_form = self._clamp01((progress - target_start) / target_span)
                if target_form > 0.001:
                    remaining = 1.0 - target_form
                    dx = round(radial * remaining * (5.0 + seed * 14.0))
                    dy = round(direction * remaining * (4.0 + seed * 17.0))
                    target_rect = QRect(x + dx, y + dy, w, h)
                    painter.setOpacity(target_form ** 1.10)
                    painter.drawPixmap(target_rect, self._target_pixmap, pixel_rect(source_rect))

        painter.setOpacity(1.0)
        painter.end()


class LaunchFunctionBar(FunctionBarSurface):
    """Expanded launch-state function bar built around the locked v2 concept."""

    def __init__(self, data_root: Path, scale: float, host_window: QWidget, parent: QWidget | None = None, *, shared_background: bool = False) -> None:
        super().__init__(parent)
        self.data_root = Path(data_root)
        self.asset_root = self.data_root / "launch" / "v2"
        self._scale = max(WINDOW.min_scale, min(WINDOW.max_scale, float(scale)))
        self._layout_locked = False
        self._shell_visible = True
        self._shell_opacity = 1.0
        self._shared_background = bool(shared_background)
        self._host_window = host_window
        self.set_visual_scale(self._scale)
        self.set_corner_radius(float(WINDOW.corner_radius) * self._scale)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)

        # Normal startup is rendered directly over GhostbloodWindow.body, the
        # actual Home BodySurface instance. A private BodySurface exists only for
        # the storage-failure fallback where the main window cannot be created.
        self.background_surface: BodySurface | None = None
        self._background_effect: QGraphicsOpacityEffect | None = None
        if not self._shared_background:
            self.background_surface = BodySurface(self)
            self.background_surface.configure_background(self.data_root / "ghostblood-home-background.png")
            self.background_surface.set_corner_radius(float(WINDOW.corner_radius) * self._scale)
            self.background_surface.set_motion_enabled(False)
            self._background_effect = QGraphicsOpacityEffect(self.background_surface)
            self._background_effect.setOpacity(1.0)
            self.background_surface.setGraphicsEffect(self._background_effect)

        self.title_bar = LaunchTitleBar(self.data_root, host_window, self)
        self.title_word = LaunchOrnament(
            self.asset_root / "main_title_mask_v5.png", self, tint=QColor("#6D4A43")
        )
        self.subtitle_word = LaunchOrnament(
            self.asset_root / "subtitle_mask_v4.png", self, tint=QColor("#7E3D38")
        )
        self.reliquary_left_flank = LaunchOrnament(
            self.asset_root / "reliquary_flank_left_v4.png", self, tint=QColor("#805047")
        )
        self.reliquary_right_flank = LaunchOrnament(
            self.asset_root / "reliquary_flank_right_v4.png", self, tint=QColor("#805047")
        )
        self.tagline = FooterDisintegrationLabel("unseal. retrieve. preserve.", self)
        self.tagline.setObjectName("LaunchTagline")
        self.tagline.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tagline.setStyleSheet("color: #77716D; background: transparent;")

        self.progress_bar = LaunchProgressBar(self.data_root, self)
        self.launch_button = LaunchActionButton(self.data_root, self)
        self.progress_bar.flavor_index_changed.connect(self.launch_button.set_flavor_index)
        self.progress_bar.ready_reached.connect(self.launch_button.set_ready)

        # Update/revert launch controls are intentionally absent in Pass 1. They
        # only appear when their real availability conditions exist.
        self.update_button = None
        self.restore_button = None

        self._transition_effects: list[QGraphicsOpacityEffect] = []
        for widget in self.collapsible_widgets():
            effect = QGraphicsOpacityEffect(widget)
            effect.setOpacity(1.0)
            widget.setGraphicsEffect(effect)
            self._transition_effects.append(effect)
        self._sync_typography()

    def collapsible_widgets(self) -> tuple[QWidget, ...]:
        return (
            self.title_word,
            self.subtitle_word,
            self.reliquary_left_flank,
            self.reliquary_right_flank,
            self.progress_bar,
            self.title_bar,
        )

    def _home_version_font(self) -> QFont:
        font = QFont("Georgia")
        font.setPixelSize(max(8, round(11 * self._scale)))
        font.setWeight(QFont.Weight.Normal)
        font.setCapitalization(QFont.Capitalization.MixedCase)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.0)
        return font

    def begin_footer_version_morph(self) -> None:
        # This method is intentionally idempotent because button activation starts
        # the footer morph before Home chrome is revealed, while begin_retraction
        # retains a defensive call for direct/automated transition entry points.
        if self.tagline.morph_active or self.tagline.text() == FOOTER_VERSION:
            return
        self.tagline.setText("unseal. retrieve. preserve.")
        self.tagline.start_morph(FOOTER_VERSION, self._home_version_font(), duration=1040)

    def transition_effects(self) -> tuple[QGraphicsOpacityEffect, ...]:
        return tuple(self._transition_effects)

    def set_layout_locked(self, locked: bool) -> None:
        self._layout_locked = bool(locked)

    def shell_opacity(self) -> float:
        return float(self._shell_opacity)

    def set_shell_opacity(self, opacity: float) -> None:
        value = max(0.0, min(1.0, float(opacity)))
        if abs(value - self._shell_opacity) < 0.0001:
            return
        self._shell_opacity = value
        if self._background_effect is not None:
            self._background_effect.setOpacity(value)
        self.update()

    shellOpacity = Property(float, shell_opacity, set_shell_opacity)

    def set_shell_visible(self, visible: bool) -> None:
        self._shell_visible = bool(visible)
        if self.background_surface is not None:
            self.background_surface.setVisible(self._shell_visible)
        self.update()

    def set_unsealing(self) -> None:
        self.launch_button.set_unsealing()

    def show_failure(self, message: str) -> None:
        self.launch_button.show_failure(message)

    def _sync_typography(self) -> None:
        self.title_bar.set_visual_scale(self._scale)
        self.progress_bar.set_visual_scale(self._scale)
        self.launch_button.set_visual_scale(self._scale)
        self.tagline.setFont(
            reliquary_font(
                max(8, round(10 * self._scale)),
                letter_spacing=max(0.45, 1.1 * self._scale),
                small_caps=True,
            )
        )

    def _scaled_rect(self, x: float, y: float, width: float, height: float) -> QRect:
        sx = self.width() / float(WINDOW.base_width)
        sy = self.height() / float(WINDOW.base_height)
        return QRect(
            round(x * sx),
            round(y * sy),
            max(1, round(width * sx)),
            max(1, round(height * sy)),
        )

    def _home_footer_geometry(self) -> QRect:
        """Map Home's live version-label rectangle into the launch bar.

        This is intentionally a runtime geometry lookup rather than a visually
        similar hard-coded Y value. It guarantees the launch tagline occupies
        the exact same footer location as ``v1.1.1 alpha`` on Home at the active
        interface scale.
        """
        if self._shared_background and self._host_window is not None:
            pages = getattr(self._host_window, "pages", None)
            home = pages.get("home") if isinstance(pages, dict) else None
            version_label = getattr(home, "bottom_version", None) if home is not None else None
            if version_label is not None:
                host_pos = version_label.mapTo(self._host_window, QPoint(0, 0))
                local_pos = self.mapFrom(self._host_window, host_pos)
                return QRect(local_pos, version_label.size())

        # Standalone storage-failure fallback mirrors the same base geometry:
        # frame border + title bar + Home's BottomVersionLabel y=347.
        scale_x = self.width() / float(WINDOW.base_width)
        scale_y = self.height() / float(WINDOW.base_height)
        border_x = round(WINDOW.resize_border * scale_x)
        border_y = round(WINDOW.resize_border * scale_y)
        title_height = round(WINDOW.title_bar_height * scale_y)
        return QRect(
            border_x,
            border_y + title_height + round(347 * scale_y),
            max(1, self.width() - border_x * 2),
            max(1, round(24 * scale_y)),
        )

    def _layout_expanded_components(self) -> None:
        if self._layout_locked or self.width() <= 1 or self.height() <= 1:
            return
        # Pass 1 uses Ghostblood's actual 720x450 GUI coordinate system. The
        # locked visual composition is adapted into the real 1.6:1 application
        # silhouette instead of inheriting the flatter concept-image ratio.
        # The launch window has no visible OS/title bar. A transparent close overlay
        # occupies the top-right corner while the background fills the whole window.
        if self.background_surface is not None:
            self.background_surface.setGeometry(self.rect())
            self.background_surface.lower()
        self.title_bar.setGeometry(0, 0, self.width(), round(WINDOW.title_bar_height * self._scale))
        self.title_word.setGeometry(self._scaled_rect(147, 132, 426, 52))
        self.subtitle_word.setGeometry(self._scaled_rect(230, 188, 260, 32))
        self.reliquary_left_flank.setGeometry(self._scaled_rect(168, 188, 60, 32))
        self.reliquary_right_flank.setGeometry(self._scaled_rect(492, 188, 60, 32))
        self.tagline.setGeometry(self._home_footer_geometry())
        button_rect = self._scaled_rect(180, 319, 360, 55)
        self.launch_button.setGeometry(button_rect)
        progress_width = round(button_rect.width() * self.progress_bar._FRAME_TO_BUTTON_WIDTH_RATIO)
        progress_height = round(progress_width * self.progress_bar._FRAME_HEIGHT / self.progress_bar._FRAME_WIDTH)
        progress_left = round((self.width() - progress_width) / 2.0)
        progress_top = self._scaled_rect(0, 244, 1, 1).y()
        self.progress_bar.setGeometry(progress_left, progress_top, progress_width, progress_height)

        for widget in (
            self.title_word,
            self.subtitle_word,
            self.reliquary_left_flank,
            self.reliquary_right_flank,
            self.progress_bar,
            self.launch_button,
            self.title_bar,
        ):
            widget.raise_()

    @staticmethod
    def _cover_source_rect(pixmap: QPixmap, target: QRectF) -> QRectF:
        if pixmap.isNull() or target.width() <= 0 or target.height() <= 0:
            return QRectF()
        source_w = float(pixmap.width())
        source_h = float(pixmap.height())
        target_ratio = target.width() / target.height()
        source_ratio = source_w / source_h
        if source_ratio > target_ratio:
            crop_w = source_h * target_ratio
            return QRectF((source_w - crop_w) / 2.0, 0.0, crop_w, source_h)
        crop_h = source_w / target_ratio
        return QRectF(0.0, (source_h - crop_h) / 2.0, source_w, crop_h)

    def paintEvent(self, _event) -> None:
        if self._shared_background:
            return
        if not self._shell_visible or self.width() <= 2 or self.height() <= 2:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(self._shell_opacity)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = max(5.0, float(WINDOW.corner_radius) * self._scale)
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(87, 79, 75, 170), max(1.0, self._scale)))
        painter.drawPath(clip)

    def resizeEvent(self, event) -> None:
        self._layout_expanded_components()
        super().resizeEvent(event)


class LaunchScreen(QWidget):
    """Overlay host for the expanded launch-state function bar."""

    unseal_requested = Signal()

    def __init__(self, data_root: Path, scale: float = 1.0, host_window: QWidget | None = None) -> None:
        # Normal startup embeds Launch directly inside the already-live main
        # window.  This keeps background and launch content in one native window
        # and therefore one taskbar/application instance.  The exceptional early
        # storage-failure path still uses LaunchScreen as a standalone window.
        super().__init__(host_window)
        self.data_root = Path(data_root)
        self._scale = max(WINDOW.min_scale, min(WINDOW.max_scale, float(scale)))
        self._transition: QSequentialAnimationGroup | None = None
        self._transitioning = False
        self._drag_offset: QPoint | None = None
        self._host_window = host_window
        self._shared_host_background = host_window is not None and hasattr(host_window, "body")

        self.setWindowTitle("Ghostblood Reliquary")
        if not self._shared_host_background:
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.Window
                | Qt.WindowType.CustomizeWindowHint
            )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        if self._shared_host_background:
            self.sync_to_host()
        else:
            self.setFixedSize(*WINDOW.size_for_scale(self._scale))

        # Normal startup paints no launch background at all. The exact live Home
        # BodySurface is visible underneath this transparent child overlay. Only
        # the storage-failure fallback owns a private BodySurface.
        self.launch_bar = LaunchFunctionBar(
            self.data_root,
            self._scale,
            self,
            self,
            shared_background=self._shared_host_background,
        )
        self.launch_bar.setGeometry(self.rect())
        self.progress_bar = self.launch_bar.progress_bar
        self.launch_button = self.launch_bar.launch_button
        self.update_button = self.launch_bar.update_button
        self.restore_button = self.launch_bar.restore_button
        self.launch_button.activated.connect(self.unseal_requested.emit)

        if not self._shared_host_background:
            self._center_on_screen()

    def sync_to_host(self) -> None:
        """Fill the live main window with the transparent launch child overlay."""
        if not self._shared_host_background or self._host_window is None:
            return
        self.setGeometry(self._host_window.rect())
        if hasattr(self, "launch_bar"):
            self.launch_bar.setGeometry(self.rect())

    def _center_on_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        available = screen.availableGeometry()
        self.move(
            available.center().x() - self.width() // 2,
            available.center().y() - self.height() // 2,
        )

    def begin_stage(self, floor: int, ceiling: int) -> None:
        self.progress_bar.begin_stage(floor, ceiling)

    def set_progress(self, value: int) -> None:
        self.progress_bar.set_progress(value)

    def complete_stage(self, value: int) -> None:
        self.progress_bar.complete_stage(value)

    def finish_startup(self) -> None:
        self.progress_bar.finish_startup()

    def show_notice(self, message: str, duration_ms: int = 1500) -> None:
        """Show a short message in place of the launch bar's flavor text."""
        self.launch_button.show_notice(message, duration_ms)

    def advance_tab(self, backward: bool = False) -> bool:
        """Tab through the launch screen: close icon, the ready button, then none."""
        stops = [self.launch_bar.title_bar.close_button]
        if self.launch_button.is_ready:
            stops.append(self.launch_button)
        focus = QApplication.focusWidget()
        index = stops.index(focus) if focus in stops else None
        if index is None:
            target = stops[-1] if backward else stops[0]
        elif (backward and index == 0) or (not backward and index == len(stops) - 1):
            if focus is not None:
                focus.clearFocus()
            return True
        else:
            target = stops[index + (-1 if backward else 1)]
        target.setFocus(Qt.FocusReason.TabFocusReason)
        return True

    def set_startup_failure(self, detail: str) -> None:
        self.launch_bar.show_failure("The Reliquary could not be invoked")
        self.launch_button.setToolTip(detail)

    def begin_footer_version_morph(self) -> None:
        """Start the footer transformation at the launch-button click boundary."""
        self.launch_bar.begin_footer_version_morph()

    def begin_retraction(
        self,
        radio_global_center: QPoint,
        on_indicator_aligned,
    ) -> None:
        """Collapse launch into its button, then hand a selected radio to Home.

        Pass 2 deliberately does not target the Home function-bar rectangle from
        the launch window. The launch button is the sole survivor. It contracts
        into a selected radio, moves to the exact live Audio-radio center, and
        only then hands control to Home so the real function bar can expand out
        of the real Audio indicator.
        """
        if self._transitioning:
            return
        self._transitioning = True
        self.launch_bar.set_unsealing()
        self.launch_bar.set_layout_locked(True)
        self.raise_()

        # Freeze the launch button in LaunchScreen coordinates. Everything else
        # belongs to the expanded launch shell and collapses into this rectangle.
        button_top_left = self.launch_button.mapTo(self, QPoint(0, 0))
        button_rect = QRect(button_top_left, self.launch_button.size())
        radio_local = self.mapFromGlobal(radio_global_center)

        self.launch_button.setParent(self)
        self.launch_button.setGeometry(button_rect)
        self.launch_button.show()
        self.launch_button.raise_()

        # Keep the footer inscription alive independently of the collapsing
        # launch shell. It occupies Home's exact version-label rectangle, morphs
        # in place to the version string, and survives until the handoff frame.
        tagline_top_left = self.launch_bar.tagline.mapTo(self, QPoint(0, 0))
        tagline_rect = QRect(tagline_top_left, self.launch_bar.tagline.size())
        self.launch_bar.tagline.setParent(self)
        self.launch_bar.tagline.setGeometry(tagline_rect)
        self.launch_bar.tagline.show()
        self.launch_bar.tagline.raise_()
        # Normally already running from the exact button-click boundary. Keep the
        # idempotent call here so direct transition entry points remain safe.
        self.launch_bar.begin_footer_version_morph()

        # Stage 1: every visible launch component collapses into the stationary
        # launch button while the launch shell itself fades in place. Keeping the
        # window-sized shell stationary avoids rescaling the supplied background
        # during the transition and exposes Home's background/chrome immediately.
        collapse = QParallelAnimationGroup(self)
        shell_fade = QPropertyAnimation(self.launch_bar, b"shellOpacity", collapse)
        shell_fade.setDuration(430)
        shell_fade.setStartValue(1.0)
        shell_fade.setEndValue(0.0)
        shell_fade.setEasingCurve(QEasingCurve.Type.InCubic)
        collapse.addAnimation(shell_fade)

        button_target_in_bar = QRect(
            self.launch_bar.mapFrom(self, button_rect.topLeft()),
            button_rect.size(),
        )
        for widget, effect in zip(
            self.launch_bar.collapsible_widgets(),
            self.launch_bar.transition_effects(),
        ):
            geometry = QPropertyAnimation(widget, b"geometry", collapse)
            geometry.setDuration(430)
            geometry.setStartValue(widget.geometry())
            geometry.setEndValue(button_target_in_bar)
            geometry.setEasingCurve(QEasingCurve.Type.InOutCubic)
            collapse.addAnimation(geometry)

            fade = QPropertyAnimation(effect, b"opacity", collapse)
            fade.setDuration(360)
            fade.setStartValue(1.0)
            fade.setEndValue(0.0)
            fade.setEasingCurve(QEasingCurve.Type.InCubic)
            collapse.addAnimation(fade)

        collapse.finished.connect(self.launch_bar.hide)

        collapse_hold = QPauseAnimation(70, self)

        # Stage 2: the launch button itself retracts into a selected radio at the
        # button's own center. Selection here is intentional and temporary; this
        # indicator is about to become Home's already-selected Audio indicator.
        diameter, _node_left = media_choice_radio_metrics(self._scale)
        radio_w = max(22, round(24 * self._scale))
        radio_h = max(26, round(30 * self._scale))
        button_center = button_rect.center()
        local_radio_rect = QRect(
            button_center.x() - radio_w // 2,
            button_center.y() - radio_h // 2,
            radio_w,
            radio_h,
        )
        contract = QPropertyAnimation(self.launch_button, b"geometry", self)
        contract.setDuration(330)
        contract.setStartValue(button_rect)
        contract.setEndValue(local_radio_rect)
        contract.setEasingCurve(QEasingCurve.Type.InOutCubic)

        def become_selected_radio() -> None:
            # Keep the full button visible while it contracts. Only when it has
            # reached radio-sized geometry does it switch to the canonical node
            # renderer, avoiding an abrupt button-to-dot swap at full width.
            self.launch_button.enter_selected_radio_mode()

        contract.finished.connect(become_selected_radio)

        # Stage 3: the concept's centered launch button does not horizontally
        # align with Home Audio. Move the selected indicator to the actual live
        # Audio center. If a future layout makes them coincide, the same geometry
        # naturally degenerates to a zero-distance alignment without a special
        # case.
        aligned_radio_rect = QRect(
            radio_local.x() - radio_w // 2,
            radio_local.y() - radio_h // 2,
            radio_w,
            radio_h,
        )
        align = QPropertyAnimation(self.launch_button, b"geometry", self)
        align.setDuration(390)
        align.setStartValue(local_radio_rect)
        align.setEndValue(aligned_radio_rect)
        align.setEasingCurve(QEasingCurve.Type.InOutCubic)

        handoff_hold = QPauseAnimation(90, self)

        sequence = QSequentialAnimationGroup(self)
        sequence.addAnimation(collapse)
        sequence.addAnimation(collapse_hold)
        sequence.addAnimation(contract)
        sequence.addAnimation(align)
        sequence.addAnimation(handoff_hold)

        def finish() -> None:
            # Ensure the launch footer has completed as the exact Home version
            # before ownership transfers. Home's version label is already at the
            # same runtime rectangle, so removing the overlay swaps identical text
            # at identical pixels with no fade, blank frame, or blink.
            self.launch_bar.tagline.complete_morph(
                FOOTER_VERSION,
                self.launch_bar._home_version_font(),
            )
            on_indicator_aligned()
            self.hide()
            self.deleteLater()

        sequence.finished.connect(finish)
        self._transition = sequence
        sequence.start()

    def resizeEvent(self, event) -> None:
        if not self._transitioning:
            self.launch_bar.setGeometry(self.rect())
        super().resizeEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self._transitioning:
            if self._shared_host_background and self._host_window is not None:
                origin = self._host_window.frameGeometry().topLeft()
            else:
                origin = self.frameGeometry().topLeft()
            self._drag_offset = event.globalPosition().toPoint() - origin
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            target = event.globalPosition().toPoint() - self._drag_offset
            if self._shared_host_background and self._host_window is not None:
                self._host_window.move(target)
                self.sync_to_host()
            else:
                self.move(target)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_offset is not None:
            self._drag_offset = None
            event.accept()
            return
        super().mouseReleaseEvent(event)


    def closeEvent(self, event) -> None:
        if self._shared_host_background and self._host_window is not None:
            if self._host_window.isVisible():
                self._host_window.close()
        super().closeEvent(event)

    def keyPressEvent(self, event) -> None:
        if self.launch_button.is_ready and event.key() in {
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
            Qt.Key.Key_Space,
        }:
            self.unseal_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)
