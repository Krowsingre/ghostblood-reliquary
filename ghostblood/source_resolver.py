from __future__ import annotations

import ast
import html
import inspect
import threading
import time
import http.cookiejar
import json
import re
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.request
from dataclasses import dataclass, field, replace
from enum import Enum
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Any, Callable, Iterable
from urllib.parse import unquote, urljoin, urlparse

from .capabilities import javascript_runtime_hint
from .failure_evidence import http_status, primary_error
from .profiles import DownloadProfile, is_probable_url
from .media_capabilities import normalize_capabilities
from .media_identity import TEMPORARY_QUERY_KEYS, source_item_key, stable_url_identity
from .selection_identity import (
    is_generic_extractor,
    is_generic_gallery_category,
    media_evidence_key,
    new_unverified_key,
)
from .runtime_tools import sandbox_ready_which as sandbox_which, ytdlp_runtime_args
from .site_sessions import SiteSessionStore, browser_cookie_args


class ResolutionState(str, Enum):
    DOWNLOADABLE = "downloadable"
    AUTHENTICATION_REQUIRED = "authentication_required"
    MEDIA_UNAVAILABLE = "media_unavailable"
    UNSUPPORTED = "unsupported"
    SOURCE_FAILED = "source_resolution_failed"
    DRM_PROTECTED = "drm_protected"
    NETWORK_FAILURE = "network_failure"
    INVALID_URL = "invalid_url"
    SESSION_EXPIRED = "session_expired"
    CANCELLED = "cancelled"
    RUNTIME_FAILURE = "runtime_failure"


RESOLUTION_METHODS = (
    "yt-dlp",
    "gallery-dl",
    "direct-media",
    "hls",
    "dash",
    "embedded-media",
)

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
HTML_BYTES_LIMIT = 2 * 1024 * 1024
PROBE_BYTES_LIMIT = 256 * 1024
MAX_EMBED_DEPTH = 3
MAX_EMBED_PAGES = 10

_HLS_EXTENSIONS = {".m3u8", ".m3u"}
_DASH_EXTENSIONS = {".mpd"}
_DIRECT_MEDIA_EXTENSIONS = {
    ".mp4", ".m4v", ".webm", ".mov", ".mkv", ".avi", ".flv", ".ts", ".m2ts",
    ".mp3", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wav", ".flac",
}
_HLS_CONTENT_TYPES = {
    "application/vnd.apple.mpegurl",
    "application/x-mpegurl",
    "audio/mpegurl",
    "audio/x-mpegurl",
}
_DASH_CONTENT_TYPES = {"application/dash+xml"}
# Compatibility alias retained for existing callers. Stable media identity is
# implemented in media_identity.py so resolver refresh and planning share one rule.
_TEMPORARY_QUERY_KEYS = TEMPORARY_QUERY_KEYS
_DRM_MARKERS = (
    "widevine",
    "com.apple.streamingkeydelivery",
    "playready",
    "fairplay",
    "urn:uuid:edef8ba9",
    "urn:uuid:9a04f079",
    "skd://",
)
_AUTH_PAGE_MARKERS = (
    "authentication required",
    "login required",
    "log in to continue",
    "sign in to continue",
    "you must log in",
    "please log in",
    "please sign in",
    "members only",
    "members-only",
    "private video",
)


@dataclass(frozen=True)
class ResolverDiagnostic:
    method: str
    state: ResolutionState
    detail: str = ""


@dataclass(frozen=True)
class ResolvedSource:
    success: bool
    state: ResolutionState
    original_url: str
    resolved_url: str = ""
    method: str = ""
    profile_id: str = ""
    profile_name: str = ""
    source_title: str = ""
    media_title: str = ""
    artist_name: str = ""
    is_grouped: bool = False
    entries: tuple[dict[str, Any], ...] = ()
    media_items: tuple[dict[str, Any], ...] = ()
    # Pass 3 keeps discovered logical targets separate from the one execution
    # item used by the existing workflow. Pass 4 consumes this set to present
    # explicit one/multiple/all target selection without turning discovery into
    # an executor decision.
    target_candidates: tuple[dict[str, Any], ...] = ()
    requires_target_selection: bool = False
    # Page discovery: every selectable file found on one page, each a complete
    # source of its own (handler, entries, headers, cookies, formats). The first
    # one is this result itself. Empty for ordinary single-source results.
    candidates: tuple["ResolvedSource", ...] = ()
    # Players that were found but can't be offered: (state value, host).
    restrictions: tuple[tuple[str, str], ...] = ()
    # The same players with the address to check again after signing in to
    # their own site: (state value, player URL), one per player.
    restricted_players: tuple[tuple[str, str], ...] = ()
    # Discovery stopped at a limit or the deadline before every player was checked.
    discovery_incomplete: bool = False
    # False for page-level (generic) extractor results, which must not end
    # discovery the way a site-specific extractor does.
    authoritative: bool = True
    # Identity of this file when it came from page discovery (see
    # selection_identity.py): "v3:..." verified, "v3u:..." unverified, "" none.
    selection_key: str = ""
    selection_duration: float | None = None
    has_audio: bool | None = None
    has_video: bool | None = None
    capability_evidence: tuple[str, ...] = ()
    is_live: bool = False
    protocol: str = ""
    available_formats: tuple[dict[str, str], ...] = ()
    request_headers: tuple[tuple[str, str], ...] = ()
    cookie_file: str = ""
    temporary_source: bool = False
    checked_methods: tuple[str, ...] = ()
    diagnostics: tuple[ResolverDiagnostic, ...] = ()
    error: str = ""

    @property
    def headers(self) -> dict[str, str]:
        return dict(self.request_headers)

    @property
    def checked_profiles(self) -> tuple[str, ...]:
        """Compatibility alias used by download/history UI consumers."""
        return self.checked_methods

    @property
    def resolution_state(self) -> str:
        """Stable string form used by queue/session serialization."""
        return self.state.value

    @property
    def resolver_method(self) -> str:
        """UI-facing alias for the normalized resolver method name."""
        return self.method


@dataclass(frozen=True)
class FetchResponse:
    url: str
    status: int
    content_type: str
    body: bytes
    headers: tuple[tuple[str, str], ...] = ()

    @property
    def text(self) -> str:
        charset = "utf-8"
        for name, value in self.headers:
            if name.casefold() != "content-type":
                continue
            match = re.search(r"charset=([^;\s]+)", value, flags=re.IGNORECASE)
            if match:
                charset = match.group(1).strip("\"'") or charset
                break
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


RunCapture = Callable[[list[str]], tuple[int, str | list[str]]]
SplitRunCapture = Callable[[list[str]], tuple[int, str | list[str], str | list[str]]]
StatusCallback = Callable[[str], None]
CancelCheck = Callable[[], bool]
WhichExecutable = Callable[[str], str | None]
FetchCallback = Callable[[str, dict[str, str], int], FetchResponse]


@dataclass(frozen=True)
class DynamicMediaCandidate:
    url: str
    referer: str = ""
    source: str = ""
    score: int = 0
    title: str = ""
    thumbnail: str = ""
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    group_key: str = ""


DynamicDiscoverCallback = Callable[
    [str, dict[str, str], int], tuple[DynamicMediaCandidate, ...]
]
DYNAMIC_DISCOVERY_TIMEOUT_MS = 12_000
# Hidden-browser observations per resolution, one of them kept for the parent
# page (see _DiscoveryBudget).
MAX_DYNAMIC_DISCOVERY_PAGES = 3
MAX_DYNAMIC_TARGETS = 12


def _output_text(output: str | list[str]) -> str:
    if isinstance(output, str):
        return output
    return "\n".join(str(line) for line in output)


def _last_detail(output: str | list[str], fallback: str) -> str:
    # GB-013: the tool's own error record first, never a trailing progress line.
    return primary_error(_output_text(output), fallback)


def _number(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if parsed < 0 or parsed != parsed or parsed in {float("inf"), float("-inf")}:
        return None
    return parsed


def _positive_int(value: Any) -> int | None:
    parsed = _number(value)
    if parsed is None or parsed <= 0:
        return None
    return int(parsed)


def _metadata_duration(metadata: dict[str, Any]) -> float | None:
    for value in (
        metadata.get("duration"),
        (metadata.get("format") or {}).get("duration")
        if isinstance(metadata.get("format"), dict)
        else None,
    ):
        parsed = _number(value)
        if parsed is not None and parsed > 0:
            return parsed
    streams = metadata.get("streams")
    if isinstance(streams, list):
        durations = [
            value
            for stream in streams
            if isinstance(stream, dict)
            for value in [_number(stream.get("duration"))]
            if value is not None and value > 0
        ]
        if durations:
            return max(durations)
    return None


def _metadata_dimensions(metadata: dict[str, Any]) -> tuple[int | None, int | None]:
    width = _positive_int(metadata.get("width"))
    height = _positive_int(metadata.get("height"))
    if width and height:
        return width, height
    streams = metadata.get("streams")
    if not isinstance(streams, list):
        return width, height
    video_streams = [
        stream
        for stream in streams
        if isinstance(stream, dict)
        and str(stream.get("codec_type") or "").casefold() == "video"
    ]
    if not video_streams:
        return width, height
    best = max(
        video_streams,
        key=lambda stream: (
            _positive_int(stream.get("width")) or 0
        ) * (_positive_int(stream.get("height")) or 0),
    )
    return _positive_int(best.get("width")), _positive_int(best.get("height"))


def _metadata_thumbnail(metadata: dict[str, Any]) -> str:
    direct = str(metadata.get("thumbnail") or "").strip()
    if is_probable_url(direct):
        return direct
    thumbnails = metadata.get("thumbnails")
    if isinstance(thumbnails, list):
        for item in reversed(thumbnails):
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if is_probable_url(url):
                return url
    return ""


def _metadata_title(metadata: dict[str, Any]) -> str:
    for value in (
        metadata.get("title"),
        (metadata.get("format") or {}).get("tags", {}).get("title")
        if isinstance(metadata.get("format"), dict)
        and isinstance((metadata.get("format") or {}).get("tags"), dict)
        else None,
    ):
        text = str(value or "").strip()
        if text:
            return text
    return ""


def _dynamic_target_identity(descriptor: dict[str, Any]) -> tuple[Any, ...]:
    """Group alternate renditions of one logical target, conservatively.

    Only direct evidence groups files: the same media element reporting several
    sources (its ``group_key``). A shared poster and duration are supporting
    evidence at most; two different videos often share both (a site-wide
    thumbnail, a fixed clip length), so they never group files on their own.
    """

    page = stable_url_identity(str(descriptor.get("page_url") or ""))
    group_key = str(descriptor.get("group_key") or "").strip()
    if group_key:
        return ("browser-group", page, group_key)

    url = stable_url_identity(str(descriptor.get("url") or ""))
    if url:
        return ("url", url)
    return ("url", str(descriptor.get("url") or ""))


def _dynamic_variant_rank(descriptor: dict[str, Any]) -> tuple[int, int, int, float, int]:
    role = str(descriptor.get("manifest_role") or "").casefold()
    master = 1 if role == "master" else 0
    formats = len(tuple(descriptor.get("available_formats") or ()))
    width = _positive_int(descriptor.get("width")) or 0
    height = _positive_int(descriptor.get("height")) or 0
    duration = _number(descriptor.get("duration_seconds")) or 0.0
    score = int(_number(descriptor.get("discovery_score")) or 0)
    return master, formats, width * height, duration, score


def _dynamic_primary_rank(descriptor: dict[str, Any]) -> tuple[int, float, int, int]:
    duration = _number(descriptor.get("duration_seconds")) or 0.0
    width = _positive_int(descriptor.get("width")) or 0
    height = _positive_int(descriptor.get("height")) or 0
    score = int(_number(descriptor.get("discovery_score")) or 0)
    # Known-duration targets outrank tiny auxiliary clips. Duration itself is
    # intentionally only a compatibility fallback until Pass 4 gives the user
    # explicit target choice.
    return (1 if duration > 0 else 0), duration, width * height, score


CANCEL_MESSAGE_RE = re.compile(
    r"(?:(?:the )?(?:download|operation|recording|task) (?:was )?)?"
    r"(?:cancelled|canceled)(?: by (?:the )?user)?\W*"
)


def names_missing_tool(text: str) -> bool:
    """True when a tool name is directly followed by "not found"/"missing"."""
    return any(
        re.search(
            rf"(?<![\w-]){re.escape(program)}(?![\w-])[^\n]{{0,40}}?(?:not found|missing|no such file)",
            text,
        )
        for program in ("ffmpeg", "ffprobe", "deno", "yt-dlp", "gallery-dl")
    )


def classify_resolution_failure(detail: str) -> ResolutionState:
    text = str(detail or "").casefold()

    # Real cancellation comes from the worker's own flag; only a message that
    # is entirely a cancel notice counts, never a site error mentioning it.
    if CANCEL_MESSAGE_RE.fullmatch(text.strip()):
        return ResolutionState.CANCELLED
    runtime_markers = (
        "traceback (most recent call last)",
        "modulenotfounderror",
        "failed to execute",
        "unable to execute",
        "failed to start",
        "winerror 2",
        "is not installed",
        "runtime is missing",
        "private deno runtime is missing",
        "ffmpeg not found",
        "ffprobe not found",
        "yt-dlp not found",
        "gallery-dl not found",
    )
    if any(marker in text for marker in runtime_markers) or names_missing_tool(text):
        return ResolutionState.RUNTIME_FAILURE
    # Structured evidence before phrases (GB-013): an HTTP status says more
    # than the words around it.
    status = http_status(text)
    if status == 429:
        return ResolutionState.NETWORK_FAILURE
    if status in (404, 410):
        return ResolutionState.MEDIA_UNAVAILABLE
    if status == 401:
        return ResolutionState.AUTHENTICATION_REQUIRED
    if any(token in text for token in ("drm protected", "drm-protected", "contains drm", "widevine", "fairplay")):
        return ResolutionState.DRM_PROTECTED
    if any(
        token in text
        for token in (
            "authentication required",
            "login required",
            "log in to",
            "sign in to",
            "sign-in required",
            "cookies are required",
            "use --cookies",
            "use --cookies-from-browser",
            "members-only",
            "members only",
            "private video",
            "not a bot",
        )
    ):
        return ResolutionState.AUTHENTICATION_REQUIRED
    if any(token in text for token in ("session expired", "expired session", "token expired", "expired token", "signature has expired")):
        return ResolutionState.SESSION_EXPIRED
    if any(
        token in text
        for token in (
            "video unavailable",
            "media unavailable",
            "content unavailable",
            "has been removed",
            "has been deleted",
            "not found",
            "http error 404",
            "status code 404",
        )
    ):
        return ResolutionState.MEDIA_UNAVAILABLE
    if any(
        token in text
        for token in (
            "timed out",
            "timeout",
            "temporary failure in name resolution",
            "name or service not known",
            "connection refused",
            "connection reset",
            "network is unreachable",
            "unable to download webpage",
        )
    ):
        return ResolutionState.NETWORK_FAILURE
    if any(token in text for token in ("unsupported url", "no suitable extractor", "unsupported site")):
        return ResolutionState.UNSUPPORTED
    return ResolutionState.SOURCE_FAILED


def _failure_priority(state: ResolutionState) -> int:
    return {
        ResolutionState.CANCELLED: 100,
        ResolutionState.RUNTIME_FAILURE: 95,
        ResolutionState.DRM_PROTECTED: 90,
        ResolutionState.SESSION_EXPIRED: 85,
        ResolutionState.AUTHENTICATION_REQUIRED: 80,
        ResolutionState.MEDIA_UNAVAILABLE: 70,
        ResolutionState.NETWORK_FAILURE: 60,
        ResolutionState.SOURCE_FAILED: 40,
        ResolutionState.UNSUPPORTED: 20,
        ResolutionState.INVALID_URL: 5,
        ResolutionState.DOWNLOADABLE: 0,
    }[state]


def _failure_message(state: ResolutionState) -> str:
    return {
        ResolutionState.RUNTIME_FAILURE: "Ghostblood's private media runtime failed before the source could be resolved.",
        ResolutionState.AUTHENTICATION_REQUIRED: "This source requires authentication before Ghostblood can access its media.",
        ResolutionState.MEDIA_UNAVAILABLE: "The media is unavailable or has been removed.",
        ResolutionState.UNSUPPORTED: "Ghostblood could not find a supported media source at this URL.",
        ResolutionState.SOURCE_FAILED: "Ghostblood could not resolve a downloadable media source from this URL.",
        ResolutionState.DRM_PROTECTED: "The media source appears to be DRM protected.",
        ResolutionState.NETWORK_FAILURE: "Ghostblood could not reach the media source because of a network failure.",
        ResolutionState.INVALID_URL: "Please enter a valid HTTP or HTTPS URL.",
        ResolutionState.SESSION_EXPIRED: "The saved site session or media token has expired.",
        ResolutionState.CANCELLED: "Inspection cancelled.",
        ResolutionState.DOWNLOADABLE: "",
    }[state]


def _entry_url(entry: dict[str, Any]) -> str:
    for key in ("webpage_url", "original_url", "url"):
        value = str(entry.get(key) or "").strip()
        if value.startswith(("http://", "https://")):
            return value
    return ""


def _resolved_url(payload: dict[str, Any], original_url: str) -> str:
    for key in ("webpage_url", "original_url", "url"):
        value = str(payload.get(key) or "").strip()
        if value.startswith(("http://", "https://")):
            return value
    return original_url


def decode_header_value(value: Any) -> str:
    """gallery-dl serializes header bytes as text like ``b'http://...'``; decode it."""
    text = str(value)
    if len(text) >= 3 and text[0] in {"b", "B"} and text[1] in {"'", '"'}:
        try:
            decoded = ast.literal_eval(text)
        except (SyntaxError, ValueError):
            return text
        if isinstance(decoded, bytes):
            return decoded.decode("latin-1", errors="replace")
    return text


def _decoded_header_dict(raw: dict[Any, Any]) -> dict[str, str]:
    return {
        str(name): decode_header_value(value)
        for name, value in raw.items()
        if value is not None
    }


def write_header_cookie_file(
    target: "Path",
    url: str,
    cookie_header: str,
    base_file: str = "",
) -> str:
    """Turn a ``Cookie:`` header value into a private Netscape cookie file.

    Cookies must never appear on a process command line, where other programs
    can read them. yt-dlp and gallery-dl both accept ``--cookies <file>``.
    """
    import os
    import time as _time
    from pathlib import Path

    jar = http.cookiejar.MozillaCookieJar(str(target))
    if base_file:
        try:
            jar.load(str(base_file), ignore_discard=True, ignore_expires=True)
        except (OSError, http.cookiejar.LoadError):
            pass
    host = (urlparse(url).hostname or "").strip()
    expires = int(_time.time()) + 24 * 3600
    for part in str(cookie_header or "").split(";"):
        name, separator, value = part.strip().partition("=")
        if not separator or not name or not host:
            continue
        jar.set_cookie(
            http.cookiejar.Cookie(
                0, name, value, None, False, host, True, False, "/", True,
                False, expires, False, None, None, {},
            )
        )
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    jar.save(str(path), ignore_discard=True, ignore_expires=True)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return str(path)


def _normalized_headers(payload: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    headers = payload.get("http_headers")
    if not isinstance(headers, dict):
        return ()
    normalized = [
        (str(name), str(value))
        for name, value in headers.items()
        if str(name).strip() and value is not None
    ]
    normalized.sort(key=lambda item: item[0].casefold())
    return tuple(normalized)


def _normalized_formats(payload: dict[str, Any]) -> tuple[dict[str, str], ...]:
    raw_formats = payload.get("formats")
    if not isinstance(raw_formats, list) or not raw_formats:
        raw_formats = []
        for stream in payload.get("streams", []) if isinstance(payload.get("streams"), list) else []:
            if not isinstance(stream, dict) or stream.get("codec_type") not in {"audio", "video"}:
                continue
            raw_formats.append({
                "format_id": f"stream-{stream.get('index', len(raw_formats))}",
                "vcodec": stream.get("codec_name", "") if stream.get("codec_type") == "video" else "none",
                "acodec": stream.get("codec_name", "") if stream.get("codec_type") == "audio" else "none",
                "width": stream.get("width", ""), "height": stream.get("height", ""),
                "channels": stream.get("channels", ""), "sample_rate": stream.get("sample_rate", ""),
                "protocol": payload.get("protocol", ""),
            })
        if not raw_formats and (payload.get("vcodec") or payload.get("acodec")):
            raw_formats = [payload]
    formats: list[dict[str, str]] = []
    for item in raw_formats:
        if not isinstance(item, dict):
            continue
        normalized = {
            "format_id": str(item.get("format_id") or ""),
            "url": str(item.get("url") or ""),
            "ext": str(item.get("ext") or ""),
            "resolution": str(item.get("resolution") or item.get("format_note") or ""),
            "protocol": str(item.get("protocol") or ""),
            "vcodec": str(item.get("vcodec") or ""),
            "acodec": str(item.get("acodec") or ""),
            "width": str(item.get("width") or ""),
            "height": str(item.get("height") or ""),
            "abr": str(item.get("abr") or ""),
            "channels": str(item.get("channels") or ""),
            "sample_rate": str(item.get("sample_rate") or ""),
        }
        if any(normalized.values()):
            formats.append(normalized)
    return tuple(formats)


def _payload_is_drm_only(payload: dict[str, Any]) -> bool:
    if payload.get("has_drm") is True:
        return True
    formats = payload.get("formats")
    if not isinstance(formats, list):
        return False
    usable = [item for item in formats if isinstance(item, dict) and item.get("url")]
    return bool(usable) and all(item.get("has_drm") is True for item in usable)


def _ytdlp_result(
    *,
    profile: DownloadProfile,
    original_url: str,
    payload: dict[str, Any],
    checked: tuple[str, ...],
    diagnostics: tuple[ResolverDiagnostic, ...],
    cookie_file: str = "",
) -> ResolvedSource:
    if _payload_is_drm_only(payload):
        raise PermissionError("DRM protected media")

    live_status = str(payload.get("live_status") or "").strip().lower()
    is_live = bool(payload.get("is_live")) or live_status == "is_live"
    media_title = str(payload.get("title") or "").strip()
    artist_name = str(payload.get("uploader") or "").strip()
    protocol = str(payload.get("protocol") or "").strip().lower()
    # A page-level (generic) extractor found something on a page no site
    # extractor recognises. That is one candidate, not the page's answer.
    authoritative = not is_generic_extractor(
        payload.get("extractor_key") or payload.get("extractor")
    )

    has_entries_field = "entries" in payload
    raw_entries = payload.get("entries", [])
    if not isinstance(raw_entries, list):
        raw_entries = []
    entries: list[dict[str, str]] = []
    for index, raw_entry in enumerate(raw_entries, start=1):
        if not isinstance(raw_entry, dict):
            continue
        entry_url = _entry_url(raw_entry)
        if not entry_url:
            continue
        title = str(raw_entry.get("title") or f"Item {index}").strip()
        entry_artist = str(raw_entry.get("uploader") or artist_name or "").strip()
        entries.append({"url": entry_url, "title": title, "artist_name": entry_artist, "metadata": raw_entry})

    if has_entries_field and entries:
        title = str(payload.get("title") or payload.get("playlist_title") or "Media Group").strip()
        return ResolvedSource(
            success=True,
            state=ResolutionState.DOWNLOADABLE,
            original_url=original_url,
            resolved_url=_resolved_url(payload, original_url),
            method=profile.handler,
            profile_id=profile.id,
            profile_name=profile.name,
            source_title=title,
            media_title=title,
            artist_name=artist_name,
            is_grouped=True,
            entries=tuple(entries),
            media_items=tuple(entries),
            authoritative=authoritative,
            is_live=False,
            protocol=protocol,
            available_formats=_normalized_formats(payload),
            request_headers=_normalized_headers(payload),
            cookie_file=cookie_file,
            checked_methods=checked,
            diagnostics=diagnostics,
        )

    if has_entries_field and not entries:
        raise ValueError("no downloadable items were found")

    resolved = _resolved_url(payload, original_url)
    return ResolvedSource(
        success=True,
        state=ResolutionState.DOWNLOADABLE,
        original_url=original_url,
        resolved_url=resolved,
        method=profile.handler,
        profile_id=profile.id,
        profile_name=profile.name,
        source_title=media_title,
        media_title=media_title,
        artist_name=artist_name,
        media_items=({"url": original_url, "metadata": payload},),
        is_grouped=False,
        authoritative=authoritative,
        is_live=is_live,
        protocol=protocol,
        available_formats=_normalized_formats(payload),
        request_headers=_normalized_headers(payload),
        cookie_file=cookie_file,
        temporary_source=_is_temporary_url(resolved),
        checked_methods=checked,
        diagnostics=diagnostics,
    )



def _gallery_json_payloads(output: str | list[str]) -> list[Any]:
    """Parse gallery-dl machine output without treating diagnostics as JSON."""

    text = _output_text(output).strip()
    if not text:
        return []
    try:
        return [json.loads(text)]
    except json.JSONDecodeError:
        payloads: list[Any] = []
        for line in text.splitlines():
            try:
                payloads.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return payloads


def _gallery_item_records(output: str | list[str]) -> list[dict[str, Any]]:
    """Collect gallery-dl file-message records, whether or not their URL is direct."""

    records: list[dict[str, Any]] = []
    directory: dict[str, Any] = {}

    def walk(value: Any) -> None:
        nonlocal directory
        if isinstance(value, list):
            if (
                len(value) >= 2
                and isinstance(value[0], int)
                and value[0] == 2
                and isinstance(value[1], dict)
            ):
                # A directory message. Its extractor classification is kept for
                # the file messages that follow, which may not repeat it.
                directory = dict(value[1])
                return
            if (
                len(value) >= 3
                and isinstance(value[0], int)
                and value[0] == 3
                and isinstance(value[2], dict)
            ):
                target = value[1] if isinstance(value[1], str) else ""
                metadata = dict(value[2])
                for key in ("category", "subcategory"):
                    if key not in metadata and directory.get(key):
                        metadata[key] = directory[key]
                records.append({"url": target, "metadata": metadata})
                return
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)

    for payload in _gallery_json_payloads(output):
        walk(payload)
    return records


def _gallery_category(output: str | list[str]) -> str:
    """The gallery-dl extractor category of ``--resolve-json`` output, or ``""``.

    Real gallery-dl output names it in every directory and file message; a
    directory message alone is enough.
    """

    found = ""

    def walk(value: Any) -> None:
        nonlocal found
        if found:
            return
        if isinstance(value, list):
            if (
                len(value) >= 2
                and isinstance(value[0], int)
                and value[0] in {2, 3}
            ):
                kwdict = value[1] if value[0] == 2 else (value[2] if len(value) >= 3 else None)
                if isinstance(kwdict, dict) and str(kwdict.get("category") or "").strip():
                    found = str(kwdict["category"]).strip()
                    return
            for item in value:
                walk(item)

    for payload in _gallery_json_payloads(output):
        walk(payload)
    return found


def _gallery_metadata_records(output: str | list[str]) -> list[dict[str, Any]]:
    """Collect direct URL metadata dictionaries from gallery-dl JSON output.

    Each record carries ``_gallery_position``: its 1-based place among *all* file
    records. gallery-dl's ``--range`` counts every file it prepares, including
    entries that are not plain http(s) URLs (``ytdl:`` or ``text:`` items), so the
    position in the filtered list alone would select the wrong file whenever such
    entries come before the chosen one.
    """

    records: list[dict[str, Any]] = []
    for position, item in enumerate(_gallery_item_records(output), 1):
        target = str(item.get("url") or "")
        metadata = item.get("metadata")
        if target.startswith(("http://", "https://")) and isinstance(metadata, dict):
            records.append(
                dict(metadata, _resolved_media_url=target, _gallery_position=position)
            )
    return records


def _gallery_metadata_text(metadata: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = metadata.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, dict):
            for subkey in ("name", "username", "display_name", "title", "id"):
                nested = value.get(subkey)
                if isinstance(nested, str) and nested.strip():
                    return nested.strip()
    return ""


def _path_extension(url: str) -> str:
    path = unquote(urlparse(url).path)
    return PurePosixPath(path).suffix.casefold()


def _origin(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}"


def _is_temporary_url(url: str) -> bool:
    query = urlparse(url).query
    if not query:
        return False
    keys = {item.partition("=")[0].casefold() for item in query.split("&") if item}
    return bool(keys & _TEMPORARY_QUERY_KEYS)


def _manifest_drm(protocol: str, body: str) -> bool:
    lowered = body.casefold()
    if any(marker in lowered for marker in _DRM_MARKERS):
        return True
    if protocol == "hls" and "#ext-x-key" in lowered and "method=sample-aes" in lowered:
        return True
    if protocol == "dash" and "<contentprotection" in lowered:
        return any(marker in lowered for marker in _DRM_MARKERS)
    return False


def _looks_like_auth_page(text: str) -> bool:
    lowered = re.sub(r"\s+", " ", text.casefold())
    return any(marker in lowered for marker in _AUTH_PAGE_MARKERS)


def _classify_response(response: FetchResponse) -> str:
    """Classify what a probe actually received, not what the address looks like.

    A file-page URL can end in ``.mp4`` while the server answers with HTML, so the
    extension is trusted only when the response is not a web page.
    """
    content_type = response.content_type.casefold().split(";", 1)[0].strip()
    body_start = response.body[:32768].lstrip()
    text_start = body_start.decode("utf-8", errors="ignore").casefold()
    extension = _path_extension(response.url)
    if content_type in _HLS_CONTENT_TYPES or text_start.startswith("#extm3u"):
        return "hls"
    if content_type in _DASH_CONTENT_TYPES or "<mpd" in text_start:
        return "dash"
    html_like = (
        content_type in {"text/html", "application/xhtml+xml"}
        or "<html" in text_start
        or "<!doctype html" in text_start
    )
    if not html_like:
        if extension in _HLS_EXTENSIONS:
            return "hls"
        if extension in _DASH_EXTENSIONS:
            return "dash"
        if extension in _DIRECT_MEDIA_EXTENSIONS or content_type.startswith(("video/", "audio/")):
            return "direct-media"
    if html_like or content_type == "":
        return "html"
    return "unknown"


def _merge_headers(*groups: dict[str, str]) -> dict[str, str]:
    merged: dict[str, str] = {}
    names: dict[str, str] = {}
    for group in groups:
        for name, value in group.items():
            clean_name = str(name).strip()
            if not clean_name or value is None:
                continue
            lower = clean_name.casefold()
            prior = names.get(lower)
            if prior:
                merged.pop(prior, None)
            names[lower] = clean_name
            merged[clean_name] = str(value)
    return merged


def _request_headers_for(url: str, referer: str = "", extra: dict[str, str] | None = None) -> dict[str, str]:
    base = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
    }
    if referer:
        base["Referer"] = referer
        origin = _origin(referer)
        if origin:
            base["Origin"] = origin
    return _merge_headers(base, extra or {})


class _MediaHTMLParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.media: list[str] = []
        self.frames: list[str] = []
        self.scripts: list[str] = []
        self._inside_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {str(name).casefold(): str(value or "") for name, value in attrs}
        tag = tag.casefold()
        if tag in {"video", "audio", "source"} and values.get("src"):
            self.media.append(values["src"])
        if tag == "iframe" and values.get("src"):
            self.frames.append(values["src"])
        if tag == "meta":
            key = (values.get("property") or values.get("name") or "").casefold()
            content = values.get("content", "")
            if content and key in {
                "og:video", "og:video:url", "og:video:secure_url", "twitter:player:stream",
            }:
                self.media.append(content)
        if tag == "script":
            self._inside_script = True

    def handle_endtag(self, tag: str) -> None:
        if tag.casefold() == "script":
            self._inside_script = False

    def handle_data(self, data: str) -> None:
        if self._inside_script and data.strip():
            self.scripts.append(data)


def _script_media_urls(text: str) -> list[str]:
    decoded = html.unescape(text)
    decoded = decoded.replace("\\/", "/").replace("\\u002F", "/").replace("\\u002f", "/")
    candidates: list[str] = []
    patterns = (
        r"https?://[^\s\"'<>]+?\.(?:m3u8|mpd|mp4|webm|m4v|mp3|m4a)(?:\?[^\s\"'<>]*)?",
        r"(?<![\w:/.\-])//[^\s\"'<>]+?\.(?:m3u8|mpd|mp4|webm|m4v|mp3|m4a)(?:\?[^\s\"'<>]*)?",
        r"(?<![\w:/.\-])/(?!/)[A-Za-z0-9_./%~+\-]+?\.(?:m3u8|mpd|mp4|webm|m4v|mp3|m4a)(?:\?[^\s\"'<>]*)?",
    )
    for pattern in patterns:
        candidates.extend(match.group(0) for match in re.finditer(pattern, decoded, flags=re.IGNORECASE))
    return candidates


# ----- page discovery limits ------------------------------------------------
# Starting values; see docs/MULTI_SOURCE_DISCOVERY.md. Each limit is separate.
DISCOVERY_DEADLINE_S = 45.0
FETCH_TIMEOUT_S = 20.0
ENGINE_TIMEOUT_S = 90.0
MAX_ENGINE_ATTEMPTS = 12
MAX_RAW_CANDIDATE_INSPECTIONS = 24
RAW_INSPECTIONS_RESERVED_FOR_PARENT = 12
MAX_BROWSER_OBSERVATIONS = MAX_DYNAMIC_DISCOVERY_PAGES  # one kept for the parent page
MAX_INSPECTIONS_PER_PLAYER = 3
# Player addresses found by the hidden browser that the engines try, per page.
MAX_BROWSER_PLAYERS = 8
MAX_SELECTABLE_CANDIDATES = MAX_DYNAMIC_TARGETS
# Time kept back for the parent page's browser observation and the files it
# finds, so slow engines on iframes can't use all of the deadline first.
PARENT_OBSERVATION_RESERVE_S = DYNAMIC_DISCOVERY_TIMEOUT_MS / 1000.0 + 6.0
# The parent page's own browser look may run this long when the deadline has
# room, so a player a script starts well after the page loads is still seen.
# Time is always left for checking what it finds; embedded players keep the
# shorter DYNAMIC_DISCOVERY_TIMEOUT_MS. The look ends early once the page is
# done (see dynamic_media), so a settled page costs no more than before.
PARENT_OBSERVATION_CEILING_MS = 30_000
OBSERVATION_VALIDATION_ALLOWANCE_S = 6.0
CANCEL_POLL_S = 0.2

_ORIGIN_FRAME = 0
_ORIGIN_TAG = 1
_ORIGIN_SCRIPT = 2
_ORIGIN_DYNAMIC = 3
_ORIGIN_GENERIC = 4

_RESTRICTED_STATES = frozenset(
    {
        ResolutionState.DRM_PROTECTED,
        ResolutionState.AUTHENTICATION_REQUIRED,
        ResolutionState.SESSION_EXPIRED,
    }
)


def _observation_timeout_ms(remaining_s: float, *, parent: bool) -> int:
    """How long one hidden-browser look may run, in milliseconds.

    The parent page may use up to ``PARENT_OBSERVATION_CEILING_MS`` while
    ``OBSERVATION_VALIDATION_ALLOWANCE_S`` of the deadline is left for
    checking its finds; when there isn't room for that, or for an embedded
    player, the look keeps the usual ``DYNAMIC_DISCOVERY_TIMEOUT_MS`` limit.
    """
    usual = min(DYNAMIC_DISCOVERY_TIMEOUT_MS, remaining_s * 1000 - 500)
    if parent:
        extended = min(
            PARENT_OBSERVATION_CEILING_MS,
            (remaining_s - OBSERVATION_VALIDATION_ALLOWANCE_S) * 1000,
        )
        usual = max(usual, extended)
    return int(max(1_000, usual))


def _keep_observation(value: Any) -> tuple:
    """A callback's candidates as a tuple, keeping why the look ended when the
    callback said (``dynamic_media.DiscoveryObservation``)."""
    if isinstance(value, tuple) and hasattr(value, "reason"):
        return value
    return tuple(value or ())


def _empty_observation_diagnostic(reason: str, detail: str = "") -> "ResolverDiagnostic":
    """Say why a hidden-browser look found nothing, so a page still loading,
    a page that failed to load and a page with no media read differently."""
    if reason == "time-limit":
        text = "runtime observation reached its time limit before the page requested any media"
    elif reason == "load-failed":
        text = "the page failed to load in the hidden browser" + (f": {detail}" if detail else "")
    elif reason == "no-browser":
        text = "no supported browser was available for runtime observation"
    elif reason == "browser-error":
        text = "the hidden browser stopped during runtime observation" + (f": {detail}" if detail else "")
    else:
        return ResolverDiagnostic(
            "dynamic-media",
            ResolutionState.UNSUPPORTED,
            "runtime observation found no downloadable media request",
        )
    return ResolverDiagnostic("dynamic-media", ResolutionState.SOURCE_FAILED, text[:220])


class _DiscoveryCancelled(Exception):
    """The user cancelled: unfinished discovery is discarded."""


@dataclass
class _DiscoveryBudget:
    clock: Callable[[], float]
    deadline: float
    reserve_s: float = 0.0
    engine_attempts: int = MAX_ENGINE_ATTEMPTS
    raw_inspections: int = MAX_RAW_CANDIDATE_INSPECTIONS
    raw_reserved: int = 0
    observations: int = MAX_BROWSER_OBSERVATIONS
    parent_observed: bool = False
    incomplete: bool = False

    def remaining(self, *, parent: bool = False) -> float:
        left = self.deadline - self.clock()
        if not parent and not self.parent_observed:
            left -= self.reserve_s
        return left

    def has_time(self, *, parent: bool = False, minimum: float = 0.5) -> bool:
        if self.remaining(parent=parent) < minimum:
            self.incomplete = True
            return False
        return True

    def timeout(self, cap: float, *, parent: bool = False) -> float:
        return max(1.0, min(float(cap), self.remaining(parent=parent)))

    def take_engine(self) -> bool:
        if self.engine_attempts <= 0:
            self.incomplete = True
            return False
        self.engine_attempts -= 1
        return True

    def take_raw(self, *, parent: bool = False) -> bool:
        held = 0 if (parent or self.parent_observed) else self.raw_reserved
        if self.raw_inspections - held <= 0:
            self.incomplete = True
            return False
        self.raw_inspections -= 1
        return True

    def take_observation(self, *, parent: bool = False) -> bool:
        held = 0 if (parent or self.parent_observed) else 1
        if self.observations - held <= 0:
            self.incomplete = True
            return False
        self.observations -= 1
        return True


@dataclass
class _Found:
    source: "ResolvedSource"
    origin: int
    order: int
    descriptor: dict[str, Any] | None = None


@dataclass
class _DiscoveryCollection:
    found: list[_Found] = field(default_factory=list)
    restrictions: list[tuple[str, str]] = field(default_factory=list)
    restricted_players: list[tuple[str, str]] = field(default_factory=list)
    restriction_diagnostics: list[ResolverDiagnostic] = field(default_factory=list)
    diagnostics: list[ResolverDiagnostic] = field(default_factory=list)
    page_failure: ResolverDiagnostic | None = None
    frames_tried: set[str] = field(default_factory=set)
    variants: set[str] = field(default_factory=set)

    @property
    def count(self) -> int:
        return len(self.found)

    def add(self, source: "ResolvedSource", origin: int, descriptor: dict[str, Any] | None = None) -> None:
        self.found.append(_Found(source, origin, len(self.found), descriptor))
        for variant in _manifest_variants(source):
            self.variants.add(stable_url_identity(variant))

    def known_variant(self, url: str) -> bool:
        return stable_url_identity(url) in self.variants

    def ordered(self) -> list[_Found]:
        return sorted(self.found, key=lambda item: (item.origin, item.order))

    def note(self, diagnostic: ResolverDiagnostic) -> None:
        self.diagnostics.append(diagnostic)

    def refuse(
        self, state: ResolutionState, host: str, depth: int, detail: str = "", *, url: str = "",
    ) -> None:
        diagnostic = ResolverDiagnostic("embedded-media", state, detail or state.value)
        if depth <= 0:
            # The page itself refused: nothing on it can be reached.
            if self.page_failure is None:
                self.page_failure = diagnostic
            return
        self.restrictions.append((state.value, host))
        self.restricted_players.append((state.value, url))
        self.restriction_diagnostics.append(diagnostic)

    def page_problem(self, diagnostic: ResolverDiagnostic, depth: int) -> None:
        if depth <= 0 and self.page_failure is None:
            self.page_failure = diagnostic

    def refuse_or_note(
        self, diagnostic: ResolverDiagnostic, host: str, depth: int, *, url: str = "",
    ) -> None:
        if diagnostic.state in _RESTRICTED_STATES:
            self.refuse(diagnostic.state, host, depth, diagnostic.detail, url=url)


def _host(url: str) -> str:
    host = (urlparse(str(url or "")).hostname or "").casefold()
    return host[4:] if host.startswith("www.") else host


def _manifest_variants(source: "ResolvedSource") -> tuple[str, ...]:
    variants: list[str] = []
    for item in source.media_items or ():
        metadata = item.get("metadata") if isinstance(item, dict) else None
        if isinstance(metadata, dict):
            variants.extend(str(url) for url in metadata.get("manifest_variants") or () if url)
    return tuple(variants)


def _variant_of_resolved(
    url: str, resolved: list[tuple["ResolvedSource", dict[str, Any]]]
) -> bool:
    stable = stable_url_identity(url)
    return any(
        stable == stable_url_identity(variant)
        for source, _descriptor in resolved
        for variant in _manifest_variants(source)
    )


def _with_descriptor_metadata(source: "ResolvedSource", descriptor: dict[str, Any]) -> "ResolvedSource":
    """Keep what discovery learned (duration, size, probe results) on the source itself."""
    metadata = dict(descriptor.get("metadata") or {})
    items = list(source.media_items or ())
    if items:
        first = dict(items[0])
        merged = dict(first.get("metadata") or {})
        for key, value in metadata.items():
            merged.setdefault(key, value)
        first["metadata"] = merged
        title = str(descriptor.get("title") or "").strip()
        if title:
            first.setdefault("title", title)
        items[0] = first
    title = str(descriptor.get("title") or source.media_title or "").strip()
    return replace(
        source,
        media_items=tuple(items),
        media_title=title or source.media_title,
        source_title=source.source_title or title,
    )


def _candidate_descriptor(source: "ResolvedSource") -> dict[str, Any]:
    first = dict((source.media_items or source.entries or ({},))[0] or {})
    metadata = dict(first.get("metadata") or {})
    width, height = _metadata_dimensions(metadata)
    title = (
        str(source.source_title if source.is_grouped else "").strip()
        or str(first.get("title") or "").strip()
        or _metadata_title(metadata)
        or str(source.media_title or "").strip()
    )
    return {
        "url": str(source.resolved_url or first.get("url") or ""),
        "title": title,
        "thumbnail": _metadata_thumbnail(metadata),
        "duration_seconds": None if source.is_grouped else _metadata_duration(metadata),
        "width": width,
        "height": height,
        "resolution": f"{width}x{height}" if width and height else "",
        "method": source.method,
        "profile_id": source.profile_id,
        "is_grouped": source.is_grouped,
        "item_count": len(source.media_items or source.entries or ()) if source.is_grouped else 1,
    }


def _direct_file_urls(source: "ResolvedSource") -> list[str]:
    """The address of the file itself, when the source says what it is."""
    if source.is_grouped:
        return []
    first = dict((source.media_items or source.entries or ({},))[0] or {})
    metadata = dict(first.get("metadata") or {})
    urls: list[str] = []
    if source.method in {"direct-media", "hls", "dash"}:
        urls.append(str(source.resolved_url or ""))
    if first.get("direct"):
        urls.append(str(first.get("url") or ""))
    urls.append(str(metadata.get("url") or ""))
    return [url for url in urls if is_probable_url(url)]


def _selection_evidence_key(source: "ResolvedSource") -> str:
    """A ``v3:`` key from media-level evidence, or ``""`` when there is none."""
    first = dict((source.media_items or source.entries or ({},))[0] or {})
    metadata = dict(first.get("metadata") or {})
    gallery = (
        source.method == "gallery-dl"
        or source.profile_id == "gallery-dl"
        or str(first.get("execution_profile_id") or "") == "gallery-dl"
    )
    if gallery and source.is_grouped:
        handler_source = str(first.get("handler_source_url") or source.resolved_url or "")
        return media_evidence_key(
            method="gallery-dl",
            resolved_url=handler_source,
            metadata={"category": metadata.get("category")},
            authoritative_extractor=source.authoritative,
        )
    media_url = ""
    if source.method in {"direct-media", "hls", "dash"}:
        media_url = str(source.resolved_url or first.get("url") or "")
    elif first.get("direct"):
        media_url = str(first.get("url") or "")
    else:
        # A yt-dlp single video: its direct file address, when it has one.
        media_url = str(metadata.get("url") or "")
    return media_evidence_key(
        method=source.method if source.method in {"direct-media", "hls", "dash"} else (
            "direct-media" if media_url and not first.get("handler_backed") else source.method
        ),
        resolved_url=str(source.resolved_url or ""),
        metadata=metadata if not gallery else {},
        authoritative_extractor=source.authoritative and not gallery,
        media_url=media_url,
    )


def _accepts_keyword(function: Callable[..., Any], name: str) -> bool:
    try:
        parameters = inspect.signature(function).parameters
    except (TypeError, ValueError):
        return False
    return name in parameters or any(
        parameter.kind is inspect.Parameter.VAR_KEYWORD for parameter in parameters.values()
    )



class SourceResolver:
    """Source-neutral resolver shared by inspection, download, and Preview."""

    def __init__(
        self,
        *,
        run_capture: RunCapture,
        run_capture_split: SplitRunCapture | None = None,
        status_callback: StatusCallback | None = None,
        cancel_check: CancelCheck | None = None,
        which_executable: WhichExecutable = sandbox_which,
        session_store: SiteSessionStore | None = None,
        fetch_callback: FetchCallback | None = None,
        dynamic_discover_callback: DynamicDiscoverCallback | None = None,
        max_parallel_inspections: int = 1,
        clock: Callable[[], float] | None = None,
    ) -> None:
        # More than one only when the caller's run_capture can run concurrently
        # and cancel every process it started (SourceInspector can).
        self._max_parallel_inspections = max(1, int(max_parallel_inspections))
        self._run_capture = run_capture
        self._run_capture_split = run_capture_split
        self._status_callback = status_callback or (lambda _text: None)
        self._cancel_check = cancel_check or (lambda: False)
        self._which = which_executable
        self._session_store = session_store
        self._cookie_jar = session_store.load_cookie_jar() if session_store is not None else http.cookiejar.CookieJar()
        self._fetch_callback = fetch_callback
        self._dynamic_discover_callback = dynamic_discover_callback
        self._dynamic_pages_observed: set[str] = set()
        self._opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self._cookie_jar))
        self._pages_fetched = 0
        self._clock = clock or time.monotonic
        # Set only while a page is being searched (see _discover_page).
        self._budget: _DiscoveryBudget | None = None
        self._budget_parent_phase = False
        self._discovery_notes: list[ResolverDiagnostic] = []
        self._finalize_budget: _DiscoveryBudget | None = None

    def _capture(self, args: list[str]) -> tuple[int, str | list[str], str | list[str]]:
        """Run a resolver command while keeping structured stdout separate from diagnostics.

        During page discovery every command gets the time left before the
        deadline (at most its usual limit), so one slow engine can't hold the
        whole search; Cancel still terminates it through the worker.
        """
        budget = self._budget
        timeout = (
            int(max(1.0, budget.timeout(ENGINE_TIMEOUT_S, parent=self._budget_parent_phase)))
            if budget is not None
            else None
        )
        if self._run_capture_split is not None:
            if timeout is not None and _accepts_keyword(self._run_capture_split, "timeout"):
                return self._run_capture_split(args, timeout=timeout)  # type: ignore[call-arg]
            return self._run_capture_split(args)
        if timeout is not None and _accepts_keyword(self._run_capture, "timeout"):
            code, output = self._run_capture(args, timeout=timeout)  # type: ignore[call-arg]
        else:
            code, output = self._run_capture(args)
        return code, output, ""

    @staticmethod
    def _capture_detail(
        stdout: str | list[str], stderr: str | list[str], fallback: str
    ) -> str:
        if _output_text(stderr).strip():
            return _last_detail(stderr, fallback)
        return _last_detail(stdout, fallback)

    def resolve(self, profiles: Iterable[DownloadProfile], url: str, mode: str) -> ResolvedSource:
        self._dynamic_pages_observed.clear()
        self._pages_fetched = 0
        self._finalize_budget = None
        result = self._resolve(profiles, url, mode)
        return self._finish_resolution(result, url)

    def resolve_player(
        self,
        profiles: Iterable[DownloadProfile],
        page_url: str,
        player_url: str,
        mode: str,
    ) -> ResolvedSource:
        """Check one embedded player of ``page_url`` again, and nothing else.

        Used after signing in to the player's own site from the picker. Its
        files come back as candidates of ``page_url``, keyed exactly as page
        discovery keys them, so a later refresh of the page finds the same file.
        """
        self._dynamic_pages_observed.clear()
        self._pages_fetched = 0
        page_url = str(page_url or "").strip()
        player_url = str(player_url or "").strip()
        if not is_probable_url(page_url) or not is_probable_url(player_url):
            return self._failure_result(page_url, [], [], ResolutionState.INVALID_URL)
        profile_list = [
            profile for profile in profiles if profile.enabled and profile.supports_mode(mode)
        ]
        budget = self._new_budget()
        budget.parent_observed = True  # there is no parent page to hold time for
        collection = _DiscoveryCollection()
        self._budget = budget
        self._discovery_notes = collection.diagnostics
        checked = tuple(profile.name for profile in profile_list)
        try:
            self._collect_frame(
                collection, budget, profile_list, page_url, player_url,
                depth=0, visited=set(), checked=checked, diagnostics=(), referer=page_url,
            )
        except _DiscoveryCancelled:
            return self._failure_result(page_url, list(checked), [], ResolutionState.CANCELLED)
        finally:
            self._budget = None
            self._budget_parent_phase = False
        self._finalize_budget = budget
        outcome = self._discovery_result(collection, budget, page_url, checked, ())
        if not isinstance(outcome, ResolvedSource):
            diagnostic = outcome or ResolverDiagnostic(
                "embedded-media", ResolutionState.UNSUPPORTED, "the player had no file"
            )
            return self._failure_result(page_url, list(checked), [diagnostic], diagnostic.state)
        return self._finish_resolution(outcome, page_url)

    def _finish_resolution(self, result: ResolvedSource, url: str) -> ResolvedSource:
        if not result.success:
            return result
        if not result.candidates:
            return self._finalize(result, url)
        # Every file found on the page is completed on its own (capabilities,
        # headers, per-item identities), so whichever the user picks is whole.
        # The discovery deadline still holds here: probes get the time that is
        # left, and once it is gone the rest are skipped (their capabilities
        # stay unknown and are checked again when the download starts).
        budget = self._finalize_budget
        self._finalize_budget = None
        if budget is not None:
            budget.parent_observed = True
        self._budget = budget
        try:
            finished: list[ResolvedSource] = []
            for candidate in result.candidates:
                done = self._finalize(replace(candidate, candidates=()), url)
                if not done.success:
                    return done
                finished.append(done)
        finally:
            self._budget = None
        incomplete = result.discovery_incomplete or bool(budget is not None and budget.incomplete)
        primary = finished[0]
        return replace(
            primary,
            candidates=tuple(finished),
            target_candidates=result.target_candidates,
            requires_target_selection=len(finished) > 1,
            restrictions=result.restrictions,
            restricted_players=result.restricted_players,
            discovery_incomplete=incomplete,
        )

    def _finalize(self, result: ResolvedSource, url: str) -> ResolvedSource:
        self._status_callback("Tracing essence resonance")
        items = result.media_items or result.entries or ({"url": result.resolved_url or url, "metadata": {}},)
        normalized = []
        identity_metadata: list[dict[str, Any]] = []
        prefetched = self._prefetch_capability_inspections(items, result)
        for index, item in enumerate(items):
            if self._cancel_check():
                return replace(result, success=False, state=ResolutionState.CANCELLED, error="Inspection cancelled.")
            metadata = dict(item.get("metadata") or {})
            capabilities = normalize_capabilities(metadata)
            inspection = "metadata sufficient"
            if capabilities.has_audio is None or capabilities.has_video is None:
                extra, inspection = prefetched.get(index) or self._inspect_capabilities(item, result)
                if extra:
                    metadata.update(extra)
                    capabilities = normalize_capabilities(metadata)
            target = str(item.get("url") or url)
            headers = dict(result.request_headers)
            for header_key in ("http_headers", "headers", "_http_headers"):
                raw_headers = metadata.get(header_key)
                if isinstance(raw_headers, dict):
                    headers.update(_decoded_header_dict(raw_headers))
            for key, name in (("referer", "Referer"), ("referrer", "Referer"), ("user_agent", "User-Agent")):
                if metadata.get(key):
                    headers.setdefault(name, decode_header_value(metadata[key]))
            if isinstance(metadata.get("cookies"), dict):
                headers.setdefault("Cookie", "; ".join(f"{k}={v}" for k, v in metadata["cookies"].items()))
            cookie_request = urllib.request.Request(target)
            self._cookie_jar.add_cookie_header(cookie_request)
            if cookie_request.get_header("Cookie"):
                headers.setdefault("Cookie", cookie_request.get_header("Cookie"))
            safe_headers = tuple(
                (str(name), str(value))
                for name, value in headers.items()
                if "\r" not in str(name) + str(value) and "\n" not in str(name) + str(value)
            )
            normalized.append({
                "direct": bool(item.get("direct")),
                "handler_backed": bool(item.get("handler_backed")),
                # Executor authority is resolver-owned. A gallery-dl result
                # remains gallery-dl-owned unless a resolver explicitly proves
                # that another profile owns the execution target.
                "execution_profile_id": str(item.get("execution_profile_id") or "").strip(),
                "handler_source_url": str(item.get("handler_source_url") or "").strip(),
                "handler_item_index": int(item.get("handler_item_index") or 0),
                "independent_target": bool(item.get("independent_target")),
                # `url` is the resolver's current retrieval target. It may be
                # replaced after a source refresh and is never the primary
                # logical identity of a gallery item.
                "url": target,
                "item_key": str(item.get("item_key") or "").strip(),
                "title": str(item.get("title") or metadata.get("title") or result.media_title),
                "artist_name": str(item.get("artist_name") or metadata.get("uploader") or result.artist_name),
                "has_audio": capabilities.has_audio, "has_video": capabilities.has_video,
                "capability_evidence": capabilities.evidence,
                "capability_inspection": inspection,
                "available_formats": _normalized_formats(metadata),
                "is_live": bool(metadata.get("is_live")) or metadata.get("live_status") == "is_live" or result.is_live,
                "protocol": str(metadata.get("protocol") or result.protocol),
                "request_headers": safe_headers,
                "cookie_file": result.cookie_file,
                "temporary_source": _is_temporary_url(target),
                "content_type": str(metadata.get("content_type") or ""),
                "extension": str(metadata.get("extension") or metadata.get("ext") or _path_extension(target)),
            })
            identity_metadata.append(metadata)
        if self._cancel_check():
            return replace(result, success=False, state=ResolutionState.CANCELLED, error="Inspection cancelled.")

        # Item identity is derived after capability inspection, while extractor
        # metadata is still available. For gallery-dl this keeps the logical item
        # stable even when a refresh returns a different signed/CDN media URL.
        gallery_origin = result.method == "gallery-dl" or result.profile_id == "gallery-dl"
        if gallery_origin:
            single_item = len(normalized) == 1
            for descriptor, metadata in zip(normalized, identity_metadata):
                descriptor["item_key"] = source_item_key(
                    original_url=result.original_url,
                    resolver_method=result.method,
                    metadata=metadata,
                    resolved_url=str(descriptor.get("url") or ""),
                    single_item=single_item,
                    explicit_key=str(descriptor.get("item_key") or ""),
                )

            # Collection-level metadata can contain an ID shared by every file.
            # Such an ID is useful source context but not a per-file identity. If
            # it produces duplicate keys, fall back only those ambiguous items to
            # their normalized direct-target identity rather than rejecting an
            # otherwise enumerable collection. A duplicate after that fallback is
            # genuinely ambiguous and is left for planning to fail closed.
            counts: dict[str, int] = {}
            for descriptor in normalized:
                current = str(descriptor.get("item_key") or "")
                counts[current] = counts.get(current, 0) + 1
            if any(count > 1 for count in counts.values()):
                for descriptor in normalized:
                    current = str(descriptor.get("item_key") or "")
                    if counts.get(current, 0) <= 1 or not descriptor.get("direct"):
                        continue
                    descriptor["item_key"] = source_item_key(
                        original_url=result.original_url,
                        resolver_method=result.method,
                        metadata=None,
                        resolved_url=str(descriptor.get("url") or ""),
                        single_item=False,
                    )

        def aggregate(key):
            values = [item[key] for item in normalized]
            return values[0] if all(value == values[0] for value in values) else None
        self._status_callback("Host signature confirmed")
        selection_duration = result.selection_duration
        if result.selection_key and selection_duration is None and len(identity_metadata) == 1:
            # Probing may only now know the length: it is supporting evidence
            # for matching this file again after a refresh.
            selection_duration = _metadata_duration(identity_metadata[0])
        return replace(result, media_items=tuple(normalized),
                       selection_duration=selection_duration,
                       entries=tuple(normalized) if result.is_grouped else result.entries,
                       has_audio=aggregate("has_audio"), has_video=aggregate("has_video"),
                       available_formats=normalized[0]["available_formats"] if len(normalized) == 1 else result.available_formats,
                       capability_evidence=tuple(dict.fromkeys(e for item in normalized for e in item["capability_evidence"])))

    def _prefetch_capability_inspections(
        self, items: Iterable[dict], result: ResolvedSource
    ) -> dict[int, tuple[dict, str]]:
        """Inspect entries that lack codec data several at a time.

        Playlist entries from a flat listing carry no codec data, and each one
        needs its own yt-dlp run. Running them one after another made a long
        playlist take minutes. Results are keyed by entry index; entries that are
        not prefetched fall back to the sequential path in ``resolve``.
        """
        pending = []
        for index, item in enumerate(items):
            capabilities = normalize_capabilities(dict(item.get("metadata") or {}))
            if capabilities.has_audio is None or capabilities.has_video is None:
                pending.append((index, item))
        if len(pending) < 2 or self._max_parallel_inspections < 2:
            return {}
        outcomes: dict[int, tuple[dict, str]] = {}
        workers = min(self._max_parallel_inspections, len(pending))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                (index, pool.submit(self._inspect_capabilities, item, result))
                for index, item in pending
            ]
            for index, future in futures:
                try:
                    outcomes[index] = future.result()
                except Exception:
                    outcomes[index] = ({}, "stream inspection inconclusive")
        return outcomes

    def _inspect_capabilities(self, item: dict, result: ResolvedSource) -> tuple[dict, str]:
        budget = self._budget
        if budget is not None and not budget.has_time(parent=self._budget_parent_phase, minimum=1.0):
            return {}, "discovery deadline reached"
        target = str(item.get("url") or result.resolved_url or result.original_url)
        if not is_probable_url(target):
            return {}, "no inspectable URL"
        direct = bool(item.get("direct")) or result.method in {"direct-media", "hls", "dash"}
        if direct:
            executable = self._which("ffprobe")
            if not executable:
                return {}, "ffprobe unavailable"
            headers = dict(result.request_headers)
            metadata = item.get("metadata") or {}
            for key in ("http_headers", "headers", "_http_headers"):
                raw_headers = metadata.get(key)
                if isinstance(raw_headers, dict):
                    headers.update(_decoded_header_dict(raw_headers))
            for key, name in (("referer", "Referer"), ("referrer", "Referer"), ("user_agent", "User-Agent")):
                if metadata.get(key):
                    headers.setdefault(name, decode_header_value(metadata[key]))
            if isinstance(metadata.get("cookies"), dict):
                headers.setdefault("Cookie", "; ".join(f"{k}={v}" for k, v in metadata["cookies"].items()))
            request = urllib.request.Request(target)
            self._cookie_jar.add_cookie_header(request)
            if request.get_header("Cookie"):
                headers.setdefault("Cookie", request.get_header("Cookie"))
            args = [executable, "-v", "error", "-rw_timeout", "15000000",
                    "-analyzeduration", "5000000", "-probesize", "5000000"]
            safe_headers = [(str(k), str(v)) for k, v in headers.items()
                            if "\r" not in str(k) + str(v) and "\n" not in str(k) + str(v)]
            if safe_headers:
                args += ["-headers", "".join(f"{k}: {v}\r\n" for k, v in safe_headers)]
            args += ["-show_streams", "-show_format", "-of", "json", target]
        else:
            executable = self._which("yt-dlp")
            if not executable:
                return {}, "metadata inspection runtime unavailable"
            args = [executable, *ytdlp_runtime_args(), "--no-playlist", "--dump-single-json", "--no-warnings", "--no-colors",
                    *self._ytdlp_context_args(target, result.headers, result.cookie_file), target]
        try:
            code, output, _diagnostics = self._capture(args)
            if code != 0:
                return {}, "stream inspection inconclusive"
            payload = json.loads(_output_text(output))
            return (payload, "stream inspection completed") if isinstance(payload, dict) else ({}, "invalid inspection metadata")
        except (OSError, ValueError, TypeError):
            return {}, "stream inspection inconclusive"

    def _resolve(
        self,
        profiles: Iterable[DownloadProfile],
        url: str,
        mode: str,
    ) -> ResolvedSource:
        original_url = str(url or "").strip()
        if not is_probable_url(original_url):
            return ResolvedSource(
                success=False,
                state=ResolutionState.INVALID_URL,
                original_url=original_url,
                error=_failure_message(ResolutionState.INVALID_URL),
            )

        profile_list = list(profiles)
        checked: list[str] = []
        diagnostics: list[ResolverDiagnostic] = []
        self._status_callback("Probing beyond the veil")

        direct_kind = self._kind_from_url(original_url)
        if direct_kind:
            direct = self._resolve_direct_candidate(
                profile_list,
                original_url,
                original_url,
                direct_kind,
                tuple(checked),
                tuple(diagnostics),
            )
            if isinstance(direct, ResolvedSource):
                return direct
            diagnostics.append(direct)

        # Results from page-level (generic) extractors. They are candidates for
        # page discovery, never the page's final answer (see selection_identity).
        generic_results: list[ResolvedSource] = []
        for profile in profile_list:
            if self._cancel_check():
                return self._failure_result(original_url, checked, diagnostics, ResolutionState.CANCELLED)
            if not profile.enabled:
                continue
            checked.append(profile.name)

            if not profile.supports_mode(mode):
                diagnostics.append(ResolverDiagnostic(profile.handler, ResolutionState.UNSUPPORTED, f"{mode} is disabled"))
                continue

            executable = self._which(profile.handler)
            if executable is None:
                diagnostics.append(ResolverDiagnostic(profile.handler, ResolutionState.RUNTIME_FAILURE, f"{profile.handler} is not installed in the Ghostblood sandbox"))
                return self._failure_result(
                    original_url, checked, diagnostics, ResolutionState.RUNTIME_FAILURE
                )
            # GB-010: Deno is optional. yt-dlp runs without it; when a site needs a
            # JavaScript runtime the failure message says so (see capabilities).

            if profile.handler == "yt-dlp":
                # Site extractors only: a generic page match is not authoritative
                # and is collected later as one candidate among the page's files.
                result = self._resolve_ytdlp(
                    profile, executable, original_url, tuple(checked), tuple(diagnostics),
                    site_only=True,
                )
            elif profile.handler == "gallery-dl":
                result = self._resolve_gallery_dl(profile, executable, original_url, tuple(checked), tuple(diagnostics))
            else:
                result = ResolverDiagnostic(profile.handler, ResolutionState.SOURCE_FAILED, "unknown resolver method")

            if isinstance(result, ResolvedSource):
                if result.authoritative:
                    return result
                generic_results.append(result)
                continue
            diagnostics.append(result)
            if result.state is ResolutionState.RUNTIME_FAILURE:
                return self._failure_result(
                    original_url, checked, diagnostics, ResolutionState.RUNTIME_FAILURE
                )

        if self._cancel_check():
            return self._failure_result(original_url, checked, diagnostics, ResolutionState.CANCELLED)

        self._status_callback("Probing beyond the veil")
        discovered = self._discover_page(
            profile_list,
            original_url,
            checked=tuple(checked),
            diagnostics=tuple(diagnostics),
            generic_results=tuple(generic_results),
        )
        self._persist_cookies()
        if isinstance(discovered, ResolvedSource):
            return discovered
        diagnostics.extend(self._discovery_notes)
        if discovered is not None:
            diagnostics.append(discovered)
            if discovered.state is ResolutionState.CANCELLED:
                return self._failure_result(original_url, checked, diagnostics, ResolutionState.CANCELLED)

        state = self._strongest_failure(diagnostics)
        return self._failure_result(original_url, checked, diagnostics, state)

    def _resolve_ytdlp(
        self,
        profile: DownloadProfile,
        executable: str,
        url: str,
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
        request_headers: dict[str, str] | None = None,
        *,
        site_only: bool = False,
    ) -> ResolvedSource | ResolverDiagnostic:
        cookie_path = self._session_store.usable_cookie_file(url) if self._session_store is not None else None
        args = [
            executable,
            *ytdlp_runtime_args(),
            "--flat-playlist",
            "--dump-single-json",
            "--no-warnings",
            "--no-colors",
        ]
        if site_only:
            # Every extractor except the generic page fallback, so a success here
            # always means a site extractor recognised the address itself.
            args.extend(["--use-extractors", "all,-generic"])
        args.extend(
            self._ytdlp_context_args(
                url,
                request_headers or {},
                str(cookie_path or ""),
            )
        )
        args.append(url)
        code, output, stderr = self._capture(args)
        if self._cancel_check():
            return ResolverDiagnostic(profile.handler, ResolutionState.CANCELLED, "cancelled")
        if code != 0:
            detail = self._capture_detail(output, stderr, "source inspection failed")[:220]
            return ResolverDiagnostic(profile.handler, classify_resolution_failure(detail), detail)

        try:
            payload = json.loads(_output_text(output))
        except json.JSONDecodeError:
            return ResolverDiagnostic(profile.handler, ResolutionState.SOURCE_FAILED, "source metadata was not valid JSON")
        if not isinstance(payload, dict):
            return ResolverDiagnostic(profile.handler, ResolutionState.SOURCE_FAILED, "source metadata was not valid")

        try:
            resolved = _ytdlp_result(
                profile=profile,
                original_url=url,
                payload=payload,
                checked=checked,
                diagnostics=diagnostics,
                cookie_file=str(cookie_path or ""),
            )
            if request_headers:
                merged_headers = _merge_headers(request_headers, resolved.headers)
                resolved = replace(
                    resolved,
                    request_headers=tuple(
                        sorted(merged_headers.items(), key=lambda item: item[0].casefold())
                    ),
                )
            return resolved
        except PermissionError as exc:
            return ResolverDiagnostic(profile.handler, ResolutionState.DRM_PROTECTED, str(exc))
        except ValueError as exc:
            return ResolverDiagnostic(profile.handler, ResolutionState.MEDIA_UNAVAILABLE, str(exc))

    def _resolve_gallery_dl(
        self,
        profile: DownloadProfile,
        executable: str,
        url: str,
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
    ) -> ResolvedSource | ResolverDiagnostic:
        code, output, stderr = self._capture(
            [
                executable,
                "--no-input",
                "--config-ignore",  # GB-014: never read the user's own gallery-dl config
                "-o",
                "output.private=true",
                "--resolve-json",
                url,
            ]
        )
        if self._cancel_check():
            return ResolverDiagnostic(profile.handler, ResolutionState.CANCELLED, "cancelled")
        if code != 0:
            initial_detail = self._capture_detail(
                output, stderr, "source inspection failed"
            )[:220]
            if classify_resolution_failure(initial_detail) is ResolutionState.RUNTIME_FAILURE:
                return ResolverDiagnostic(
                    profile.handler, ResolutionState.RUNTIME_FAILURE, initial_detail
                )

        # Structured JSON is always parsed from stdout only. gallery-dl warnings
        # and diagnostics stay on stderr and cannot invalidate otherwise valid
        # machine output. A direct URL is useful evidence, but it is not a
        # prerequisite for handler-backed execution.
        records = _gallery_metadata_records(output) if code == 0 else []
        handler_backed = not records
        if handler_backed:
            # Restore the original handler-authority rule: if gallery-dl can
            # successfully simulate the source, Ghostblood may stage the
            # original URL through gallery-dl even when preflight cannot
            # enumerate a direct media URL. Final staging reconciliation and
            # ffprobe verification remain the safety boundary.
            #
            # The check also runs when --resolve-json exited 0 with no files:
            # an extractor that catches its own error (gallery-dl's Bunkr file
            # extractor does) still exits 0 in data mode, while --simulate and
            # the real download exit non-zero with the same error. Without this
            # the source was offered as ready and failed only at download.
            fallback_code, fallback_output, fallback_stderr = self._capture(
                [
                    executable,
                    "--no-input",
                    "--config-ignore",  # GB-014: never read the user's own gallery-dl config
                    "-o",
                    "output.private=true",
                    "--simulate",
                    url,
                ]
            )
            if self._cancel_check():
                return ResolverDiagnostic(profile.handler, ResolutionState.CANCELLED, "cancelled")
            if fallback_code != 0:
                detail = self._capture_detail(
                    fallback_output,
                    fallback_stderr,
                    self._capture_detail(output, stderr, "source inspection failed"),
                )[:220]
                return ResolverDiagnostic(
                    profile.handler, classify_resolution_failure(detail), detail
                )

        # directlink (and the disabled-by-default generic extractor) are not
        # tied to one site, so they never end page discovery. An unknown
        # category only happens on the --simulate fallback, which needs a
        # matching extractor; generic is off by default, so that is a site's.
        category = _gallery_category(output) if code == 0 else ""
        authoritative = not is_generic_gallery_category(category)
        metadata = records[0] if records else {}
        media_title = _gallery_metadata_text(
            metadata, "title", "filename", "file_name", "name"
        )
        artist_name = _gallery_metadata_text(
            metadata,
            "artist",
            "uploader",
            "author",
            "creator",
            "username",
            "user",
            "account",
            "channel",
            "owner",
        )
        media_items = (
            tuple(
                {
                    "url": str(record.get("_resolved_media_url") or url),
                    "metadata": record,
                    "direct": True,
                    # Keep gallery-dl as the execution authority for media it
                    # resolved. Exact per-item execution is constrained later by
                    # the same 1-based file range emitted here, so Ghostblood no
                    # longer has to hand gallery-owned URLs to yt-dlp merely to
                    # prevent a collection-wide download.
                    "execution_profile_id": profile.id,
                    "handler_source_url": url,
                    "handler_item_index": int(record.get("_gallery_position") or index),
                }
                for index, record in enumerate(records, 1)
            )
            if records
            else (
                {
                    "url": url,
                    "metadata": {},
                    "direct": False,
                    "handler_backed": True,
                    "execution_profile_id": profile.id,
                    "handler_source_url": url,
                    "handler_item_index": 0,
                },
            )
        )
        return ResolvedSource(
            success=True,
            state=ResolutionState.DOWNLOADABLE,
            original_url=url,
            resolved_url=url,
            method=profile.handler,
            profile_id=profile.id,
            profile_name=profile.name,
            source_title=media_title,
            media_title=media_title,
            artist_name=artist_name,
            media_items=media_items,
            is_grouped=len(media_items) > 1,
            authoritative=authoritative,
            checked_methods=checked,
            diagnostics=diagnostics,
        )

    # ----- page discovery ---------------------------------------------------
    #
    # A page no site extractor recognises can hold several media files: players
    # in iframes, <video> tags, links inside scripts, files a player loads at
    # run time, and whatever a generic extractor finds. Every one of them is
    # collected (advertisements included, nothing is filtered) and offered to
    # the user, in this order: embedded players, page tags, script links,
    # files seen by the hidden browser, generic extractor results.
    #
    # Work is bounded by separate limits (page fetches, engine runs, raw
    # candidates inspected, browser observations) and one deadline. The parent
    # page's browser observation keeps one observation slot, part of the raw
    # inspection budget and enough time in reserve, so iframes can't use it up.
    # Cancel discards everything; the deadline returns what was found.

    def _new_budget(self) -> "_DiscoveryBudget":
        observe = self._dynamic_discover_callback is not None
        now = self._clock()
        return _DiscoveryBudget(
            clock=self._clock,
            deadline=now + DISCOVERY_DEADLINE_S,
            reserve_s=PARENT_OBSERVATION_RESERVE_S if observe else 0.0,
            raw_reserved=RAW_INSPECTIONS_RESERVED_FOR_PARENT if observe else 0,
            parent_observed=not observe,
        )

    def _check_discovery_cancel(self) -> None:
        if self._cancel_check():
            raise _DiscoveryCancelled()

    def _discover_page(
        self,
        profiles: list[DownloadProfile],
        original_url: str,
        *,
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
        generic_results: tuple[ResolvedSource, ...] = (),
    ) -> ResolvedSource | ResolverDiagnostic | None:
        budget = self._new_budget()
        collection = _DiscoveryCollection()
        self._budget = budget
        self._discovery_notes = collection.diagnostics
        try:
            for generic in generic_results:
                self._collect_generic(
                    collection, budget, profiles, original_url, generic,
                    checked, diagnostics, visited=set(),
                )
            self._collect_page(
                collection,
                budget,
                profiles,
                original_url,
                original_url,
                depth=0,
                visited=set(),
                checked=checked,
                diagnostics=diagnostics,
                run_generic=not any(item.method == "yt-dlp" for item in generic_results),
            )
        except _DiscoveryCancelled:
            return ResolverDiagnostic("embedded-media", ResolutionState.CANCELLED, "cancelled")
        finally:
            self._budget = None
            self._budget_parent_phase = False
        self._finalize_budget = budget
        return self._discovery_result(collection, budget, original_url, checked, diagnostics)

    def _collect_generic(
        self,
        collection: "_DiscoveryCollection",
        budget: "_DiscoveryBudget",
        profiles: list[DownloadProfile],
        original_url: str,
        result: ResolvedSource,
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
        *,
        visited: set[str],
    ) -> None:
        """A generic extractor's answer: one candidate, or a list of embeds."""
        if result.is_grouped and result.method == "yt-dlp":
            # A generic page listing several embedded players: each entry is a
            # player address of its own, resolved like an iframe.
            for entry in result.entries:
                entry_url = str(entry.get("url") or "").strip()
                if is_probable_url(entry_url):
                    self._collect_frame(
                        collection, budget, profiles, original_url, entry_url,
                        depth=0, visited=visited, checked=checked,
                        diagnostics=diagnostics, referer=original_url,
                    )
            return
        origin = _ORIGIN_GENERIC if not result.authoritative else _ORIGIN_FRAME
        collection.add(replace(result, original_url=original_url), origin)

    def _collect_page(
        self,
        collection: "_DiscoveryCollection",
        budget: "_DiscoveryBudget",
        profiles: list[DownloadProfile],
        original_url: str,
        page_url: str,
        *,
        depth: int,
        visited: set[str],
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
        referer: str = "",
        run_generic: bool = False,
    ) -> None:
        if depth > MAX_EMBED_DEPTH:
            return
        if self._pages_fetched >= MAX_EMBED_PAGES:
            budget.incomplete = True
            return
        canonical = page_url.split("#", 1)[0]
        if canonical in visited:
            return
        visited.add(canonical)
        self._check_discovery_cancel()
        if not budget.has_time():
            return

        host = _host(page_url)
        try:
            response = self._fetch(
                page_url,
                _request_headers_for(page_url, referer),
                HTML_BYTES_LIMIT,
                timeout=budget.timeout(FETCH_TIMEOUT_S),
            )
        except urllib.error.HTTPError as exc:
            detail = f"HTTP Error {exc.code}"
            if exc.code in {401, 403}:
                state = (
                    ResolutionState.SESSION_EXPIRED
                    if _is_temporary_url(page_url)
                    else ResolutionState.AUTHENTICATION_REQUIRED
                )
                collection.refuse(state, host, depth, detail, url=page_url)
            elif exc.code in {404, 410}:
                collection.page_problem(ResolverDiagnostic("embedded-media", ResolutionState.MEDIA_UNAVAILABLE, detail), depth)
            else:
                collection.page_problem(ResolverDiagnostic("embedded-media", ResolutionState.NETWORK_FAILURE, detail), depth)
            return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            self._check_discovery_cancel()
            collection.page_problem(ResolverDiagnostic("embedded-media", ResolutionState.NETWORK_FAILURE, str(exc)), depth)
            return

        self._pages_fetched += 1
        kind = _classify_response(response)
        if kind in {"hls", "dash", "direct-media"}:
            result = self._resolved_http_source(
                profiles, original_url, response.url, kind, referer, response, checked, diagnostics,
            )
            if isinstance(result, ResolvedSource):
                collection.add(result, _ORIGIN_FRAME if depth else _ORIGIN_TAG)
            else:
                collection.refuse_or_note(result, host, depth, url=page_url)
            return
        if kind != "html":
            return

        text = response.text
        if _looks_like_auth_page(text):
            collection.refuse(
                ResolutionState.AUTHENTICATION_REQUIRED, host, depth, "page requires authentication",
                url=page_url,
            )
            return

        parser = _MediaHTMLParser()
        try:
            parser.feed(text)
        except Exception:
            pass

        found_before = collection.count
        tag_media = list(parser.media)
        script_media: list[str] = []
        for script in parser.scripts:
            script_media.extend(_script_media_urls(script))
        script_media.extend(_script_media_urls(text))

        seen_candidates: set[str] = set()
        for raw, origin in [
            *((item, _ORIGIN_TAG) for item in tag_media),
            *((item, _ORIGIN_SCRIPT) for item in script_media),
        ]:
            candidate = urljoin(response.url, html.unescape(raw.strip()))
            if not is_probable_url(candidate) or candidate in seen_candidates:
                continue
            seen_candidates.add(candidate)
            self._check_discovery_cancel()
            if collection.known_variant(candidate):
                continue
            if not budget.has_time() or not budget.take_raw():
                break
            result = self._resolve_direct_candidate(
                profiles,
                original_url,
                candidate,
                self._kind_from_url(candidate),
                checked,
                diagnostics,
                referer=response.url,
            )
            if isinstance(result, ResolvedSource):
                collection.add(result, _ORIGIN_FRAME if depth else origin)
            else:
                collection.refuse_or_note(result, _host(candidate), depth=1, url=candidate)

        if run_generic and depth == 0:
            self._collect_generic_pass(
                collection, budget, profiles, original_url, page_url,
                checked, diagnostics, visited,
            )

        for raw in parser.frames:
            frame = urljoin(response.url, html.unescape(raw.strip()))
            if not is_probable_url(frame):
                continue
            self._collect_frame(
                collection, budget, profiles, original_url, frame,
                depth=depth, visited=visited, checked=checked,
                diagnostics=diagnostics, referer=response.url,
            )

        if depth == 0:
            self._resolve_dynamic_media(
                collection, budget, profiles, original_url, response.url,
                checked, diagnostics, referer=referer, parent=True, visited=visited,
            )
        elif collection.count == found_before:
            self._resolve_dynamic_media(
                collection, budget, profiles, original_url, response.url,
                checked, diagnostics, referer=referer, parent=False, visited=visited,
            )

    def _collect_generic_pass(
        self,
        collection: "_DiscoveryCollection",
        budget: "_DiscoveryBudget",
        profiles: list[DownloadProfile],
        original_url: str,
        page_url: str,
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
        visited: set[str],
    ) -> None:
        """Let yt-dlp's generic extractor look at the page, as one more source."""
        profile = self._download_profile_for(profiles, "yt-dlp")
        executable = self._which("yt-dlp") if profile is not None else None
        if profile is None or executable is None:
            return
        self._check_discovery_cancel()
        if not budget.has_time() or not budget.take_engine():
            return
        result = self._resolve_ytdlp(profile, str(executable), page_url, checked, diagnostics)
        self._check_discovery_cancel()
        if isinstance(result, ResolvedSource):
            self._collect_generic(
                collection, budget, profiles, original_url,
                result,
                checked, diagnostics, visited=visited,
            )
        else:
            collection.refuse_or_note(result, _host(page_url), depth=0)

    def _collect_frame(
        self,
        collection: "_DiscoveryCollection",
        budget: "_DiscoveryBudget",
        profiles: list[DownloadProfile],
        original_url: str,
        frame: str,
        *,
        depth: int,
        visited: set[str],
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
        referer: str,
    ) -> None:
        canonical = frame.split("#", 1)[0]
        if canonical in collection.frames_tried:
            return
        collection.frames_tried.add(canonical)
        self._check_discovery_cancel()
        engine_result = self._resolve_embedded_frame_with_engines(
            profiles, original_url, frame, checked, diagnostics, referer, budget=budget,
        )
        self._check_discovery_cancel()
        if isinstance(engine_result, ResolvedSource):
            collection.add(engine_result, _ORIGIN_FRAME)
            return
        if isinstance(engine_result, ResolverDiagnostic) and engine_result.state in _RESTRICTED_STATES:
            # Recorded for this player only; the rest of the page is still searched.
            collection.refuse(
                engine_result.state, _host(frame), depth + 1, engine_result.detail, url=frame,
            )
            return
        self._collect_page(
            collection, budget, profiles, original_url, frame,
            depth=depth + 1, visited=visited, checked=checked,
            diagnostics=diagnostics, referer=referer,
        )

    def _resolve_dynamic_media(
        self,
        collection: "_DiscoveryCollection",
        budget: "_DiscoveryBudget",
        profiles: list[DownloadProfile],
        original_url: str,
        page_url: str,
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
        *,
        referer: str = "",
        parent: bool = False,
        visited: set[str] | None = None,
    ) -> None:
        """Observe a page in the hidden browser and collect every file it loads.

        Player addresses the browser saw (iframes added by the page's scripts,
        or players on other sites) are tried with the engines afterwards, like
        the iframes in the page's own HTML.
        """
        players: list[tuple[str, str]] = []
        try:
            self._observe_dynamic_media(
                collection, budget, profiles, original_url, page_url, checked, diagnostics,
                referer=referer, parent=parent, players=players,
            )
        finally:
            self._budget_parent_phase = False
            if parent:
                budget.parent_observed = True
        seen_visits = visited if visited is not None else set()
        for frame, frame_referer in players[:MAX_BROWSER_PLAYERS]:
            self._collect_frame(
                collection, budget, profiles, original_url, frame,
                depth=1, visited=seen_visits, checked=checked,
                diagnostics=diagnostics, referer=frame_referer,
            )

    def _observe_dynamic_media(
        self,
        collection: "_DiscoveryCollection",
        budget: "_DiscoveryBudget",
        profiles: list[DownloadProfile],
        original_url: str,
        page_url: str,
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
        *,
        referer: str,
        parent: bool,
        players: list[tuple[str, str]],
    ) -> None:
        callback = self._dynamic_discover_callback
        canonical = page_url.split("#", 1)[0]
        if callback is None or canonical in self._dynamic_pages_observed:
            return
        self._check_discovery_cancel()
        if not budget.has_time(parent=parent, minimum=2.0) or not budget.take_observation(parent=parent):
            return
        self._dynamic_pages_observed.add(canonical)
        headers = _request_headers_for(page_url, referer)
        cookie_request = urllib.request.Request(page_url)
        self._cookie_jar.add_cookie_header(cookie_request)
        if cookie_request.get_header("Cookie"):
            headers.setdefault("Cookie", str(cookie_request.get_header("Cookie")))

        self._status_callback("Delving beyond the veil")
        self._budget_parent_phase = parent
        try:
            timeout_ms = _observation_timeout_ms(budget.remaining(parent=parent), parent=parent)
            try:
                candidates = self._call_interruptibly(
                    lambda: self._call_discover(callback, page_url, headers, timeout_ms),
                    timeout_ms / 1000.0 + 15.0,
                )
            except _DiscoveryCancelled:
                raise
            except Exception as exc:
                detail = str(exc).strip() or exc.__class__.__name__
                collection.note(
                    ResolverDiagnostic(
                        "dynamic-media",
                        ResolutionState.SOURCE_FAILED,
                        f"dynamic media discovery failed: {detail[:180]}",
                    )
                )
                return

            self._check_discovery_cancel()
            ended = str(getattr(candidates, "reason", "") or "")
            ended_detail = str(getattr(candidates, "detail", "") or "").strip()
            if ended == "time-limit":
                # Cut short: what was found is kept, and the picker says some
                # players could not be checked.
                budget.incomplete = True
            if not candidates:
                collection.note(_empty_observation_diagnostic(ended, ended_detail))
                return

            seen: set[str] = set()
            per_player: dict[str, int] = {}
            resolved_targets: list[tuple[ResolvedSource, dict[str, Any]]] = []
            for candidate in candidates:
                target = str(candidate.url or "").strip()
                is_player = str(candidate.source or "") == "frame"
                # A player address that looks like a file is tried both ways.
                seen_as = ("frame:" + target) if is_player else target
                if not is_probable_url(target) or seen_as in seen:
                    continue
                seen.add(seen_as)
                if is_player:
                    if target.split("#", 1)[0] not in collection.frames_tried:
                        frame_referer = str(candidate.referer or page_url).strip()
                        players.append(
                            (target, frame_referer if is_probable_url(frame_referer) else page_url)
                        )
                    continue
                if collection.known_variant(target) or _variant_of_resolved(target, resolved_targets):
                    continue
                player = str(candidate.group_key or "").strip()
                if player and per_player.get(player, 0) >= MAX_INSPECTIONS_PER_PLAYER:
                    # More renditions of a player already inspected; they can't
                    # add a new file, so they don't use the inspection budget.
                    continue
                self._check_discovery_cancel()
                if not budget.has_time(parent=parent) or not budget.take_raw(parent=parent):
                    break
                if player:
                    per_player[player] = per_player.get(player, 0) + 1
                candidate_referer = str(candidate.referer or page_url).strip()
                if not is_probable_url(candidate_referer):
                    candidate_referer = page_url
                result = self._resolve_direct_candidate(
                    profiles,
                    original_url,
                    target,
                    self._kind_from_url(target),
                    checked,
                    diagnostics,
                    referer=candidate_referer,
                )
                if isinstance(result, ResolvedSource):
                    descriptor = self._describe_dynamic_target(candidate, result, page_url)
                    resolved_targets.append((result, descriptor))
                    continue
                if result.state in _RESTRICTED_STATES:
                    collection.refuse(result.state, _host(target), 1, result.detail, url=target)

            if not resolved_targets:
                collection.note(
                    ResolverDiagnostic(
                        "dynamic-media",
                        ResolutionState.UNSUPPORTED,
                        "runtime-observed requests did not resolve to downloadable media",
                    )
                )
                return

            grouped: dict[tuple[Any, ...], list[tuple[ResolvedSource, dict[str, Any]]]] = {}
            order: list[tuple[Any, ...]] = []
            for pair in resolved_targets:
                identity = _dynamic_target_identity(pair[1])
                if identity not in grouped:
                    grouped[identity] = []
                    order.append(identity)
                grouped[identity].append(pair)

            logical_targets: list[tuple[ResolvedSource, dict[str, Any]]] = []
            for identity in order:
                variants = grouped[identity]
                chosen_result, chosen_descriptor = max(
                    variants,
                    key=lambda pair: _dynamic_variant_rank(pair[1]),
                )
                variant_descriptors = tuple(
                    {
                        "url": str(descriptor.get("url") or ""),
                        "method": str(descriptor.get("method") or ""),
                        "width": descriptor.get("width"),
                        "height": descriptor.get("height"),
                        "resolution": str(descriptor.get("resolution") or ""),
                        "available_formats": tuple(descriptor.get("available_formats") or ()),
                    }
                    for _result, descriptor in variants
                )
                chosen_descriptor = {
                    **chosen_descriptor,
                    "variant_count": len(variants),
                    "variants": variant_descriptors,
                }
                logical_targets.append((chosen_result, chosen_descriptor))

            # Longest, largest file first among what the browser saw.
            logical_targets.sort(key=lambda pair: _dynamic_primary_rank(pair[1]), reverse=True)
            for result, descriptor in logical_targets:
                collection.add(_with_descriptor_metadata(result, descriptor), _ORIGIN_DYNAMIC, descriptor)
            collection.note(
                ResolverDiagnostic(
                    "dynamic-media",
                    ResolutionState.DOWNLOADABLE,
                    (
                        f"runtime observation resolved {len(logical_targets)} distinct "
                        f"downloadable target(s) from {len(resolved_targets)} media candidate(s)"
                    ),
                )
            )
        finally:
            self._budget_parent_phase = False
            if parent:
                budget.parent_observed = True

    def _call_discover(
        self,
        callback: DynamicDiscoverCallback,
        page_url: str,
        headers: dict[str, str],
        timeout_ms: int,
    ) -> tuple[DynamicMediaCandidate, ...]:
        if _accepts_keyword(callback, "cancel_check"):
            return _keep_observation(callback(page_url, headers, timeout_ms, cancel_check=self._cancel_check))  # type: ignore[call-arg]
        return _keep_observation(callback(page_url, headers, timeout_ms))

    def _call_interruptibly(self, work: Callable[[], Any], timeout: float) -> Any:
        """Run blocking work that Cancel must be able to abandon within a second."""
        outcome: dict[str, Any] = {}
        done = threading.Event()

        def run() -> None:
            try:
                outcome["value"] = work()
            except BaseException as exc:  # re-raised in the caller's thread
                outcome["error"] = exc
            finally:
                done.set()

        worker = threading.Thread(target=run, name="ghostblood-resolver-io", daemon=True)
        worker.start()
        give_up = time.monotonic() + max(1.0, float(timeout))
        while not done.wait(CANCEL_POLL_S):
            if self._cancel_check():
                if self._budget is not None:
                    raise _DiscoveryCancelled()
                raise OSError("Inspection cancelled.")
            if time.monotonic() > give_up:
                raise TimeoutError("timed out")
        if "error" in outcome:
            raise outcome["error"]
        return outcome.get("value")

    def _discovery_result(
        self,
        collection: "_DiscoveryCollection",
        budget: "_DiscoveryBudget",
        original_url: str,
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
    ) -> ResolvedSource | ResolverDiagnostic | None:
        all_diagnostics = (*diagnostics, *collection.diagnostics)
        found = collection.ordered()
        selectable: list[tuple[ResolvedSource, dict[str, Any]]] = []
        seen_keys: set[str] = set()
        variant_urls = {
            stable_url_identity(variant)
            for item in found
            for variant in _manifest_variants(item.source)
        }
        for item in found:
            source = replace(item.source, original_url=original_url)
            descriptor = dict(item.descriptor or _candidate_descriptor(source))
            key = _selection_evidence_key(source)
            # The same file can arrive as a site extractor's answer (keyed by
            # its media id) and as a tag on the page (keyed by its address):
            # its direct file address is compared too.
            file_urls = {
                "url:" + stable_url_identity(url)
                for url in _direct_file_urls(source)
                if url
            }
            dedupe = {key} if key else set()
            dedupe |= file_urls or {"url:" + stable_url_identity(str(source.resolved_url or ""))}
            if dedupe & seen_keys:
                continue
            if stable_url_identity(str(source.resolved_url or "")) in variant_urls:
                # One rendition of a master manifest that is already listed.
                continue
            seen_keys |= dedupe
            duration = _number(descriptor.get("duration_seconds"))
            source = replace(
                source,
                selection_key=key or new_unverified_key(),
                selection_duration=duration,
                checked_methods=tuple(dict.fromkeys((*checked, *source.checked_methods))),
                diagnostics=all_diagnostics,
            )
            selectable.append((source, descriptor))

        if len(selectable) > MAX_SELECTABLE_CANDIDATES:
            selectable = selectable[:MAX_SELECTABLE_CANDIDATES]
            budget.incomplete = True

        paired = dict.fromkeys(zip(collection.restrictions, collection.restricted_players))
        restrictions = tuple(dict.fromkeys(pair for pair, _player in paired))
        restricted_players = tuple(
            dict.fromkeys(player for _pair, player in paired)
        )
        if not selectable:
            if collection.page_failure is not None:
                return collection.page_failure
            if collection.restriction_diagnostics:
                return max(collection.restriction_diagnostics, key=lambda item: _failure_priority(item.state))
            return ResolverDiagnostic("embedded-media", ResolutionState.UNSUPPORTED, "no embedded media source was found")

        sources = tuple(source for source, _descriptor in selectable)
        descriptors = tuple(
            {**descriptor, "selection_key": source.selection_key}
            for source, descriptor in selectable
        )
        primary = sources[0]
        return replace(
            primary,
            candidates=sources,
            target_candidates=descriptors,
            requires_target_selection=len(sources) > 1,
            restrictions=restrictions,
            restricted_players=restricted_players,
            discovery_incomplete=budget.incomplete,
        )

    def _describe_dynamic_target(
        self,
        candidate: DynamicMediaCandidate,
        result: ResolvedSource,
        page_url: str,
    ) -> dict[str, Any]:
        item = dict(
            (result.media_items or result.entries or ({"url": result.resolved_url},))[0]
        )
        metadata = dict(item.get("metadata") or {})
        if candidate.title and not metadata.get("title"):
            metadata["title"] = candidate.title
        if candidate.thumbnail and not metadata.get("thumbnail"):
            metadata["thumbnail"] = candidate.thumbnail
        if candidate.duration_seconds is not None and not metadata.get("duration"):
            metadata["duration"] = candidate.duration_seconds
        if candidate.width and not metadata.get("width"):
            metadata["width"] = candidate.width
        if candidate.height and not metadata.get("height"):
            metadata["height"] = candidate.height
        if candidate.referer:
            metadata.setdefault("referer", candidate.referer)

        capabilities = normalize_capabilities(metadata)
        duration = _metadata_duration(metadata)
        width, height = _metadata_dimensions(metadata)
        needs_probe = (
            capabilities.has_audio is None
            or capabilities.has_video is None
            or duration is None
            or (capabilities.has_video is not False and (not width or not height))
        )
        inspection = "runtime metadata sufficient"
        if needs_probe:
            extra, inspection = self._inspect_capabilities(
                {**item, "metadata": metadata, "direct": True},
                result,
            )
            if extra:
                metadata.update(extra)
                capabilities = normalize_capabilities(metadata)
                duration = _metadata_duration(metadata)
                width, height = _metadata_dimensions(metadata)

        title = _metadata_title(metadata) or candidate.title or result.media_title
        thumbnail = _metadata_thumbnail(metadata) or candidate.thumbnail
        formats = _normalized_formats(metadata) or result.available_formats
        manifest_role = str(metadata.get("manifest_role") or "")
        target_url = str(item.get("url") or result.resolved_url or candidate.url).strip()
        return {
            "url": target_url,
            "page_url": page_url,
            "title": str(title or "").strip(),
            "thumbnail": str(thumbnail or "").strip(),
            "duration_seconds": duration,
            "width": width,
            "height": height,
            "resolution": f"{width}x{height}" if width and height else "",
            "has_audio": capabilities.has_audio,
            "has_video": capabilities.has_video,
            "capability_evidence": capabilities.evidence,
            "capability_inspection": inspection,
            "method": result.method,
            "profile_id": result.profile_id,
            "profile_name": result.profile_name,
            "protocol": result.protocol,
            "available_formats": formats,
            "request_headers": result.request_headers,
            "cookie_file": result.cookie_file,
            "temporary_source": result.temporary_source,
            "content_type": str(metadata.get("content_type") or ""),
            "extension": str(metadata.get("extension") or metadata.get("ext") or _path_extension(target_url)),
            "manifest_role": manifest_role,
            "discovery_source": candidate.source,
            "discovery_score": candidate.score,
            "group_key": candidate.group_key,
            "metadata": metadata,
        }

    def _resolve_embedded_frame_with_engines(
        self,
        profiles: list[DownloadProfile],
        original_url: str,
        frame_url: str,
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
        referer: str,
        *,
        budget: "_DiscoveryBudget | None" = None,
    ) -> ResolvedSource | ResolverDiagnostic | None:
        restricted: ResolverDiagnostic | None = None
        for profile in profiles:
            if not profile.enabled or self._which(profile.handler) is None:
                continue
            if profile.handler not in {"yt-dlp", "gallery-dl"}:
                continue
            if budget is not None:
                if self._cancel_check():
                    raise _DiscoveryCancelled()
                if not budget.has_time() or not budget.take_engine():
                    break
            if profile.handler == "yt-dlp":
                result = self._resolve_ytdlp(
                    profile,
                    str(self._which(profile.handler)),
                    frame_url,
                    checked,
                    diagnostics,
                    request_headers=_request_headers_for(frame_url, referer),
                )
            elif profile.handler == "gallery-dl":
                result = self._resolve_gallery_dl(
                    profile,
                    str(self._which(profile.handler)),
                    frame_url,
                    checked,
                    diagnostics,
                )
            else:
                continue
            if isinstance(result, ResolvedSource):
                return replace(
                    result,
                    original_url=original_url,
                    method="embedded-media",
                    temporary_source=(
                        result.temporary_source or _is_temporary_url(result.resolved_url)
                    ),
                )
            if result.state in {ResolutionState.DRM_PROTECTED, ResolutionState.AUTHENTICATION_REQUIRED}:
                if budget is None:
                    return result
                # Another engine may still reach this player.
                restricted = restricted or result
        return restricted

    def _resolve_direct_candidate(
        self,
        profiles: list[DownloadProfile],
        original_url: str,
        candidate_url: str,
        kind_hint: str,
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
        *,
        referer: str = "",
    ) -> ResolvedSource | ResolverDiagnostic:
        headers = _request_headers_for(candidate_url, referer)
        try:
            response = self._fetch(candidate_url, headers, PROBE_BYTES_LIMIT)
        except urllib.error.HTTPError as exc:
            detail = f"HTTP Error {exc.code}"
            if exc.code in {401, 403}:
                state = (
                    ResolutionState.SESSION_EXPIRED
                    if _is_temporary_url(candidate_url)
                    else ResolutionState.AUTHENTICATION_REQUIRED
                )
                return ResolverDiagnostic(kind_hint or "direct-media", state, detail)
            if exc.code in {404, 410}:
                return ResolverDiagnostic(kind_hint or "direct-media", ResolutionState.MEDIA_UNAVAILABLE, detail)
            return ResolverDiagnostic(kind_hint or "direct-media", ResolutionState.NETWORK_FAILURE, detail)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return ResolverDiagnostic(kind_hint or "direct-media", ResolutionState.NETWORK_FAILURE, str(exc))

        kind = _classify_response(response)
        if kind not in {"hls", "dash", "direct-media"}:
            detail = (
                "the address returned a web page, not media"
                if kind == "html"
                else "candidate was not downloadable media"
            )
            return ResolverDiagnostic(kind_hint or "direct-media", ResolutionState.UNSUPPORTED, detail)
        return self._resolved_http_source(
            profiles,
            original_url,
            response.url,
            kind,
            referer,
            response,
            checked,
            diagnostics,
        )

    def _resolved_http_source(
        self,
        profiles: list[DownloadProfile],
        original_url: str,
        resolved_url: str,
        kind: str,
        referer: str,
        response: FetchResponse,
        checked: tuple[str, ...],
        diagnostics: tuple[ResolverDiagnostic, ...],
    ) -> ResolvedSource | ResolverDiagnostic:
        body_text = response.body.decode("utf-8", errors="ignore")
        if kind in {"hls", "dash"} and _manifest_drm(kind, body_text):
            return ResolverDiagnostic(kind, ResolutionState.DRM_PROTECTED, "manifest declares DRM protected media")

        profile = self._download_profile_for(profiles, "yt-dlp")
        if profile is None or self._which("yt-dlp") is None:
            return ResolverDiagnostic(kind, ResolutionState.SOURCE_FAILED, "yt-dlp is not available for resolved streaming media")

        headers = _request_headers_for(resolved_url, referer)
        self._persist_cookies()
        cookie_path = self._session_store.usable_cookie_file(resolved_url) if self._session_store is not None else None
        protocol = {"hls": "m3u8", "dash": "dash", "direct-media": "http"}[kind]
        manifest_role = ""
        manifest_variants: list[str] = []
        if kind == "hls":
            manifest_role = "master" if "#EXT-X-STREAM-INF" in body_text.upper() else "media"
            if manifest_role == "master":
                # The renditions a master lists are the same media, so they are
                # never offered as files of their own.
                manifest_variants = [
                    urljoin(resolved_url, line.strip())
                    for line in body_text.splitlines()
                    if line.strip() and not line.strip().startswith("#")
                ]
        return ResolvedSource(
            success=True,
            state=ResolutionState.DOWNLOADABLE,
            original_url=original_url,
            resolved_url=resolved_url,
            method=kind,
            profile_id=profile.id,
            profile_name=profile.name,
            protocol=protocol,
            media_items=({
                "url": resolved_url,
                "direct": True,
                "metadata": {
                    "content_type": response.content_type,
                    "manifest_role": manifest_role,
                    **({"manifest_variants": manifest_variants} if manifest_variants else {}),
                },
            },),
            request_headers=tuple(sorted(headers.items(), key=lambda item: item[0].casefold())),
            cookie_file=str(cookie_path or ""),
            temporary_source=_is_temporary_url(resolved_url),
            checked_methods=checked,
            diagnostics=diagnostics,
        )

    def _fetch(
        self,
        url: str,
        headers: dict[str, str],
        limit: int,
        *,
        timeout: float | None = None,
    ) -> FetchResponse:
        if timeout is None:
            budget = self._budget
            timeout = (
                budget.timeout(FETCH_TIMEOUT_S, parent=self._budget_parent_phase)
                if budget is not None
                else FETCH_TIMEOUT_S
            )
        # A blocking read can't be interrupted, so it runs aside while Cancel is
        # watched; on Cancel the read is abandoned and ends at its own timeout.
        return self._call_interruptibly(
            lambda: self._fetch_now(url, headers, limit, timeout), float(timeout) + 2.0
        )

    def _fetch_now(
        self, url: str, headers: dict[str, str], limit: int, timeout: float
    ) -> FetchResponse:
        if self._fetch_callback is not None:
            return self._fetch_callback(url, headers, limit)
        request_headers = dict(headers)
        if limit <= PROBE_BYTES_LIMIT:
            request_headers.setdefault("Range", f"bytes=0-{max(0, limit - 1)}")
        request = urllib.request.Request(url, headers=request_headers, method="GET")
        try:
            with self._opener.open(request, timeout=max(1.0, float(timeout))) as response:
                body = response.read(limit)
                response_headers = tuple((str(name), str(value)) for name, value in response.headers.items())
                content_type = response.headers.get_content_type() if response.headers else ""
                return FetchResponse(
                    url=str(response.geturl() or url),
                    status=int(getattr(response, "status", 200) or 200),
                    content_type=str(content_type or ""),
                    body=body,
                    headers=response_headers,
                )
        finally:
            self._persist_cookies()

    def _persist_cookies(self) -> None:
        if self._session_store is None:
            return
        try:
            self._session_store.save_cookie_jar(self._cookie_jar)
        except OSError:
            pass

    def _ytdlp_context_args(self, url: str, headers: dict[str, str], cookie_file: str = "") -> list[str]:
        args: list[str] = []
        chosen_cookie = cookie_file
        if not chosen_cookie and self._session_store is not None:
            stored = self._session_store.usable_cookie_file(url)
            chosen_cookie = str(stored or "")
        if chosen_cookie:
            args.extend(["--cookies", chosen_cookie])
        args.extend(browser_cookie_args(url))
        for name, value in headers.items():
            if not str(name).strip() or value is None:
                continue
            if str(name).strip().casefold() == "cookie":
                continue  # cookies travel via --cookies <file>, never the command line
            args.extend(["--add-headers", f"{name}:{value}"])
        return args

    @staticmethod
    def _kind_from_url(url: str) -> str:
        extension = _path_extension(url)
        if extension in _HLS_EXTENSIONS:
            return "hls"
        if extension in _DASH_EXTENSIONS:
            return "dash"
        if extension in _DIRECT_MEDIA_EXTENSIONS:
            return "direct-media"
        return ""

    @staticmethod
    def _download_profile_for(profiles: list[DownloadProfile], handler: str) -> DownloadProfile | None:
        return next((profile for profile in profiles if profile.enabled and profile.handler == handler), None)

    @staticmethod
    def _strongest_failure(diagnostics: list[ResolverDiagnostic]) -> ResolutionState:
        if not diagnostics:
            return ResolutionState.SOURCE_FAILED
        return max((item.state for item in diagnostics), key=_failure_priority)

    @staticmethod
    def _failure_result(
        original_url: str,
        checked: list[str],
        diagnostics: list[ResolverDiagnostic],
        state: ResolutionState,
    ) -> ResolvedSource:
        details = [f"{item.method}: {item.detail}" for item in diagnostics if item.detail]
        message = _failure_message(state)
        hint = javascript_runtime_hint("\n".join(details), deno_available=sandbox_which("deno") is not None)
        if hint:
            message = f"{hint}\n\n{message}"
        if details and state is not ResolutionState.CANCELLED:
            message = f"{message}\n\n" + "\n".join(details)
        return ResolvedSource(
            success=False,
            state=state,
            original_url=original_url,
            checked_methods=tuple(checked),
            diagnostics=tuple(diagnostics),
            error=message,
        )
