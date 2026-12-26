from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


QUEUE_STATUSES = frozenset(
    {"waiting", "checking", "downloading", "processing", "completed", "failed", "cancelled"}
)


QUALITY_LEVELS = ("Lowest", "Low", "Medium", "High", "Highest")


@dataclass
class QueueItem:
    url: str
    title: str = ""
    source_url: str = ""
    source_title: str = ""
    artist_name: str = ""
    artist_override: str = ""
    filename_override: str = ""
    folder_name: str = ""
    is_live: bool = False
    resolver_profile_id: str = ""
    resolver_profile_name: str = ""
    resolution_state: str = ""
    resolved_url: str = ""
    resolver_method: str = ""
    request_headers: tuple[tuple[str, str], ...] = ()
    cookie_file: str = ""
    temporary_source: bool = False
    has_audio: bool | None = None
    has_video: bool | None = None
    media_items: tuple[dict, ...] = ()
    capability_evidence: tuple[str, ...] = ()
    item_key: str = ""
    available_formats: tuple[dict, ...] = ()
    source_type: str = "queue"
    status: str = "waiting"
    output_path: str = ""
    error: str = ""
    # Optional quality chosen for this one video (for example in Preview). Empty
    # means the queue-wide quality applies.
    quality: str = ""
    # Optional folder chosen for this one item in the location step. Empty means
    # the queue's destination.
    destination: str = ""

    def __post_init__(self) -> None:
        self.url = str(self.url or "").strip()
        self.title = str(self.title or self.url).strip() or self.url
        self.source_url = str(self.source_url or self.url).strip() or self.url
        self.source_title = str(self.source_title or "").strip()
        self.artist_name = str(self.artist_name or "").strip()
        self.artist_override = str(self.artist_override or "").strip()
        self.filename_override = str(self.filename_override or "").strip()
        self.folder_name = str(self.folder_name or "").strip()
        self.resolver_profile_id = str(self.resolver_profile_id or "").strip()
        self.resolver_profile_name = str(self.resolver_profile_name or "").strip()
        self.resolution_state = str(self.resolution_state or "").strip()
        self.resolved_url = str(self.resolved_url or "").strip()
        self.resolver_method = str(self.resolver_method or "").strip()
        self.request_headers = tuple(
            (str(name), str(value))
            for name, value in self.request_headers
            if str(name).strip() and value is not None
        )
        self.cookie_file = str(self.cookie_file or "").strip()
        self.item_key = str(self.item_key or "").strip()
        self.available_formats = tuple(dict(item) for item in self.available_formats if isinstance(item, dict))
        self.media_items = tuple(dict(item) for item in self.media_items if isinstance(item, dict))
        self.capability_evidence = tuple(str(value) for value in self.capability_evidence if str(value).strip())
        self.source_type = str(self.source_type or "queue").strip() or "queue"
        self.output_path = str(self.output_path or "").strip()
        self.error = str(self.error or "").strip()
        self.quality = str(self.quality or "").strip()
        self.destination = str(self.destination or "").strip()
        if self.quality not in QUALITY_LEVELS:
            self.quality = ""
        self.set_status(self.status)

    def set_status(self, status: str) -> None:
        normalized = str(status or "waiting").strip().lower()
        self.status = normalized if normalized in QUEUE_STATUSES else "waiting"

    def to_display_dict(self) -> dict[str, object]:
        return {
            "url": self.url,
            "title": self.title,
            "source_url": self.source_url,
            "source_title": self.source_title,
            "artist_name": self.artist_name,
            "artist_override": self.artist_override,
            "filename_override": self.filename_override,
            "folder_name": self.folder_name,
            "is_live": self.is_live,
            "resolver_profile_id": self.resolver_profile_id,
            "resolver_profile_name": self.resolver_profile_name,
            "resolution_state": self.resolution_state,
            "resolved_url": self.resolved_url,
            "resolver_method": self.resolver_method,
            "request_headers": self.request_headers,
            "cookie_file": self.cookie_file,
            "temporary_source": self.temporary_source,
            "has_audio": self.has_audio,
            "has_video": self.has_video,
            "media_items": self.media_items,
            "capability_evidence": self.capability_evidence,
            "item_key": self.item_key,
            "available_formats": self.available_formats,
            "source_type": self.source_type,
            "status": self.status,
            "output_path": self.output_path,
            "error": self.error,
            "quality": self.quality,
        }


@dataclass
class QueueRun:
    items: list[QueueItem]
    destination: Path
    name: str
    quality: str
    media_mode: str
    index: int = 0
    cancel_requested: bool = False
    # The quality card's Audio Format for this queue ("" = use the setting).
    audio_format: str = ""
    counts: dict[str, int] = field(
        default_factory=lambda: {"completed": 0, "failed": 0, "cancelled": 0}
    )

    @property
    def total(self) -> int:
        return len(self.items)

    @property
    def finished(self) -> bool:
        return self.index >= self.total

    @property
    def current(self) -> QueueItem | None:
        return None if self.finished else self.items[self.index]

    def destination_for(self, item: QueueItem) -> Path:
        base = Path(item.destination) if item.destination else self.destination
        return base / item.folder_name if item.folder_name else base

    def mark_current(self, status: str) -> QueueItem | None:
        item = self.current
        if item is None:
            return None
        item.set_status(status)
        if item.status in self.counts:
            self.counts[item.status] += 1
        return item

    def advance(self) -> None:
        if not self.finished:
            self.index += 1

    def cancel_remaining(self) -> list[tuple[int, QueueItem]]:
        cancelled: list[tuple[int, QueueItem]] = []
        for index in range(self.index, self.total):
            item = self.items[index]
            if item.status not in {"waiting", "checking"}:
                continue
            item.set_status("cancelled")
            self.counts["cancelled"] += 1
            cancelled.append((index, item))
        self.index = self.total
        return cancelled

    def overall_percent(self, item_percent: float | None) -> float | None:
        if item_percent is None or not self.items:
            return None
        bounded = max(0.0, min(100.0, float(item_percent)))
        return min(100.0, (self.index + bounded / 100.0) / self.total * 100.0)
