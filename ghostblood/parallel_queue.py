from __future__ import annotations

import hashlib
from urllib.parse import urlparse

from .download_queue import QueueItem

MAX_PARALLEL = 3

# Recognised platforms serve many simultaneous requests without trouble, so
# they get no per-host limit. Everything else (file hosts, scanned pages) is
# kept to one transfer per source site.
PLATFORM_SUFFIXES = (
    "youtube.com", "youtu.be", "vimeo.com", "twitch.tv", "tiktok.com", "instagram.com",
    "facebook.com", "fb.watch", "twitter.com", "x.com", "dailymotion.com",
    "soundcloud.com", "reddit.com", "bandcamp.com", "bilibili.com",
)

THROTTLE_MARKERS = (
    "429", "too many requests", "rate limit", "rate-limit", "connection refused",
    "connection reset", "temporarily blocked",
)


def source_host(item: QueueItem) -> str:
    host = (urlparse(item.source_url or item.url).hostname or "").casefold()
    return host[4:] if host.startswith("www.") else host


def is_platform(host: str) -> bool:
    return any(host == s or host.endswith("." + s) for s in PLATFORM_SUFFIXES)


def looks_throttled(message: str) -> bool:
    lowered = str(message or "").casefold()
    return any(marker in lowered for marker in THROTTLE_MARKERS)


def partial_key(run_name: str, index: int, item: QueueItem, mode: str, quality: str) -> str:
    """Stable per-item key so a returned item continues from its partial file."""
    raw = "|".join((run_name, str(index), item.source_url, item.url, item.item_key, mode, quality))
    return hashlib.sha1(raw.encode("utf-8", errors="ignore")).hexdigest()[:24]


class ParallelPlan:
    """Decides which waiting queue item may start next (pure logic, no Qt)."""

    def __init__(self, items: list[QueueItem], limit: int) -> None:
        self.items = items
        self.limit = max(1, min(MAX_PARALLEL, int(limit)))
        self.running: dict[int, str] = {}
        self.started: set[int] = set()
        self.returned: list[int] = []
        self.throttled_hosts: set[str] = set()

    # -- state changes -------------------------------------------------
    def mark_started(self, index: int) -> None:
        self.running[index] = source_host(self.items[index])
        self.started.add(index)
        if index in self.returned:
            self.returned.remove(index)

    def mark_finished(self, index: int) -> None:
        self.running.pop(index, None)

    def return_to_queue(self, index: int) -> None:
        """Put a stopped item behind everything else that is waiting."""
        self.running.pop(index, None)
        self.started.discard(index)
        if index not in self.returned:
            self.returned.append(index)

    def throttle(self, host: str) -> None:
        if host:
            self.throttled_hosts.add(host)

    # -- decisions -----------------------------------------------------
    def _waiting(self) -> list[int]:
        fresh = [
            i for i, item in enumerate(self.items)
            if item.status == "waiting" and i not in self.started and i not in self.returned
        ]
        again = [i for i in self.returned if self.items[i].status == "waiting"]
        return fresh + again

    def has_waiting(self) -> bool:
        return bool(self._waiting())

    def pick_next(self) -> int | None:
        if len(self.running) >= self.limit:
            return None
        if any(self.items[i].is_live for i in self.running):
            return None  # a live recording runs alone
        for index in self._waiting():
            item = self.items[index]
            if item.is_live:
                if self.running:
                    continue
                return index
            host = source_host(item)
            single = (not is_platform(host)) or host in self.throttled_hosts
            if single and host and host in self.running.values():
                continue
            return index
        return None

    def is_idle(self) -> bool:
        return not self.running and not self._waiting()
