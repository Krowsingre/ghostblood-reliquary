from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontDatabase,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget


_RELIQUARY_FONT_CANDIDATES = (
    "Cinzel",
    "Trajan Pro 3",
    "Trajan Pro",
    "Palatino Linotype",
    "Garamond",
    "Times New Roman",
)


def reliquary_font(
    pixel_size: int,
    *,
    letter_spacing: float = 0.0,
    small_caps: bool = False,
    weight: QFont.Weight = QFont.Weight.Normal,
) -> QFont:
    """Return the closest available inscription-style face for Reliquary surfaces.

    The launch concept is built around a narrow classical inscription face rather
    than the Georgia family used by the ordinary application copy.  This helper
    deliberately checks the host font inventory and falls back through common
    Windows serif faces without bundling a font file into Ghostblood.
    """

    families = set(QFontDatabase.families())
    family = next(
        (candidate for candidate in _RELIQUARY_FONT_CANDIDATES if candidate in families),
        "Times New Roman",
    )
    font = QFont(family)
    font.setPixelSize(max(1, int(pixel_size)))
    font.setWeight(weight)
    if letter_spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, float(letter_spacing))
    if small_caps:
        font.setCapitalization(QFont.Capitalization.SmallCaps)
    return font


def paint_media_choice_radio_node(
    painter: QPainter,
    rect: QRectF,
    scale: float,
    *,
    selected: bool,
    hovered: bool = False,
) -> None:
    """Paint the canonical Home media-choice radio node.

    Launch handoff and the live Audio/Video controls use this same painter so
    the temporary selected launch indicator is visually identical to the node
    it becomes.  ``rect`` is the outer indicator circle, not the whole radio
    control.
    """
    border = QColor("#A13A38" if hovered else "#817B76")
    base = QColor("#242322")
    accent = QColor("#A13A38")
    painter.setPen(QPen(border, max(1.0, round(scale))))
    painter.setBrush(base)
    painter.drawEllipse(rect)
    if selected:
        inset = max(3.0, round(4 * scale))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(accent)
        painter.drawEllipse(rect.adjusted(inset, inset, -inset, -inset))


def media_choice_radio_metrics(scale: float) -> tuple[int, int]:
    """Return the canonical indicator diameter and left inset."""
    value = max(0.5, float(scale))
    return max(12, round(16 * value)), round(2 * value)


class FunctionBarSurface(QWidget):
    """Shared stone shell for Ghostblood function-bar states.

    Home's normal function bar and the expanded launch state use this same base
    surface.  Feature-specific states can add or replace child controls while the
    shell retains the same rounded, textured, border-aware rendering contract.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._texture = QPixmap()
        self._visual_scale = 1.0
        self._corner_radius_override: float | None = None
        self._surface_top = QColor("#343332")
        self._surface_middle = QColor("#2B2A2A")
        self._surface_bottom = QColor("#242424")
        self._texture_opacity = 0.28
        self._outer_border = QColor("#57524E")
        self._inner_border = QColor(0, 0, 0, 62)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)

    def set_texture(self, path: Path) -> None:
        self._texture = QPixmap(str(path))
        self.update()

    def set_visual_scale(self, scale: float) -> None:
        self._visual_scale = max(0.5, float(scale))
        self.update()

    def set_corner_radius(self, radius: float | None) -> None:
        self._corner_radius_override = None if radius is None else max(0.0, float(radius))
        self.update()

    def set_surface_palette(
        self,
        *,
        top: QColor | str | None = None,
        middle: QColor | str | None = None,
        bottom: QColor | str | None = None,
        texture_opacity: float | None = None,
        outer_border: QColor | str | None = None,
        inner_border: QColor | str | None = None,
    ) -> None:
        """Tune a function-bar state without changing the shared surface contract."""
        if top is not None:
            self._surface_top = QColor(top)
        if middle is not None:
            self._surface_middle = QColor(middle)
        if bottom is not None:
            self._surface_bottom = QColor(bottom)
        if texture_opacity is not None:
            self._texture_opacity = max(0.0, min(1.0, float(texture_opacity)))
        if outer_border is not None:
            self._outer_border = QColor(outer_border)
        if inner_border is not None:
            self._inner_border = QColor(inner_border)
        self.update()

    def _surface_rect(self) -> QRectF:
        return QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)

    def _surface_radius(self, rect: QRectF) -> float:
        if self._corner_radius_override is not None:
            return min(self._corner_radius_override, rect.height() / 2.0)
        return min(12.0 * self._visual_scale, max(8.0 * self._visual_scale, rect.height() * 0.075))

    @staticmethod
    def _surface_path(rect: QRectF, radius: float) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        return path

    def paintEvent(self, _event) -> None:
        if self.width() <= 1 or self.height() <= 1:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        rect = self._surface_rect()
        radius = self._surface_radius(rect)
        path = self._surface_path(rect, radius)
        painter.setClipPath(path)

        gradient = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        gradient.setColorAt(0.0, self._surface_top)
        gradient.setColorAt(0.45, self._surface_middle)
        gradient.setColorAt(1.0, self._surface_bottom)
        painter.fillPath(path, QBrush(gradient))

        if not self._texture.isNull():
            painter.save()
            painter.setOpacity(self._texture_opacity)
            painter.drawTiledPixmap(self.rect(), self._texture)
            painter.restore()

        sheen = QLinearGradient(rect.topLeft(), rect.bottomRight())
        sheen.setColorAt(0.0, QColor(255, 255, 255, 14))
        sheen.setColorAt(0.45, QColor(255, 255, 255, 0))
        sheen.setColorAt(1.0, QColor(0, 0, 0, 38))
        painter.fillPath(path, QBrush(sheen))
        painter.setClipping(False)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(self._outer_border, max(1.0, 1.15 * self._visual_scale)))
        painter.drawPath(path)
        inner = QRectF(rect).adjusted(
            2.0 * self._visual_scale,
            2.0 * self._visual_scale,
            -2.0 * self._visual_scale,
            -2.0 * self._visual_scale,
        )
        inner_path = QPainterPath()
        inner_radius = max(4.0 * self._visual_scale, radius - 2.0 * self._visual_scale)
        inner_path.addRoundedRect(inner, inner_radius, inner_radius)
        painter.setPen(QPen(self._inner_border, max(0.8, self._visual_scale)))
        painter.drawPath(inner_path)


def paint_radio_extender_surface(
    widget: QWidget,
    texture: QPixmap,
    scale: float,
    *,
    center_y: float | None = None,
    with_node: bool = True,
) -> None:
    """Paint Ghostblood's canonical radio-node-and-stone extender surface.

    ``with_node=False`` paints the plain function-bar card: no radio node, no
    neck, and the body starts at the widget's left edge.

    This renderer is shared by Home extenders and launch handoff so every
    radio-derived surface converges on the same visual geometry.
    """
    if widget.width() <= 1 or widget.height() <= 1:
        return

    painter = QPainter(widget)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    diameter = max(12.0, round(16 * scale))
    circle_left = max(1.0, round(1.5 * scale))
    actual_center_y = widget.height() / 2.0 if center_y is None else center_y
    circle = QRectF(
        circle_left,
        actual_center_y - diameter / 2.0,
        diameter,
        diameter,
    )
    body_left = max(22.0, round(28 * scale)) if with_node else 0.0
    radius = max(7.0, round(10 * scale))
    inset = max(0.8, scale * 0.8)
    body = QRectF(
        body_left,
        inset,
        max(1.0, widget.width() - body_left - inset),
        max(1.0, widget.height() - inset * 2),
    )

    path = QPainterPath()
    path.addRoundedRect(body, radius, radius)
    neck_top = actual_center_y - max(4.0, round(5 * scale))
    neck_bottom = actual_center_y + max(4.0, round(5 * scale))
    neck = QPainterPath()
    neck.moveTo(circle.right() - max(1.0, scale), neck_top)
    neck.lineTo(body_left + max(2.0, round(3 * scale)), neck_top)
    neck.lineTo(body_left + max(2.0, round(3 * scale)), neck_bottom)
    neck.lineTo(circle.right() - max(1.0, scale), neck_bottom)
    neck.closeSubpath()
    if with_node:
        path = path.united(neck)

    gradient = QLinearGradient(body.topLeft(), body.bottomLeft())
    gradient.setColorAt(0.0, QColor("#302F2E"))
    gradient.setColorAt(0.52, QColor("#282726"))
    gradient.setColorAt(1.0, QColor("#1F1F1E"))
    painter.fillPath(path, QBrush(gradient))
    if not texture.isNull():
        painter.save()
        painter.setClipPath(path)
        painter.setOpacity(0.22)
        painter.drawTiledPixmap(widget.rect(), texture)
        painter.restore()
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor("#5B5551"), max(1.0, scale)))
    painter.drawPath(path)

    if not with_node:
        return
    painter.setPen(QPen(QColor("#817B76"), max(1.0, scale)))
    painter.setBrush(QColor("#242322"))
    painter.drawEllipse(circle)
    inset_dot = max(3.0, round(4 * scale))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#A13A38"))
    painter.drawEllipse(circle.adjusted(inset_dot, inset_dot, -inset_dot, -inset_dot))
