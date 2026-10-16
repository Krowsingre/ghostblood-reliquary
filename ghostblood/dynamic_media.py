from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from PySide6.QtCore import QByteArray, QObject, QThread, QTimer, QUrl, Qt, Signal, Slot
from PySide6.QtWebEngineCore import (
    QWebEngineHttpRequest,
    QWebEnginePage,
    QWebEngineProfile,
    QWebEngineSettings,
    QWebEngineUrlRequestInfo,
    QWebEngineUrlRequestInterceptor,
)

from .source_resolver import DynamicMediaCandidate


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


@dataclass
class _PendingDiscovery:
    url: str
    headers: dict[str, str]
    timeout_ms: int
    event: threading.Event = field(default_factory=threading.Event)
    candidates: tuple[DynamicMediaCandidate, ...] = ()
    error: str = ""
    expired: bool = False


class _DiscoveryPage(QWebEnginePage):
    """Private, noninteractive page used only to observe runtime media requests."""

    def createWindow(self, _window_type):  # type: ignore[override]
        # Dynamic discovery must never create popup windows or leave the current
        # observation surface. The page is a resolver sensor, not a browser UI.
        return None


class _RequestObserver(QWebEngineUrlRequestInterceptor):
    def __init__(self, callback, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._callback = callback

    def interceptRequest(self, info: QWebEngineUrlRequestInfo) -> None:  # type: ignore[override]
        url = info.requestUrl().toString()
        if not url.startswith(("http://", "https://")):
            return
        first_party = info.firstPartyUrl().toString()
        initiator = info.initiator().toString()
        referer = first_party or initiator
        resource_type = getattr(info.resourceType(), "name", str(info.resourceType()))
        self._callback(url, referer, str(resource_type), "network")


class _BrowserDiscoverySession(QObject):
    finished = Signal(object)

    def __init__(self, pending: _PendingDiscovery, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.pending = pending
        self._observed: dict[str, _ObservedCandidate] = {}
        self._order = 0
        self._finished = False

        self.profile = QWebEngineProfile(self)
        self.profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.MemoryHttpCache)
        self.profile.setPersistentCookiesPolicy(
            QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies
        )
        user_agent = pending.headers.get("User-Agent", "").strip()
        if user_agent:
            self.profile.setHttpUserAgent(user_agent)
        accept_language = pending.headers.get("Accept-Language", "").strip()
        if accept_language:
            self.profile.setHttpAcceptLanguage(accept_language)

        self.interceptor = _RequestObserver(self._observe, self)
        self.profile.setUrlRequestInterceptor(self.interceptor)

        self.page = _DiscoveryPage(self.profile, self)
        settings = self.page.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, False
        )
        settings.setAttribute(
            QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False
        )
        self.page.setAudioMuted(True)
        self.page.loadFinished.connect(self._load_finished)

        self.timeout_timer = QTimer(self)
        self.timeout_timer.setSingleShot(True)
        self.timeout_timer.timeout.connect(self._finish)

        self.settle_timer = QTimer(self)
        self.settle_timer.setSingleShot(True)
        self.settle_timer.timeout.connect(self._collect_runtime_sources)

    def start(self) -> None:
        request = QWebEngineHttpRequest(QUrl(self.pending.url))
        for name, value in self.pending.headers.items():
            clean_name = str(name).strip()
            clean_value = str(value)
            if not clean_name or not clean_value:
                continue
            if "\r" in clean_name + clean_value or "\n" in clean_name + clean_value:
                continue
            try:
                request.setHeader(
                    QByteArray(clean_name.encode("latin-1", errors="ignore")),
                    QByteArray(clean_value.encode("latin-1", errors="ignore")),
                )
            except Exception:
                continue
        self.timeout_timer.start(max(1_000, int(self.pending.timeout_ms)))
        self.page.load(request)

    @Slot(bool)
    def _load_finished(self, _ok: bool) -> None:
        if self._finished:
            return
        # Give deferred player scripts, nested frames, and autoplay media a short
        # bounded window to issue their actual network requests.
        self._prime_media_elements()
        self.settle_timer.start(SETTLE_DELAY_MS)

    def _prime_media_elements(self) -> None:
        script = r"""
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
        try:
            self.page.runJavaScript(script)
        except RuntimeError:
            pass

    @Slot()
    def _collect_runtime_sources(self) -> None:
        if self._finished:
            return
        script = r"""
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

        def complete(value: Any) -> None:
            if isinstance(value, list):
                for item in value:
                    if not isinstance(item, dict):
                        continue
                    self._observe(
                        str(item.get("url") or ""),
                        str(item.get("referer") or self.pending.url),
                        "",
                        str(item.get("source") or "dom"),
                        title=str(item.get("title") or ""),
                        thumbnail=str(item.get("thumbnail") or ""),
                        duration_seconds=item.get("duration_seconds"),
                        width=item.get("width"),
                        height=item.get("height"),
                        group_key=str(item.get("group_key") or ""),
                    )
            self._finish()

        try:
            self.page.runJavaScript(script, complete)
        except RuntimeError:
            self._finish()

    def _observe(
        self,
        url: str,
        referer: str,
        resource_type: str,
        source: str,
        *,
        title: str = "",
        thumbnail: str = "",
        duration_seconds: object = None,
        width: object = None,
        height: object = None,
        group_key: str = "",
    ) -> None:
        score = _candidate_score(url, resource_type, source)
        if score <= 0:
            return
        try:
            duration_value = float(duration_seconds) if duration_seconds is not None else None
        except (TypeError, ValueError):
            duration_value = None
        try:
            width_value = int(width) if width is not None and int(width) > 0 else None
        except (TypeError, ValueError):
            width_value = None
        try:
            height_value = int(height) if height is not None and int(height) > 0 else None
        except (TypeError, ValueError):
            height_value = None
        self._order += 1
        candidate = _ObservedCandidate(
            url=url,
            referer=referer if referer.startswith(("http://", "https://")) else self.pending.url,
            source=source if not resource_type else f"{source}:{resource_type}",
            score=score,
            order=self._order,
            title=str(title or "").strip(),
            thumbnail=str(thumbnail or "").strip(),
            duration_seconds=duration_value if duration_value is not None and duration_value > 0 else None,
            width=width_value,
            height=height_value,
            group_key=str(group_key or "").strip(),
        )
        prior = self._observed.get(url)
        if prior is None or candidate.score > prior.score:
            self._observed[url] = candidate
        elif prior is not None:
            # The network interceptor usually sees a URL before the DOM probe.
            # Merge later player metadata into that existing candidate even when
            # the network classification has the higher technical score.
            prior.title = prior.title or candidate.title
            prior.thumbnail = prior.thumbnail or candidate.thumbnail
            prior.duration_seconds = prior.duration_seconds or candidate.duration_seconds
            prior.width = prior.width or candidate.width
            prior.height = prior.height or candidate.height
            prior.group_key = prior.group_key or candidate.group_key

    @Slot()
    def _finish(self) -> None:
        if self._finished:
            return
        self._finished = True
        self.timeout_timer.stop()
        self.settle_timer.stop()
        try:
            self.page.triggerAction(QWebEnginePage.WebAction.Stop)
        except RuntimeError:
            pass
        ordered = sorted(
            self._observed.values(),
            key=lambda item: (-item.score, item.order),
        )[:MAX_RETURNED_CANDIDATES]
        self.pending.candidates = tuple(
            DynamicMediaCandidate(
                url=item.url,
                referer=item.referer,
                source=item.source,
                score=item.score,
                title=item.title,
                thumbnail=item.thumbnail,
                duration_seconds=item.duration_seconds,
                width=item.width,
                height=item.height,
                group_key=item.group_key,
            )
            for item in ordered
        )
        self.finished.emit(self.pending)


class DynamicMediaDiscoveryBroker(QObject):
    """GUI-thread WebEngine broker for worker-thread source resolution."""

    discovery_requested = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._queue: list[_PendingDiscovery] = []
        self._active: _BrowserDiscoverySession | None = None
        self.discovery_requested.connect(
            self._enqueue,
            Qt.ConnectionType.QueuedConnection,
        )

    def discover(
        self,
        url: str,
        headers: dict[str, str],
        timeout_ms: int = DEFAULT_DISCOVERY_TIMEOUT_MS,
    ) -> tuple[DynamicMediaCandidate, ...]:
        if QThread.currentThread() is self.thread():
            # SourceResolver is intentionally worker-thread code. Blocking the GUI
            # thread while waiting on WebEngine would deadlock its event loop.
            return ()
        pending = _PendingDiscovery(
            url=str(url),
            headers=dict(headers),
            timeout_ms=max(1_000, int(timeout_ms)),
        )
        self.discovery_requested.emit(pending)
        wait_seconds = (pending.timeout_ms / 1000.0) + 2.0
        if not pending.event.wait(wait_seconds):
            pending.expired = True
            return ()
        return pending.candidates

    @Slot(object)
    def _enqueue(self, pending: _PendingDiscovery) -> None:
        if pending.expired:
            return
        self._queue.append(pending)
        self._start_next()

    def _start_next(self) -> None:
        if self._active is not None:
            return
        while self._queue and self._queue[0].expired:
            expired = self._queue.pop(0)
            expired.event.set()
        if not self._queue:
            return
        pending = self._queue.pop(0)
        session = _BrowserDiscoverySession(pending, self)
        session.finished.connect(self._session_finished)
        self._active = session
        session.start()

    @Slot(object)
    def _session_finished(self, pending: _PendingDiscovery) -> None:
        session = self._active
        self._active = None
        pending.event.set()
        if session is not None:
            session.deleteLater()
        self._start_next()


_broker: DynamicMediaDiscoveryBroker | None = None


def install_dynamic_media_discovery(parent: QObject) -> DynamicMediaDiscoveryBroker:
    global _broker
    if _broker is None:
        _broker = DynamicMediaDiscoveryBroker(parent)
    return _broker


def discover_dynamic_media(
    url: str,
    headers: dict[str, str],
    timeout_ms: int = DEFAULT_DISCOVERY_TIMEOUT_MS,
) -> tuple[DynamicMediaCandidate, ...]:
    broker = _broker
    if broker is None:
        return ()
    return broker.discover(url, headers, timeout_ms)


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

    resource = resource_type.casefold()
    source_name = source.casefold()
    if "resourcetypemedia" in resource or source_name in {"dom-media", "dom-source"}:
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
