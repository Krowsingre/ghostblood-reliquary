"""Canonical source-to-execution planning for downloads, queues, and redownloads."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from .download_location import avoid_reserved_name
from .download_queue import QueueItem
from .media_capabilities import compatibility_error
from .media_identity import media_url_key, source_item_key
from .selection_identity import (
    RESELECT_MESSAGE,
    compose_item_key,
    duration_contradicts,
    inner_item_key,
    parse_item_key,
)
from .output_contract import OutputContract
from .profiles import DownloadProfile
from .source_resolver import ResolvedSource


QUALITY_CHOICES = ("Lowest", "Low", "Medium", "High", "Highest")


class PlanningError(ValueError):
    """Raised when a resolved source cannot become one unambiguous execution plan."""


def media_item_key(url: str) -> str:
    """Backward-compatible URL identity helper used only as a fallback."""
    return media_url_key(url)


def safe_name(value: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(value or ""))
    return avoid_reserved_name(cleaned.strip().rstrip(". ")[:120].rstrip(". ")) or "Media Group"


def queue_items_from_source(source: ResolvedSource) -> list[QueueItem]:
    """Expand a resolved source into exactly one QueueItem per media item."""
    if not source.success:
        raise PlanningError(source.error or "The source could not be resolved.")

    descriptors = source.media_items or source.entries or (
        {
            "url": source.resolved_url or source.original_url,
            "has_audio": source.has_audio,
            "has_video": source.has_video,
            "is_live": source.is_live,
            "available_formats": source.available_formats,
            "request_headers": source.request_headers,
            "cookie_file": source.cookie_file,
            "temporary_source": source.temporary_source,
            "direct": source.method in {"direct-media", "hls", "dash"},
        },
    )
    grouped = source.is_grouped or len(descriptors) > 1
    items: list[QueueItem] = []
    keys: set[str] = set()

    for descriptor_index, raw_descriptor in enumerate(descriptors, 1):
        descriptor = dict(raw_descriptor)
        target = str(
            descriptor.get("url") or source.resolved_url or source.original_url
        ).strip()
        if not target:
            raise PlanningError(
                "The source returned a media item without a usable download target."
            )

        gallery = source.method == "gallery-dl" or source.profile_id == "gallery-dl"
        direct_gallery_item = bool(descriptor.get("direct"))
        handler_backed = bool(descriptor.get("handler_backed"))
        if gallery:
            # The resolver owns executor authority. Legacy/pre-Pass-34 gallery
            # descriptors did not carry these fields, so queue normalization
            # reconstructs only the safe information that is intrinsic to the
            # current resolved collection: its handler profile, source URL, and
            # 1-based file position.
            descriptor.setdefault("execution_profile_id", source.profile_id or "gallery-dl")
            descriptor.setdefault(
                "handler_source_url",
                source.resolved_url or source.original_url,
            )
            if direct_gallery_item and not descriptor.get("handler_item_index"):
                descriptor["handler_item_index"] = descriptor_index
        if gallery and not direct_gallery_item:
            if grouped or len(descriptors) != 1 or not handler_backed:
                raise PlanningError(
                    "This source did not expose individual media URLs. "
                    "Ghostblood cannot build a per-file download plan."
                )

        key = str(descriptor.get("item_key") or "").strip()
        if gallery and direct_gallery_item and not key:
            key = source_item_key(
                original_url=source.original_url,
                resolver_method=source.method,
                metadata=descriptor.get("metadata"),
                resolved_url=target,
                single_item=len(descriptors) == 1,
            )
        if gallery and direct_gallery_item and not key:
            raise PlanningError(
                "The source returned a gallery item without a stable identity."
            )
        if key and key in keys:
            raise PlanningError(
                "The source returned ambiguous duplicate media identities. "
                "No download was started."
            )
        if key:
            keys.add(key)

        # A gallery item retains the durable source URL for future refresh while
        # its direct media URL remains transient resolver state. The execution
        # plan later decides whether the handler-owned source or a separately
        # proven independent target is the actual transfer target.
        canonical = source.original_url if gallery or not grouped else target
        resolved = target if gallery or grouped else (source.resolved_url or target)
        title = str(
            descriptor.get("title") or source.media_title or target
        ).strip() or target
        artist = str(
            descriptor.get("artist_name") or source.artist_name or ""
        ).strip()
        folder_name = safe_name(source.source_title or source.media_title) if grouped else ""

        headers = tuple(descriptor.get("request_headers") or source.request_headers)
        cookie_file = str(descriptor.get("cookie_file") or source.cookie_file)
        available_formats = tuple(
            descriptor.get("available_formats") or source.available_formats
        )
        item = QueueItem(
            url=canonical,
            source_url=source.original_url,
            source_title=str(source.source_title or source.media_title or "").strip(),
            title=title,
            artist_name=artist,
            folder_name=folder_name,
            is_live=bool(descriptor.get("is_live", source.is_live)),
            resolver_profile_id=source.profile_id,
            resolver_profile_name=source.profile_name,
            resolution_state=source.resolution_state,
            resolved_url=resolved,
            resolver_method=source.method,
            request_headers=headers,
            cookie_file=cookie_file,
            temporary_source=(
                bool(descriptor.get("temporary_source")) or source.temporary_source
            ),
            has_audio=descriptor.get("has_audio", source.has_audio),
            has_video=descriptor.get("has_video", source.has_video),
            media_items=(dict(descriptor),),
            capability_evidence=tuple(
                descriptor.get("capability_evidence") or source.capability_evidence
            ),
            item_key=_planned_item_key(
                source,
                canonical,
                key if gallery and direct_gallery_item else "",
                grouped,
            ),
            available_formats=available_formats,
            source_type="gallery_item" if gallery else ("group_item" if grouped else "download"),
        )
        items.append(item)

    return items


def _planned_item_key(
    source: ResolvedSource, canonical: str, entry_key: str, grouped: bool
) -> str:
    """The item_key a queue item keeps through retries, refreshes and history.

    An item whose durable address is a discovery page (it was one of several
    files found there) carries the chosen file's identity, so a refresh of the
    page can find that same file again. Entry keys inside a chosen gallery stay
    inside it. Other items keep their existing key.
    """
    if source.selection_key and canonical == source.original_url:
        return compose_item_key(
            source.selection_key,
            None if grouped else source.selection_duration,
            inner=entry_key,
        )
    return entry_key


def _legacy_matches(items: list[QueueItem], stable_key: str) -> list[QueueItem]:
    matches = [item for item in items if inner_item_key(item.item_key) == stable_key]
    # Pass 33 introduces versioned extractor/source identities. History from
    # earlier builds stored an unversioned hash of the direct gallery URL, so
    # retain a bounded compatibility match for those records. This does not
    # make the direct URL the new item's identity; a successful refresh is
    # immediately rebound to the current v2 item key.
    if not matches and not stable_key.startswith("v2:"):
        matches = [
            item
            for item in items
            if item.source_type == "gallery_item"
            and item.resolved_url
            and media_item_key(item.resolved_url) == stable_key
        ]
    return matches


def select_source_item(source: ResolvedSource, item_key: str = "") -> QueueItem:
    """Select the same planned item after a source refresh, or fail closed.

    Three identity states (see selection_identity.py):

    * verified (``v3:``): the same file must be found again on the page, and its
      duration must not contradict the stored one;
    * unverified (``v3u:``): never guessed, the user chooses again;
    * legacy (empty, ``v2:`` or older): the earlier rules, except that a page
      that now offers several files asks for a new choice.
    """
    parsed = parse_item_key(item_key)
    if parsed.kind == "unverified":
        raise PlanningError(RESELECT_MESSAGE)
    candidates = tuple(source.candidates) or (source,)

    if parsed.kind == "verified":
        matches = [
            candidate
            for candidate in candidates
            if candidate.selection_key == parsed.key
            and not duration_contradicts(parsed.duration, candidate.selection_duration)
        ]
        if len(matches) != 1:
            raise PlanningError(RESELECT_MESSAGE)
        items = queue_items_from_source(matches[0])
        if parsed.inner:
            found = [item for item in items if inner_item_key(item.item_key) == parsed.inner]
        else:
            found = items if len(items) == 1 else []
        if len(found) != 1:
            raise PlanningError(RESELECT_MESSAGE)
        return found[0]

    stable_key = parsed.key
    if len(candidates) > 1:
        if stable_key:
            pooled = [
                item
                for candidate in candidates
                for item in queue_items_from_source(candidate)
            ]
            matches = _legacy_matches(pooled, stable_key)
            if len(matches) == 1:
                return matches[0]
        raise PlanningError(RESELECT_MESSAGE)

    items = queue_items_from_source(source)
    if stable_key:
        matches = _legacy_matches(items, stable_key)
        if len(matches) != 1:
            raise PlanningError(
                "The selected media item is no longer identifiable in this source. "
                "Start a new download to review its current contents."
            )
        return matches[0]
    if len(items) != 1:
        raise PlanningError(
            "This URL resolves to multiple media items. "
            "Start a normal download to review the current group."
        )
    return items[0]


def quality_sort(mode: str, quality: str) -> str:
    if quality not in QUALITY_CHOICES:
        raise PlanningError("The requested quality is invalid.")
    if mode == "audio":
        return {
            "Lowest": "+abr,+asr,+channels",
            "Low": "abr:128",
            "Medium": "abr:192",
            "High": "abr:256",
            "Highest": "abr,asr,channels",
        }[quality]
    if mode == "video":
        return {
            "Lowest": "+res,+fps,+hdr:12",
            "Low": "res:480,fps,hdr:12",
            "Medium": "res:720,fps,hdr:12",
            "High": "res:1080,fps,hdr:12",
            "Highest": "res,fps,hdr:12",
        }[quality]
    raise PlanningError("The requested media mode is invalid.")


def format_selector(mode: str, quality: str, live: bool = False) -> str:
    if quality not in QUALITY_CHOICES:
        raise PlanningError("The requested quality is invalid.")
    if mode not in {"audio", "video"}:
        raise PlanningError("The requested media mode is invalid.")
    if live:
        return "bestaudio/best" if mode == "audio" else "best"
    if mode == "audio":
        return "worstaudio/worst" if quality == "Lowest" else "bestaudio/best"
    return (
        "worstvideo*+worstaudio/worst"
        if quality == "Lowest"
        else "bestvideo*+bestaudio/best"
    )


@dataclass(frozen=True)
class ExecutionPlan:
    contract: OutputContract
    original_url: str
    # Current resolved media URL is transient resolver state. `target_url` is
    # the URL the selected execution handler must receive, which can instead be
    # the handler-owned source page (for example gallery-dl plus --range).
    resolved_url: str
    target_url: str
    item_key: str
    profile_id: str
    handler: str
    destination: Path
    request_headers: tuple[tuple[str, str], ...]
    cookie_file: str
    is_live: bool
    selector: str
    sort: str
    processing: tuple[str, ...]
    available_formats: tuple[dict, ...]
    artist_override: str
    filename_override: str
    # 1-based exact file selector for handler-owned collection execution. It is
    # intentionally not persisted in history because refresh can reorder items;
    # the stable item_key is reselected first and a fresh index is planned.
    handler_item_index: int = 0

    def history_summary(self) -> dict[str, object]:
        return {
            # Do not persist signed direct URLs or request headers in history.
            # The stable item key is sufficient for exact-item redownload.
            "item_key": self.item_key,
            "profile_id": self.profile_id,
            "handler": self.handler,
            "selector": self.selector,
            "sort": self.sort,
            "processing": list(self.processing),
        }


def build_execution_plan(
    item: QueueItem,
    mode: str,
    quality: str,
    destination: Path,
    profiles: list[DownloadProfile],
) -> ExecutionPlan:
    """Combine one normalized item with the requested output contract."""
    error = compatibility_error(
        mode, item.media_items, item.has_audio, item.has_video
    )
    if error:
        raise PlanningError(error)
    if quality not in QUALITY_CHOICES:
        raise PlanningError("The requested quality is invalid.")
    if len(item.media_items) > 1:
        raise PlanningError("A download plan must contain exactly one media item.")

    # Resolver and executor are separate decisions, but executor authority is
    # explicit. A gallery-dl result remains gallery-dl-owned by default; exact
    # collection selection is expressed with its 1-based handler_item_index.
    # Another handler may execute a gallery-origin direct target only when the
    # normalized descriptor explicitly marks that target as independently owned.
    gallery_origin = item.resolver_method == "gallery-dl" or item.resolver_profile_id == "gallery-dl"
    descriptor = item.media_items[0] if item.media_items else {}
    direct_gallery_item = bool(gallery_origin and descriptor.get("direct"))
    handler_backed = bool(gallery_origin and descriptor.get("handler_backed") and not descriptor.get("direct"))
    execution_profile_id = str(
        descriptor.get("execution_profile_id") or item.resolver_profile_id
    ).strip()
    if not execution_profile_id:
        raise PlanningError("The resolved download profile is no longer available.")

    profile = next(
        (profile for profile in profiles if profile.id == execution_profile_id and profile.enabled),
        None,
    )
    if profile is None:
        raise PlanningError("The resolved execution profile is unavailable.")
    if not profile.supports_mode(mode):
        raise PlanningError(f"{profile.name}: {mode} is disabled")

    handler_item_index = 0
    target_url = item.resolved_url or item.url
    if gallery_origin:
        if profile.handler == "gallery-dl":
            handler_source_url = str(
                descriptor.get("handler_source_url") or item.url
            ).strip()
            if not handler_source_url:
                raise PlanningError("The selected gallery item has no handler source URL.")
            target_url = handler_source_url
            if direct_gallery_item:
                if not item.item_key or not item.resolved_url:
                    raise PlanningError("The selected gallery item has no stable download target.")
                try:
                    handler_item_index = int(descriptor.get("handler_item_index") or 0)
                except (TypeError, ValueError):
                    handler_item_index = 0
                if handler_item_index < 1:
                    raise PlanningError(
                        "The selected gallery item has no exact handler item selector."
                    )
            elif not handler_backed:
                raise PlanningError(
                    "This gallery source is not safe for handler-backed execution."
                )
        elif profile.handler == "yt-dlp":
            # This route is intentionally opt-in. A direct URL merely existing
            # is not proof that it is independent of gallery-dl's extractor,
            # request state, cookies, or refresh lifecycle.
            if not (
                direct_gallery_item
                and descriptor.get("independent_target")
                and item.item_key
                and item.resolved_url
            ):
                raise PlanningError(
                    "The selected gallery item has not been proven independently executable."
                )
            target_url = item.resolved_url
        else:
            raise PlanningError("The selected gallery item has no supported execution handler.")
    elif execution_profile_id != item.resolver_profile_id:
        raise PlanningError("The execution plan no longer matches the resolved source.")

    processing: tuple[str, ...]
    if mode == "audio" and not item.is_live:
        processing = ("extract_audio",)
    elif mode == "video":
        processing = ("merge_mp4",)
    else:
        processing = ()

    return ExecutionPlan(
        contract=OutputContract(mode, quality),
        original_url=item.url,
        resolved_url=item.resolved_url or item.url,
        target_url=target_url,
        item_key=item.item_key,
        profile_id=profile.id,
        handler=profile.handler,
        destination=Path(destination),
        request_headers=item.request_headers,
        cookie_file=item.cookie_file,
        is_live=item.is_live,
        selector=format_selector(mode, quality, item.is_live),
        sort=quality_sort(mode, quality),
        processing=processing,
        available_formats=item.available_formats,
        artist_override=item.artist_override,
        filename_override=item.filename_override,
        handler_item_index=handler_item_index,
    )
