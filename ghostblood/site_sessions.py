from __future__ import annotations

import http.cookiejar
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

# Sign-ins live in memory only. The cookies a site hands back after a sign-in
# are kept for this run of the application and forgotten when it closes. The
# engines (yt-dlp, gallery-dl) can only read cookies from a file, so a private
# short-lived file is written for them inside the temporary folder; those files
# are deleted when the application closes and again at the next start.
_LOCK = threading.RLock()
_COOKIES: dict[tuple[str, str, str], http.cookiejar.Cookie] = {}
_RUN_FILES: list[Path] = []
# GB-016: a browser's sign-in is used only for the sites it was chosen for,
# never for every later download. Host (without "www.") -> browser name.
_BROWSER_SOURCES: dict[str, str] = {}

BROWSER_CHOICES = ("edge", "chrome", "firefox", "brave", "chromium", "opera", "vivaldi")


def _site_host(url: str) -> str:
    host = (urlparse(str(url or "")).hostname or "").casefold()
    return host[4:] if host.startswith("www.") else host


def set_browser_cookie_source(browser: str, urls: Iterable[str] = ()) -> None:
    """Let yt-dlp and gallery-dl read ``browser``'s sign-in for these sites only.

    An empty browser clears the choice for those sites, or for all sites when
    no site is given.
    """
    name = str(browser or "").strip().lower()
    hosts = {h for h in (_site_host(u) for u in urls) if h}
    if not name or name not in BROWSER_CHOICES:
        if hosts:
            for host in hosts:
                _BROWSER_SOURCES.pop(host, None)
        else:
            _BROWSER_SOURCES.clear()
        return
    for host in hosts:
        _BROWSER_SOURCES[host] = name


def browser_cookie_source(url: str = "") -> str:
    host = _site_host(url)
    if not host:
        return next(iter(_BROWSER_SOURCES.values()), "") if url == "" else ""
    for site, browser in _BROWSER_SOURCES.items():
        if host == site or host.endswith("." + site):
            return browser
    return ""


def browser_cookie_args(url: str) -> list[str]:
    """``--cookies-from-browser`` only for a site the person chose it for."""
    browser = browser_cookie_source(url) if _site_host(url) else ""
    return ["--cookies-from-browser", browser] if browser else []


def _host_matches(host: str, domain: str) -> bool:
    domain = domain.casefold().lstrip(".")
    if not domain or not host:
        return False  # GB-016: an empty domain or host matches nothing
    return host == domain or host.endswith("." + domain)


def _cookie_from_cdp(item: dict[str, Any]) -> http.cookiejar.Cookie | None:
    name = str(item.get("name", ""))
    domain = str(item.get("domain", ""))
    if not name or not domain:
        return None
    expires = item.get("expires", -1)
    try:
        expires_value = int(expires) if expires and float(expires) > 0 else None
    except (TypeError, ValueError):
        expires_value = None
    rest = {"HttpOnly": ""} if item.get("httpOnly") else {}
    return http.cookiejar.Cookie(
        0, name, str(item.get("value", "")), None, False, domain, True, domain.startswith("."),
        str(item.get("path", "/") or "/"), True, bool(item.get("secure")), expires_value,
        expires_value is None, None, None, rest,
    )


class SiteSessionStore:
    """Per-run sign-in cookies shared by Ghostblood's resolver engines."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    # -- memory --------------------------------------------------------
    def load_cookie_jar(self) -> http.cookiejar.CookieJar:
        jar = http.cookiejar.CookieJar()
        with _LOCK:
            for cookie in _COOKIES.values():
                jar.set_cookie(cookie)
        return jar

    def save_cookie_jar(self, jar: http.cookiejar.CookieJar) -> None:
        with _LOCK:
            for cookie in jar:
                _COOKIES[(cookie.domain, cookie.path, cookie.name)] = cookie

    def add_browser_cookies(self, cookies: Iterable[dict[str, Any]]) -> int:
        """Remember the cookies a hidden-browser sign-in produced (memory only)."""
        added = 0
        with _LOCK:
            for item in cookies:
                cookie = _cookie_from_cdp(item)
                if cookie is not None:
                    _COOKIES[(cookie.domain, cookie.path, cookie.name)] = cookie
                    added += 1
        return added

    def has_session_for(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").casefold()
        with _LOCK:
            return any(_host_matches(host, c.domain) for c in _COOKIES.values()) if host else False

    def sign_out(self) -> None:
        with _LOCK:
            _COOKIES.clear()
        self.remove_run_files()

    # -- files for the command-line engines ------------------------------
    def usable_cookie_file(self, url: str = "") -> Path | None:
        host = (urlparse(url).hostname or "").casefold()
        with _LOCK:
            cookies = [
                c for c in _COOKIES.values() if not host or _host_matches(host, c.domain)
            ]
        if not cookies:
            return None
        far = int(time.time()) + 86400
        lines = ["# Netscape HTTP Cookie File"]
        for c in cookies:
            domain = ("#HttpOnly_" if c.has_nonstandard_attr("HttpOnly") else "") + c.domain
            lines.append("\t".join((
                domain, "TRUE" if c.domain.startswith(".") else "FALSE", c.path or "/",
                "TRUE" if c.secure else "FALSE", str(c.expires or far), c.name, c.value or "",
            )))
        target = self.root / f"session-{uuid.uuid4().hex}.txt"
        descriptor = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write("\n".join(lines) + "\n")
        with _LOCK:
            _RUN_FILES.append(target)
        return target

    def import_cookie_file(self, source: Path) -> int:
        """Load a Netscape cookie file into this run's memory (not copied to disk)."""
        source = Path(source)
        if not source.is_file():
            raise FileNotFoundError(source)
        jar = http.cookiejar.MozillaCookieJar(str(source))
        jar.load(ignore_discard=True, ignore_expires=True)
        count = 0
        with _LOCK:
            for cookie in jar:
                _COOKIES[(cookie.domain, cookie.path, cookie.name)] = cookie
                count += 1
        if not count:
            raise ValueError("The cookie file does not contain any cookies.")
        return count

    # -- cleanup ---------------------------------------------------------
    def remove_run_files(self) -> None:
        with _LOCK:
            files = list(_RUN_FILES)
            _RUN_FILES.clear()
        for path in files:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def purge_stored_files(self) -> None:
        """Delete anything an earlier run or an older version left on disk."""
        for pattern in ("session-*.txt", "cookies.txt"):
            for path in self.root.glob(pattern):
                try:
                    path.unlink()
                except OSError:
                    pass
