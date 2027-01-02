from __future__ import annotations

import json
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
# After the first settle, the page is looked at again this often until it is
# done or the time limit. A page is done when nothing new has turned up for
# QUIET_AFTER_MEDIA_S once media was seen, or, before any media, when the page
# has been idle (no script, data or media requests, no new players) for
# IDLE_BEFORE_MEDIA_S. Neither ever passes the absolute time limit.
OBSERVE_INTERVAL_S = 1.0
QUIET_AFTER_MEDIA_S = 4.0
IDLE_BEFORE_MEDIA_S = 4.0
# Request types that mean a player is still being built.
_ACTIVITY_TYPES = {"Document", "Script", "XHR", "Fetch", "Media", "Manifest"}

# Why an observation ended; see ``DiscoveryObservation.reason``.
REASON_SETTLED = "settled"
REASON_TIME_LIMIT = "time-limit"
REASON_LOAD_FAILED = "load-failed"
REASON_NO_BROWSER = "no-browser"
REASON_CANCELLED = "cancelled"
REASON_BROWSER_ERROR = "browser-error"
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



class DiscoveryObservation(tuple):
    """The candidates of one observation, plus why it ended.

    A plain tuple to every caller that only wants the candidates; ``reason``
    is one of the ``REASON_*`` values and ``detail`` a short explanation
    (for example the browser's own load error).
    """

    reason: str
    detail: str

    def __new__(cls, items=(), reason: str = REASON_SETTLED, detail: str = ""):
        value = super().__new__(cls, tuple(items))
        value.reason = reason
        value.detail = detail
        return value

    @property
    def incomplete(self) -> bool:
        return self.reason == REASON_TIME_LIMIT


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
  // Start every muted player, in this document and in every embedded player
  // frame the page itself can reach (same-site frames share this document's
  // process; other sites' frames are primed through their own session).
  const walk = (doc, depth) => {
    for (const node of doc.querySelectorAll('video,audio')) {
      // Once per element and source: a player created or given a new source
      // later is started when it appears, one already tried is left alone.
      const key = (node.currentSrc || node.src || '') + '#' + node.querySelectorAll('source').length;
      if (node.__ghostbloodPrimed === key) continue;
      node.__ghostbloodPrimed = key;
      try {
        node.muted = true;
        const promise = node.play();
        if (promise && promise.catch) promise.catch(() => {});
      } catch (_) {}
    }
    if (depth >= 3) return;
    for (const frame of doc.querySelectorAll('iframe,frame')) {
      let child = null;
      try { child = frame.contentDocument; } catch (_) {}
      if (child) walk(child, depth + 1);
    }
  };
  walk(document, 0);
  return true;
})()
"""

# How many players the page has now (media elements and frames, nested
# same-site frames included), so a player added later extends the look.
_STATE_SCRIPT = r"""
(() => {
  let players = 0;
  const walk = (doc, depth) => {
    players += doc.querySelectorAll('video,audio,iframe,frame').length;
    if (depth >= 3) return;
    for (const frame of doc.querySelectorAll('iframe,frame')) {
      let child = null;
      try { child = frame.contentDocument; } catch (_) {}
      if (child) walk(child, depth + 1);
    }
  };
  walk(document, 0);
  return [players];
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
  // Each document gets a frame tag (top, top.f0, top.f0.f1 ...), and every
  // player's group key starts with it, so media-0 in one frame never merges
  // with media-0 in another.
  const walk = (doc, tag, depth) => {
    let here = location.href;
    try { here = doc.location.href || here; } catch (_) {}
    // Each media element keeps the number it was first given, across the
    // repeated looks: a player that replaces another element (an advert
    // swapped for the main video) gets a new number, so the two are never
    // taken for renditions of one file.
    let view = null;
    try { view = doc.defaultView; } catch (_) {}
    const counter = view || {};
    for (const node of doc.querySelectorAll('video,audio')) {
      if (node.__ghostbloodMediaId === undefined) {
        counter.__ghostbloodMediaSeq = (counter.__ghostbloodMediaSeq || 0) + 1;
        node.__ghostbloodMediaId = counter.__ghostbloodMediaSeq - 1;
      }
      const mediaIndex = node.__ghostbloodMediaId;
      const hints = {
        title: node.getAttribute('title') || pageTitle,
        thumbnail: node.poster || pageThumb,
        duration_seconds: Number.isFinite(node.duration) ? node.duration : null,
        width: Number.isFinite(node.videoWidth) && node.videoWidth > 0 ? node.videoWidth : null,
        height: Number.isFinite(node.videoHeight) && node.videoHeight > 0 ? node.videoHeight : null,
        group_key: tag + '/media-' + mediaIndex,
      };
      push(node.currentSrc, here, 'dom-media', hints);
      push(node.src, here, 'dom-media', hints);
      for (const child of node.querySelectorAll('source')) {
        push(child.src, here, 'dom-source', hints);
      }
    }
    try {
      for (const entry of doc.defaultView.performance.getEntriesByType('resource')) {
        push(
          entry.name,
          here,
          'performance:' + (entry.initiatorType || 'resource'),
          {title: pageTitle, thumbnail: pageThumb}
        );
      }
    } catch (_) {}
    let frameIndex = 0;
    for (const frame of doc.querySelectorAll('iframe,frame')) {
      const childTag = tag + '.f' + frameIndex;
      frameIndex += 1;
      push(frame.src || '', here, 'frame', {group_key: childTag});
      if (depth >= 3) continue;
      let child = null;
      try { child = frame.contentDocument; } catch (_) {}
      if (child) walk(child, childTag, depth + 1);
    }
  };
  walk(document, __FRAME_TAG__, 0);
  return out;
})()
"""

# Embedded players hosted on another site run as separate browser targets;
# at most this many are followed per page.
MAX_FOLLOWED_FRAMES = 8
# Player addresses (iframe src) handed back for the engines to try.
MAX_RETURNED_FRAMES = 8


def _collect_script(tag: str) -> str:
    return _COLLECT_SCRIPT.replace("__FRAME_TAG__", json.dumps(tag))


class _Cancelled(Exception):
    pass


def discover_dynamic_media(
    url: str,
    headers: dict[str, str],
    timeout_ms: int = DEFAULT_DISCOVERY_TIMEOUT_MS,
    *,
    cancel_check: Callable[[], bool] | None = None,
) -> "DiscoveryObservation":
    """Observe ``url`` in a hidden browser and report the media it loads.

    Embedded players are followed too: players from another site are attached
    as their own targets (their network traffic, play and collect scripts run
    there), and players on the same site are walked from the page's document.
    Every player address seen is returned as well, with source ``"frame"``, so
    the engines can try it. ``cancel_check`` is polled at least every half
    second; on Cancel the browser is closed and nothing is returned.

    The page is watched until it is done, not for one fixed pause: players a
    script builds after the page has loaded are started and collected when
    they appear (see ``OBSERVE_INTERVAL_S`` and the quiet and idle periods),
    and ``timeout_ms`` is the absolute limit. The result is a
    ``DiscoveryObservation``: its ``reason`` says whether the page settled,
    the time limit cut the look short (candidates so far are kept), the page
    failed to load, or no browser could be used.
    """
    from .hidden_browser import BrowserUnavailable, CDPError, HiddenBrowser, find_browser

    cancelled = cancel_check or (lambda: False)

    def check() -> None:
        if cancelled():
            raise _Cancelled()

    if cancelled():
        return DiscoveryObservation((), REASON_CANCELLED)
    if not find_browser():
        return DiscoveryObservation((), REASON_NO_BROWSER, "no supported browser is installed")
    deadline = time.monotonic() + max(1_000, int(timeout_ms)) / 1000.0
    observed: dict[str, _ObservedCandidate] = {}
    frames: dict[str, _ObservedCandidate] = {}
    order = 0
    # When something new last turned up, and when the page last did work that
    # means a player may still be coming.
    last_new = [0.0]
    last_activity = [0.0]
    reason = REASON_SETTLED
    detail = ""

    def observe(item_url: str, referer: str, resource_type: str, source: str, **hints: Any) -> None:
        nonlocal order
        if source == "frame":
            # Every player address is kept for the engines, whatever it ends
            # in: a page can be served from an address ending in .mp4. One that
            # looks like a file is also offered as a file.
            if item_url not in frames and _is_page_url(item_url):
                last_new[0] = time.monotonic()
                order += 1
                frames[item_url] = _ObservedCandidate(
                    url=item_url,
                    referer=referer if referer.startswith(("http://", "https://")) else url,
                    source="frame", score=0, order=order,
                    group_key=str(hints.get("group_key") or "").strip(),
                )
            if _candidate_score(item_url) <= 0:
                return
            source = "frame-media"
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
        if prior is None:
            last_new[0] = time.monotonic()
        if prior is None or candidate.score > prior.score:
            if prior is not None:
                candidate.group_key = candidate.group_key or prior.group_key
            observed[item_url] = candidate
        else:
            prior.title = prior.title or candidate.title
            prior.thumbnail = prior.thumbnail or candidate.thumbnail
            prior.duration_seconds = prior.duration_seconds or candidate.duration_seconds
            prior.width = prior.width or candidate.width
            prior.height = prior.height or candidate.height
            prior.group_key = prior.group_key or candidate.group_key

    try:
        with HiddenBrowser() as browser:
            # Player frames from other sites: session id -> frame tag.
            followed: dict[str, str] = {}
            pending: list[tuple[str, dict[str, Any]]] = []
            # Tags are never reused, even after a frame goes away, so two
            # players can't end up with the same group keys.
            attached = [0]

            def follow(session: str, info: dict[str, Any]) -> None:
                if session in followed or attached[0] >= MAX_FOLLOWED_FRAMES:
                    return
                attached[0] += 1
                tag = f"t{attached[0]}"
                followed[session] = tag
                frame_url = str(info.get("url") or "")
                observe(frame_url, url, "", "frame", group_key=tag)
                for method, params in (
                    ("Network.enable", {}),
                    ("Network.setUserAgentOverride", browser.user_agent_override),
                    ("Target.setAutoAttach", _AUTO_ATTACH),
                    ("Runtime.runIfWaitingForDebugger", {}),
                ):
                    if method == "Network.setUserAgentOverride" and not params:
                        continue
                    try:
                        browser.call(method, params, timeout=5, session=session)
                    except CDPError:
                        pass  # the frame went away; its traffic seen so far still counts

            def absorb(events: list[dict[str, Any]]) -> None:
                for event in events:
                    method = event.get("method")
                    params = event.get("params", {}) or {}
                    if method == "Target.attachedToTarget":
                        info = params.get("targetInfo", {}) or {}
                        session = str(params.get("sessionId") or "")
                        if session and info.get("type") == "iframe":
                            pending.append((session, info))
                        continue
                    if method == "Target.detachedFromTarget":
                        followed.pop(str(params.get("sessionId") or ""), None)
                        continue
                    if method != "Network.requestWillBeSent":
                        continue
                    if str(params.get("type") or "") in _ACTIVITY_TYPES:
                        last_activity[0] = time.monotonic()
                    request = params.get("request", {})
                    observe(
                        str(request.get("url") or ""),
                        str(params.get("documentURL") or url),
                        str(params.get("type") or ""),
                        "network",
                    )
                while pending:
                    follow(*pending.pop(0))

            def run_everywhere(script_for: Callable[[str], str], timeout: float) -> list[Any]:
                values: list[Any] = []
                for session, tag in [("", "top"), *followed.items()]:
                    check()
                    try:
                        value = browser.evaluate(
                            script_for(tag),
                            timeout=min(timeout, max(1.0, remaining())),
                            session=session or None,
                        )
                    except CDPError:
                        continue
                    if isinstance(value, list):
                        values.extend(value)
                return values

            remaining = lambda: max(0.0, deadline - time.monotonic())  # noqa: E731
            browser.call("Network.enable")
            try:
                browser.call("Target.setAutoAttach", _AUTO_ATTACH, timeout=5, session=browser.page_session)
            except CDPError:
                pass  # an older browser: same-site players are still walked from the page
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
            navigation = browser.call("Page.navigate", {"url": url}) or {}
            load_error = str(navigation.get("errorText") or "").strip()
            if load_error:
                return DiscoveryObservation((), REASON_LOAD_FAILED, load_error)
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
            absorb(browser.drain_events())
            loaded_at = time.monotonic()
            last_activity[0] = max(last_activity[0], loaded_at)

            def collect() -> None:
                for item in run_everywhere(_collect_script, 8.0):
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

            def player_count() -> int:
                total = 0
                for value in run_everywhere(lambda _tag: _STATE_SCRIPT, 3.0):
                    if isinstance(value, (int, float)):
                        total += int(value)
                return total

            run_everywhere(lambda _tag: _PRIME_SCRIPT, 5.0)
            players_seen = player_count()
            settle_until = loaded_at + SETTLE_DELAY_MS / 1000.0
            while True:
                # Wait for the next look, keeping the network events coming.
                look_at = min(deadline, time.monotonic() + OBSERVE_INTERVAL_S)
                while time.monotonic() < look_at:
                    check()
                    absorb(browser.drain_events(min(0.5, max(0.01, look_at - time.monotonic()))))
                check()
                absorb(browser.drain_events())
                collect()
                absorb(browser.drain_events())
                now = time.monotonic()
                if now >= deadline - 0.05:
                    reason = REASON_TIME_LIMIT
                    break
                # New players (or a player given a new source) are started now
                # and count as new, so an early advertisement can't end the look.
                count = player_count()
                if count > players_seen:
                    last_new[0] = now
                players_seen = max(players_seen, count)
                run_everywhere(lambda _tag: _PRIME_SCRIPT, 5.0)
                if now < settle_until:
                    continue
                if observed:
                    if now - last_new[0] >= QUIET_AFTER_MEDIA_S:
                        break
                elif now - max(last_new[0], last_activity[0]) >= IDLE_BEFORE_MEDIA_S:
                    break
    except _Cancelled:
        return DiscoveryObservation((), REASON_CANCELLED)
    except (BrowserUnavailable, CDPError, OSError) as exc:
        if not observed and not frames:
            reason = REASON_NO_BROWSER if isinstance(exc, BrowserUnavailable) else REASON_BROWSER_ERROR
            return DiscoveryObservation((), reason, str(exc)[:180])
        # The browser went away mid-look: what it had already seen still counts.
        reason, detail = REASON_BROWSER_ERROR, str(exc)[:180]

    ordered = sorted(observed.values(), key=lambda item: (-item.score, item.order))
    players = sorted(frames.values(), key=lambda item: item.order)
    return DiscoveryObservation(
        (DynamicMediaCandidate(
            url=item.url, referer=item.referer, source=item.source, score=item.score,
            title=item.title, thumbnail=item.thumbnail, duration_seconds=item.duration_seconds,
            width=item.width, height=item.height, group_key=item.group_key,
        )
        for item in [*ordered[:MAX_RETURNED_CANDIDATES], *players[:MAX_RETURNED_FRAMES]]),
        reason,
        detail,
    )


_AUTO_ATTACH = {"autoAttach": True, "waitForDebuggerOnStart": False, "flatten": True}


def _is_page_url(url: str) -> bool:
    parsed = urlparse(str(url or ""))
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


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
