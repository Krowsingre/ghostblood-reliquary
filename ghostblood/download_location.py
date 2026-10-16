"""Canonical pre-download location and naming state.

The location UI owns one immutable plan while it is active. Browser navigation,
artist edits, filename edits, and the rendered output preview are all derived
from this object so Confirm can hand the controller one coherent snapshot
instead of three independently reconstructed values.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import re


_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}


def avoid_reserved_name(name: str) -> str:
    """Prefix a Windows device name such as CON or NUL so it can be created."""
    if name and name.split(".", 1)[0].upper() in _RESERVED_NAMES:
        return f"_{name}"
    return name


def safe_output_component(value: str) -> str:
    """Normalize one user-visible output path component for Windows-safe use."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(value or "")).strip().rstrip(". ")
    cleaned = cleaned[:180].rstrip(". ")
    if not cleaned:
        return ""
    return avoid_reserved_name(cleaned)


@dataclass(frozen=True)
class DownloadLocationPlan:
    """One coherent location-stage snapshot for a pending download queue."""

    source_url: str
    media_mode: str
    destination_directory: Path
    queue_name: str = "Download Queue"
    item_count: int = 1
    resolved_title: str = ""
    detected_artist: str = ""
    artist_information_missing: bool | None = None
    original_filename: str = ""
    artist_name: str = ""
    filename: str = ""
    resolver_profile_id: str = ""
    resolver_profile_name: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "source_url", str(self.source_url or "").strip())
        object.__setattr__(self, "media_mode", str(self.media_mode or "").strip().lower())
        object.__setattr__(
            self,
            "destination_directory",
            Path(self.destination_directory).expanduser(),
        )
        object.__setattr__(self, "queue_name", str(self.queue_name or "Download Queue").strip() or "Download Queue")
        object.__setattr__(self, "item_count", max(1, int(self.item_count or 1)))
        for field_name in (
            "resolved_title",
            "detected_artist",
            "original_filename",
            "artist_name",
            "filename",
            "resolver_profile_id",
            "resolver_profile_name",
        ):
            object.__setattr__(
                self,
                field_name,
                str(getattr(self, field_name) or "").strip(),
            )
        if self.artist_information_missing is None:
            object.__setattr__(
                self,
                "artist_information_missing",
                not bool(self.detected_artist),
            )
        else:
            object.__setattr__(
                self,
                "artist_information_missing",
                bool(self.artist_information_missing),
            )
        if self.item_count != 1:
            object.__setattr__(self, "filename", "")

    @property
    def filename_editable(self) -> bool:
        return self.item_count == 1

    @property
    def artist_missing(self) -> bool:
        return bool(self.artist_information_missing)

    @staticmethod
    def _single_component(value: str) -> str:
        return safe_output_component(value)

    @property
    def output_preview_path(self) -> Path:
        """Return the path currently represented by the location controls.

        The filename may still be a logical pre-download name rather than a
        filesystem-created file. This property is the canonical preview shown
        by the path bar, not a claim that the output already exists.
        """
        preview = Path(self.destination_directory)
        artist = self._single_component(self.artist_name)
        filename = self._single_component(self.filename) if self.filename_editable else ""
        if artist:
            preview = preview / artist
        if filename:
            preview = preview / filename
        return preview

    def with_destination(self, value: str | Path) -> "DownloadLocationPlan":
        return replace(self, destination_directory=Path(value).expanduser())

    def with_metadata(
        self,
        *,
        artist_name: str | None = None,
        filename: str | None = None,
    ) -> "DownloadLocationPlan":
        updates: dict[str, object] = {}
        if artist_name is not None:
            updates["artist_name"] = str(artist_name).strip()
        if filename is not None:
            updates["filename"] = str(filename).strip() if self.filename_editable else ""
        return replace(self, **updates)
