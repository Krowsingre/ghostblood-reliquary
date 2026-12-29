from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlparse

from .source_resolver import DynamicMediaCandidate

# Last-resort page discovery. When the normal engines and static parsing find
# nothing, a hidden Edge/Chrome (no window, throwaway profile, nothing bundled
# with Ghostblood) opens the page, lets its own scripts run, and reports the
# network requests and media elements it saw. It only discovers candidates; it
# never downloads, and SourceResolver still classifies every URL it returns.

DEFAULT_DISCOVERY_TIMEOUT_MS = 12_000
SETTLE_DELAY_MS = 2_500
MAX_RETURNED_CANDIDATES = 24

_MEDIA_EXTENSIONS = {
    ".m3u8",
    ".m3u",
    ".mpd",
    ".mp4",
    ".m4v",
    ".webm",
    ".mov",
    ".mkv",
    ".avi",
    ".flv",
    ".mp3",
    ".m4a",
    ".aac",
    ".ogg",
    ".oga",
    ".opus",
    ".wav",
    ".flac",
}
_SEGMENT_EXTENSIONS = {".ts", ".m2ts", ".m4s", ".cmfv", ".cmfa"}
_STATIC_EXTENSIONS = {
    ".css",
    ".js",
    ".mjs",
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".map",
}
_MEDIA_HINTS = (
    "m3u8",
    "manifest",
    "playlist",
    "master",
    "stream",
    "media",
    "video",
    "audio",
    "source",
    "playback",
    "hls",
    "dash",
)


@dataclass
class _ObservedCandidate:
    url: str
    referer: str
    source: str
    score: int
    order: int
    title: str = ""
    thumbnail: str = ""
    duration_seconds: float | None = None
    width: int | None = None
    height: int | None = None
    group_key: str = ""



_BLOCKED_HEADERS = {"host", "content-length", "connection", "accept-encoding"}


def _safe_headers(headers: dict[str, str]) -> dict[str, str]:
    clean: dict[str, str] = {}
    for name, value in (headers or {}).items():
        name, value = str(name).strip(), str(value)
        if not name or not value or name.casefold() in _BLOCKED_HEADERS:
            continue
        if "\r" in name + value or "\n" in name + value:
            continue
        clean[name] = value
    return clean


def _page_cookies(header: str, url: str) -> list[dict[str, Any]]:
    """A Cookie header as CDP cookies scoped to the page's own URL."""
    parsed = urlparse(str(url or ""))
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return []
    out = []
    for part in str(header or "").split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name:
            out.append({"name": name, "value": value, "url": f"{parsed.scheme}://{parsed.hostname}/"})
    return out


_PRIME_SCRIPT = r"""
(() => {
  for (const node of document.querySelectorAll('video,audio')) {
    try {
      node.muted = true;
      const promise = node.play();
      if (promise && promise.catch) promise.catch(() => {});
    } catch (_) {}
  }
  return true;
})()
"""

_COLLECT_SCRIPT = r"""
(() => {
  const out = [];
  const pageTitle = document.title || '';
  const pageThumbNode = document.querySelector(
    'meta[property="og:image"],meta[name="twitter:image"],link[rel="image_src"]'
  );
  const pageThumb = pageThumbNode
    ? (pageThumbNode.content || pageThumbNode.href || '')
    : '';
  const push = (url, referer, source, hints = {}) => {
    if (typeof url !== 'string' || !/^https?:\/\//i.test(url)) return;
    out.push({
      url,
      referer: referer || location.href,
      source,
      title: hints.title || pageTitle,
      thumbnail: hints.thumbnail || pageThumb,
      duration_seconds: Number.isFinite(hints.duration_seconds) ? hints.duration_seconds : null,
      width: Number.isFinite(hints.width) ? hints.width : null,
      height: Number.isFinite(hints.height) ? hints.height : null,
      group_key: hints.group_key || '',
    });
  };
  let mediaIndex = 0;
  for (const node of document.querySelectorAll('video,audio')) {
    const hints = {
      title: node.getAttribute('title') || pageTitle,
      thumbnail: node.poster || pageThumb,
      duration_seconds: Number.isFinite(node.duration) ? node.duration : null,
      width: Number.isFinite(node.videoWidth) && node.videoWidth > 0 ? node.videoWidth : null,
      height: Number.isFinite(node.videoHeight) && node.videoHeight > 0 ? node.videoHeight : null,
      group_key: 'media-' + mediaIndex,
    };
    push(node.currentSrc, location.href, 'dom-media', hints);
    push(node.src, location.href, 'dom-media', hints);
    for (const child of node.querySelectorAll('source')) {
      push(child.src, location.href, 'dom-source', hints);
    }
    mediaIndex += 1;
  }
  try {
    for (const entry of performance.getEntriesByType('resource')) {
      push(
        entry.name,
        location.href,
        'performance:' + (entry.initiatorType || 'resource'),
        {title: pageTitle, thumbnail: pageThumb}
      );
    }
  } catch (_) {}
  return out;
})()
"""


class _Cancelled(Exception):
    pass


def discover_dynamic_media(
    url: str,
    headers: dict[str, str],
    timeout_ms: int = DEFAULT_DISCOVERY_TIMEOUT_MS,
    *,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[DynamicMediaCandidate, ...]:
    """Observe ``url`` in a hidden browser and report the media it loads.

    ``cancel_check`` is polled at least every half second; on Cancel the
    browser is closed and nothing is returned.
    """
    from .hidden_browser import BrowserUnavailable, CDPError, HiddenBrowser, find_browser

    cancelled = cancel_check or (lambda: False)

    def check() -> None:
        if cancelled():
            raise _Cancelled()

    if not find_browser() or cancelled():
        return ()
    deadline = time.monotonic() + max(1_000, int(timeout_ms)) / 1000.0
    observed: dict[str, _ObservedCandidate] = {}
    order = 0

    def observe(item_url: str, referer: str, resource_type: str, source: str, **hints: Any) -> None:
        nonlocal order
        score = _candidate_score(item_url, resource_type, source)
        if score <= 0:
            return
        order += 1
        candidate = _ObservedCandidate(
            url=item_url,
            referer=referer if referer.startswith(("http://", "https://")) else url,
            source=source if not resource_type else f"{source}:{resource_type}",
            score=score,
            order=order,
            title=str(hints.get("title") or "").strip(),
            thumbnail=str(hints.get("thumbnail") or "").strip(),
            duration_seconds=_positive_float(hints.get("duration_seconds")),
            width=_positive_int(hints.get("width")),
            height=_positive_int(hints.get("height")),
            group_key=str(hints.get("group_key") or "").strip(),
        )
        prior = observed.get(item_url)
        if prior is None or candidate.score > prior.score:
            observed[item_url] = candidate
        else:
            prior.title = prior.title or candidate.title
            prior.thumbnail = prior.thumbnail or candidate.thumbnail
            prior.duration_seconds = prior.duration_seconds or candidate.duration_seconds
            prior.width = prior.width or candidate.width
            prior.height = prior.height or candidate.height
            prior.group_key = prior.group_key or candidate.group_key

    def absorb(events: list[dict[str, Any]]) -> None:
        for event in events:
            if event.get("method") != "Network.requestWillBeSent":
                continue
            params = event.get("params", {})
            request = params.get("request", {})
            observe(
                str(request.get("url") or ""),
                str(params.get("documentURL") or url),
                str(params.get("type") or ""),
                "network",
            )

    try:
        with HiddenBrowser() as browser:
            browser.call("Network.enable")
            extra = _safe_headers(headers)
            # GB-016: extra headers go to every origin the page touches, so a
            # Cookie header there would leak to third parties. Cookies are set
            # in the browser's jar for the page's own site instead.
            cookies = _page_cookies(extra.pop("Cookie", "") or extra.pop("cookie", ""), url)
            for key in [k for k in extra if k.casefold() == "cookie"]:
                extra.pop(key)
            if cookies:
                browser.call("Network.setCookies", {"cookies": cookies})
            if extra:
                browser.call("Network.setExtraHTTPHeaders", {"headers": extra})
            check()
            browser.call("Page.navigate", {"url": url})
            remaining = lambda: max(0.0, deadline - time.monotonic())  # noqa: E731
            load_deadline = time.monotonic() + min(remaining(), 12.0)
            # Let the navigation commit before asking for readyState, so the
            # blank start page can't answer "complete".
            absorb(browser.drain_events(0.4))
            while time.monotonic() < load_deadline:
                check()
                try:
                    if browser.evaluate("document.readyState", timeout=2) == "complete":
                        break
                except CDPError:
                    pass  # the page is changing under us
                absorb(browser.drain_events(0.3))
            check()
            try:
                browser.evaluate(_PRIME_SCRIPT, timeout=5)
            except CDPError:
                pass
            settle_until = time.monotonic() + min(SETTLE_DELAY_MS / 1000.0, remaining())
            while time.monotonic() < settle_until:
                check()
                absorb(browser.drain_events(min(0.5, max(0.01, settle_until - time.monotonic()))))
            check()
            try:
                values = browser.evaluate(_COLLECT_SCRIPT, timeout=min(8.0, max(1.0, remaining())))
            except CDPError:
                values = None
            absorb(browser.drain_events())
            for item in values if isinstance(values, list) else []:
                if isinstance(item, dict):
                    observe(
                        str(item.get("url") or ""),
                        str(item.get("referer") or url),
                        "",
                        str(item.get("source") or "dom"),
                        title=item.get("title"),
                        thumbnail=item.get("thumbnail"),
                        duration_seconds=item.get("duration_seconds"),
                        width=item.get("width"),
                        height=item.get("height"),
                        group_key=item.get("group_key"),
                    )
    except (BrowserUnavailable, CDPError, OSError, _Cancelled):
        return ()

    ordered = sorted(observed.values(), key=lambda item: (-item.score, item.order))
    return tuple(
        DynamicMediaCandidate(
            url=item.url, referer=item.referer, source=item.source, score=item.score,
            title=item.title, thumbnail=item.thumbnail, duration_seconds=item.duration_seconds,
            width=item.width, height=item.height, group_key=item.group_key,
        )
        for item in ordered[:MAX_RETURNED_CANDIDATES]
    )


def _positive_float(value: object) -> float | None:
    try:
        number = float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
    return number if number is not None and number > 0 else None


def _positive_int(value: object) -> int | None:
    number = _positive_float(value)
    return int(number) if number else None


def _candidate_score(url: str, resource_type: str = "", source: str = "") -> int:
    parsed = urlparse(str(url or ""))
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return 0

    path = parsed.path.casefold()
    lowered = str(url).casefold()
    extension = ""
    if "." in path.rsplit("/", 1)[-1]:
        extension = "." + path.rsplit(".", 1)[-1]
    if extension in _STATIC_EXTENSIONS:
        return 0
    if extension in _SEGMENT_EXTENSIONS:
        return 0
    if extension in {".m3u8", ".m3u", ".mpd"} or any(
        marker in lowered for marker in (".m3u8", ".mpd")
    ):
        return 120
    if extension in _MEDIA_EXTENSIONS:
        return 110

    # GB-011: the DevTools protocol reports "Media"; the old Qt WebEngine path
    # reported "ResourceTypeMedia". Both mean the browser fetched it as media.
    resource = resource_type.casefold().strip()
    source_name = source.casefold()
    if resource in {"media", "resourcetypemedia"} or source_name in {"dom-media", "dom-source"}:
        return 100

    hinted = any(token in lowered for token in _MEDIA_HINTS)
    if hinted and any(token in resource for token in ("xhr", "fetch", "json", "subresource")):
        return 85
    if hinted and any(token in source_name for token in ("fetch", "xmlhttprequest", "resource")):
        return 80

    # Generic XHR/fetch requests are retained at low priority because some
    # players use extensionless manifest endpoints. SourceResolver still probes
    # and classifies every returned URL before treating it as media.
    if any(token in resource for token in ("xhr", "fetch")):
        return 45
    if any(token in source_name for token in ("fetch", "xmlhttprequest")):
        return 40
    return 0
