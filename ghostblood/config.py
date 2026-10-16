from __future__ import annotations

from dataclasses import dataclass

from .version import APP_VERSION as APP_VERSION


APP_NAME = "Ghostblood Reliquary"
ORGANIZATION_NAME = "Krowsingre"


@dataclass(frozen=True)
class WindowSpec:
    base_width: int = 720
    base_height: int = 450
    min_scale: float = 0.75
    max_scale: float = 1.75
    resize_border: int = 7
    corner_radius: int = 11
    title_bar_height: int = 52
    menu_bar_height: int = 0

    @property
    def aspect_ratio(self) -> float:
        return self.base_width / self.base_height

    def reference_width(self) -> int:
        return self.base_width

    def size_for_scale(self, scale: float) -> tuple[int, int]:
        return (
            round(self.base_width * scale),
            round(self.base_height * scale),
        )


WINDOW = WindowSpec()
