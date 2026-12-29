"""Identity of a file the user chose on a page with several media sources.

When a page offers several files, the user's choice has to survive queueing,
retries, source refreshes, restarts and history. A choice is identified only by
evidence tied to the media itself:

* a site-specific extractor's own media id (never a generic page extractor's id,
  which yt-dlp derives from the page address);
* the stable address of a direct media *file* (signing parameters removed).

A reusable manifest address, a frame position, a player index, a poster or a
title are never an identity on their own. They are kept only as supporting
evidence that can contradict a match.

Three identity states are stored in the queue/history ``item_key`` string, which
already travels through every queue item, download request, plan and history
record:

* ``v3:<hash>[~d<seconds>][~i<inner key>]``: a verified choice. On refresh the
  same candidate must be found again, and the duration must not contradict it.
* ``v3u:<random>``: a choice with no reliable identity. A refresh never guesses:
  the user is asked to choose again.
* anything else (empty, ``v2:``, older hashes): legacy keys, handled by the
  existing compatibility rules.
"""
from __future__ import annotations

import hashlib
import json
import secrets
from dataclasses import dataclass
from typing import Any, Mapping
from urllib.parse import urlsplit

from .media_identity import stable_url_identity

VERIFIED_PREFIX = "v3:"
UNVERIFIED_PREFIX = "v3u:"
DURATION_TOLERANCE_S = 2.0

# yt-dlp names for page-level extractors whose ids come from the page address
# (or from the media file name), not from a media catalogue.
GENERIC_EXTRACTORS = frozenset({"generic", "genericie", "html5mediaembed", "html5"})
# gallery-dl categories that are not tied to one site.
GENERIC_GALLERY_CATEGORIES = frozenset({"directlink", "generic"})

_MANIFEST_SUFFIXES = (".m3u8", ".m3u", ".mpd")

RESELECT_MESSAGE = (
    "The file you chose on this page can't be identified again. "
    "Start a new download and choose it again."
)


def is_generic_extractor(name: object) -> bool:
    return str(name or "").strip().casefold() in GENERIC_EXTRACTORS


def is_generic_gallery_category(name: object) -> bool:
    return str(name or "").strip().casefold() in GENERIC_GALLERY_CATEGORIES


def _is_manifest(url: str) -> bool:
    path = urlsplit(str(url or "")).path.casefold()
    return path.endswith(_MANIFEST_SUFFIXES)


def _number(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if parsed != parsed or parsed <= 0 or parsed in {float("inf")}:
        return None
    return parsed


def media_evidence_key(
    *,
    method: str,
    resolved_url: str,
    metadata: Mapping[str, Any] | None,
    authoritative_extractor: bool,
    media_url: str = "",
) -> str:
    """Return a ``v3:`` key built from media-level evidence, or ``""``.

    ``authoritative_extractor`` is true only when a site-specific extractor (not
    a page-level generic one) produced the metadata.
    """
    meta = dict(metadata or {})
    extractor = str(meta.get("extractor_key") or meta.get("extractor") or "").strip()
    media_id = str(meta.get("id") or "").strip()
    category = str(meta.get("category") or "").strip()
    payload: dict[str, Any] | None = None
    if (
        authoritative_extractor
        and extractor
        and media_id
        and not is_generic_extractor(extractor)
    ):
        payload = {"extractor": extractor.casefold(), "id": media_id}
    elif authoritative_extractor and category and not is_generic_gallery_category(category):
        # A site-specific gallery: its own source address identifies it.
        source = stable_url_identity(str(meta.get("_handler_source_url") or resolved_url))
        if source:
            payload = {"gallery": category.casefold(), "source": source}
    if payload is None:
        target = str(media_url or "").strip()
        if not target and method in {"direct-media"}:
            target = str(resolved_url or "").strip()
        if target and not _is_manifest(target) and method != "hls" and method != "dash":
            stable = stable_url_identity(target)
            if stable:
                payload = {"file": stable}
    if payload is None:
        return ""
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return VERIFIED_PREFIX + hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:40]


def new_unverified_key() -> str:
    return UNVERIFIED_PREFIX + secrets.token_hex(12)


@dataclass(frozen=True)
class SelectionKey:
    kind: str  # "verified", "unverified" or "legacy"
    key: str = ""
    duration: float | None = None
    inner: str = ""
    raw: str = ""


def compose_item_key(selection_key: str, duration: float | None = None, inner: str = "") -> str:
    """The item_key stored for one queue item from a chosen candidate."""
    key = str(selection_key or "").strip()
    if key.startswith(UNVERIFIED_PREFIX):
        return key
    if not key.startswith(VERIFIED_PREFIX):
        return str(inner or "").strip()
    parts = [key]
    seconds = _number(duration)
    if seconds is not None:
        parts.append(f"d{seconds:.1f}")
    inner = str(inner or "").strip()
    if inner:
        parts.append(f"i{inner}")
    return "~".join(parts)


def parse_item_key(value: str) -> SelectionKey:
    raw = str(value or "").strip()
    if raw.startswith(UNVERIFIED_PREFIX):
        return SelectionKey("unverified", key=raw, raw=raw)
    if not raw.startswith(VERIFIED_PREFIX):
        return SelectionKey("legacy", key=raw, raw=raw)
    key, *rest = raw.split("~")
    duration: float | None = None
    inner = ""
    for index, part in enumerate(rest):
        if part.startswith("d") and duration is None and not inner:
            duration = _number(part[1:])
        elif part.startswith("i"):
            # The inner key is last and may itself contain "~".
            inner = "~".join([part[1:], *rest[index + 1:]])
            break
    return SelectionKey("verified", key=key, duration=duration, inner=inner, raw=raw)


def inner_item_key(value: str) -> str:
    """The per-entry (legacy/v2) key inside an item_key, or the key itself."""
    parsed = parse_item_key(value)
    if parsed.kind == "verified":
        return parsed.inner
    if parsed.kind == "unverified":
        return ""
    return parsed.key


def duration_contradicts(stored: float | None, current: float | None) -> bool:
    if stored is None or current is None:
        return False
    return abs(float(stored) - float(current)) > DURATION_TOLERANCE_S
