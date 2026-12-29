from __future__ import annotations

import hashlib
import http.cookiejar
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

# Sign-ins live in memory only. The cookies a site hands back after a sign-in,
# or that the person imports from a cookies.txt file, are kept for this run of
# the application and forgotten when it closes or when Clear Sign-ins is
# pressed. The engines (yt-dlp, gallery-dl) can only read cookies from a file,
# so a short-lived file is written for them in the "site-sessions" folder under
# the per-user app data folder (``paths.py``). On Windows that folder sits under
# %LOCALAPPDATA%, whose default permissions already let only this user, SYSTEM
# and administrators in; the 0o600 mode below only matters on other systems.
# One file is kept per site and rewritten when its cookies change. The files
# are deleted at Clear Sign-ins, when the application closes and again at the
# next start.
_LOCK = threading.RLock()
_COOKIES: dict[tuple[str, str, str], http.cookiejar.Cookie] = {}
_RUN_FILES: list[Path] = []
# Host the file was written for ("" = every cookie) -> (file, fingerprint).
_HOST_FILES: dict[str, tuple[Path, str]] = {}

# A cookies.txt larger than this is not read (a full browser export is far
# smaller; anything bigger is almost certainly the wrong file).
COOKIE_FILE_MAX_BYTES = 5 * 1024 * 1024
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


class CookieImportError(ValueError):
    """A cookies file could not be used. ``reason`` is one of:

    ``format`` (not a cookies.txt), ``no_match`` (nothing for the site),
    ``expired`` (everything for the site has expired), ``unreadable``.
    """

    def __init__(self, reason: str, result: "CookieImportResult | None" = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.result = result or CookieImportResult()


@dataclass
class CookieImportResult:
    kept: int = 0
    ignored_other_sites: int = 0
    expired: int = 0
    sites: list[str] = field(default_factory=list)


@dataclass
class _ParsedCookies:
    cookies: list[http.cookiejar.Cookie]
    expired: list[http.cookiejar.Cookie]
    header_missing: bool
    malformed: int


_NETSCAPE_HEADERS = ("# netscape http cookie file", "# http cookie file")
_HTTPONLY_PREFIX = "#HttpOnly_"


def _decode_cookie_bytes(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _display_host(domain: str) -> str:
    host = str(domain or "").casefold().lstrip(".")
    return host[4:] if host.startswith("www.") else host


def parse_cookie_text(text: str, *, now: float | None = None) -> _ParsedCookies:
    """Read Netscape cookies.txt text, forgiving what exporters get wrong.

    The header line may be missing, malformed lines are skipped, a UTF-8 BOM is
    ignored, expired cookies are set aside, and the HttpOnly mark is kept.
    """
    now = time.time() if now is None else now
    text = text.lstrip("\ufeff")
    lines = text.splitlines()
    first = next((line.strip() for line in lines if line.strip()), "")
    header_missing = not first.casefold().startswith(_NETSCAPE_HEADERS)
    cookies: list[http.cookiejar.Cookie] = []
    expired: list[http.cookiejar.Cookie] = []
    malformed = 0
    for line in lines:
        line = line.rstrip("\r\n")
        if not line.strip():
            continue
        http_only = False
        if line.startswith(_HTTPONLY_PREFIX):
            http_only = True
            line = line[len(_HTTPONLY_PREFIX):]
        elif line.lstrip().startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) == 6:
            parts.append("")  # an empty value with its tab trimmed
        if len(parts) != 7:
            malformed += 1
            continue
        domain, flag, path, secure, expires, name, value = parts
        domain = domain.strip()
        name = name.strip()
        if not domain or not name or flag.strip().upper() not in ("TRUE", "FALSE") \
                or secure.strip().upper() not in ("TRUE", "FALSE"):
            malformed += 1
            continue
        try:
            expires_value = int(float(expires.strip() or "0"))
        except ValueError:
            malformed += 1
            continue
        session = expires_value <= 0
        cookie = http.cookiejar.Cookie(
            0, name, value, None, False, domain, True, domain.startswith("."),
            path.strip() or "/", True, secure.strip().upper() == "TRUE",
            None if session else expires_value, session, None, None,
            {"HttpOnly": ""} if http_only else {},
        )
        if not session and expires_value < now:
            expired.append(cookie)
        else:
            cookies.append(cookie)
    return _ParsedCookies(cookies, expired, header_missing, malformed)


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

    def add_browser_cookies(
        self, cookies: Iterable[dict[str, Any]], *, only_for: Iterable[str] = (),
    ) -> int:
        """Remember the cookies a hidden-browser sign-in produced (memory only).

        ``only_for`` keeps just the cookies those sites would be sent, so a
        sign-in to an embedded player's site leaves every other site alone.
        """
        hosts = [h for h in ((urlparse(u).hostname or "").casefold() for u in only_for) if h]
        added = 0
        with _LOCK:
            for item in cookies:
                cookie = _cookie_from_cdp(item)
                if cookie is not None and hosts and not any(
                    _host_matches(host, cookie.domain) for host in hosts
                ):
                    continue
                if cookie is not None:
                    _COOKIES[(cookie.domain, cookie.path, cookie.name)] = cookie
                    added += 1
        return added

    def has_session_for(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").casefold()
        with _LOCK:
            return any(_host_matches(host, c.domain) for c in _COOKIES.values()) if host else False

    def sign_out(self) -> None:
        """Forget every sign-in: cookies, browser choices and the engine files."""
        with _LOCK:
            _COOKIES.clear()
            _BROWSER_SOURCES.clear()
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
        for c in sorted(cookies, key=lambda c: (c.domain, c.path or "/", c.name)):
            domain = ("#HttpOnly_" if c.has_nonstandard_attr("HttpOnly") else "") + c.domain
            lines.append("\t".join((
                domain, "TRUE" if c.domain.startswith(".") else "FALSE", c.path or "/",
                "TRUE" if c.secure else "FALSE", str(c.expires or far), c.name, c.value or "",
            )))
        # The far expiry for session cookies changes every second; leave it out
        # of the fingerprint so the same cookies keep the same file.
        fingerprint = hashlib.sha256(
            "\n".join(
                f"{c.domain}\t{c.path}\t{c.name}\t{c.value}\t{c.expires}\t{c.secure}"
                for c in sorted(cookies, key=lambda c: (c.domain, c.path or "/", c.name))
            ).encode("utf-8")
        ).hexdigest()
        text = "\n".join(lines) + "\n"
        with _LOCK:
            existing = _HOST_FILES.get(host)
            if existing is not None and existing[1] == fingerprint and existing[0].is_file():
                return existing[0]
            target = existing[0] if existing is not None else self.root / f"session-{uuid.uuid4().hex}.txt"
            try:
                self._write_private(target, text)
            except OSError:
                # An engine may still hold the old file open (Windows); use a new one.
                target = self.root / f"session-{uuid.uuid4().hex}.txt"
                self._write_private(target, text)
            if target not in _RUN_FILES:
                _RUN_FILES.append(target)
            _HOST_FILES[host] = (target, fingerprint)
        return target

    @staticmethod
    def _write_private(target: Path, text: str) -> None:
        temporary = target.with_name(target.name + f".{uuid.uuid4().hex[:8]}.tmp")
        descriptor = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            os.replace(temporary, target)
        except OSError:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def import_cookie_file(self, source: Path, urls: Iterable[str] = ()) -> CookieImportResult:
        """Load a Netscape cookies.txt into this run's memory (never copied to disk).

        With ``urls``, only cookies for those sites are kept; everything else in
        the file is dropped at once. Expired cookies are skipped. Raises
        ``CookieImportError`` with a reason code the card turns into a sentence.
        """
        source = Path(source)
        try:
            if source.stat().st_size > COOKIE_FILE_MAX_BYTES:
                raise CookieImportError("unreadable")
            with source.open("rb") as handle:
                raw = handle.read(COOKIE_FILE_MAX_BYTES + 1)
        except CookieImportError:
            raise
        except OSError as exc:
            raise CookieImportError("unreadable") from exc
        if len(raw) > COOKIE_FILE_MAX_BYTES:
            raise CookieImportError("unreadable")
        parsed = parse_cookie_text(_decode_cookie_bytes(raw))
        if parsed.header_missing and not parsed.cookies and not parsed.expired:
            raise CookieImportError("format")
        hosts = {h for h in ((urlparse(str(u or "")).hostname or "").casefold() for u in urls) if h}
        result = CookieImportResult()

        def in_scope(cookie: http.cookiejar.Cookie) -> bool:
            return not hosts or any(_host_matches(host, cookie.domain) for host in hosts)

        kept = [c for c in parsed.cookies if in_scope(c)]
        result.ignored_other_sites = len(parsed.cookies) - len(kept)
        expired_in_scope = [c for c in parsed.expired if in_scope(c)]
        result.ignored_other_sites += len(parsed.expired) - len(expired_in_scope)
        result.expired = len(expired_in_scope)
        if not kept:
            raise CookieImportError("expired" if expired_in_scope else "no_match", result)
        with _LOCK:
            for cookie in kept:
                _COOKIES[(cookie.domain, cookie.path, cookie.name)] = cookie
        result.kept = len(kept)
        result.sites = sorted({_display_host(c.domain) for c in kept})
        return result

    def signed_in_sites(self) -> list[str]:
        """Sites that have cookies or a chosen browser sign-in this run."""
        with _LOCK:
            sites = {_display_host(c.domain) for c in _COOKIES.values()}
            sites.update(_display_host(host) for host in _BROWSER_SOURCES)
        return sorted(site for site in sites if site)

    # -- cleanup ---------------------------------------------------------
    def remove_run_files(self) -> None:
        with _LOCK:
            files = list(_RUN_FILES)
            _RUN_FILES.clear()
            _HOST_FILES.clear()
        for path in files:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def purge_stored_files(self) -> None:
        """Delete anything an earlier run or an older version left on disk."""
        for pattern in ("session-*.txt", "session-*.tmp", "cookies.txt"):
            for path in self.root.glob(pattern):
                try:
                    path.unlink()
                except OSError:
                    pass
