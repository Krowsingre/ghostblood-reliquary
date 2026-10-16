from __future__ import annotations

import http.cookiejar
import shutil
from pathlib import Path
from urllib.parse import urlparse


class SiteSessionStore:
    """Application-local cookie storage shared by Ghostblood resolver engines.

    The store intentionally uses the standard Netscape cookie-file format so
    packaged command-line engines can consume the same session state without
    depending on a system browser profile.
    """

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.cookie_file = self.root / "cookies.txt"

    def load_cookie_jar(self) -> http.cookiejar.MozillaCookieJar:
        jar = http.cookiejar.MozillaCookieJar(str(self.cookie_file))
        if self.cookie_file.exists():
            try:
                jar.load(ignore_discard=True, ignore_expires=True)
            except (OSError, http.cookiejar.LoadError):
                pass
        return jar

    def save_cookie_jar(self, jar: http.cookiejar.CookieJar) -> None:
        if not any(True for _cookie in jar):
            return
        target = http.cookiejar.MozillaCookieJar(str(self.cookie_file))
        for cookie in jar:
            target.set_cookie(cookie)
        target.save(ignore_discard=True, ignore_expires=True)

    def usable_cookie_file(self, url: str = "") -> Path | None:
        if not self.cookie_file.exists():
            return None
        try:
            jar = self.load_cookie_jar()
            cookies = list(jar)
        except Exception:
            return None
        if not cookies:
            return None
        hostname = (urlparse(url).hostname or "").casefold().lstrip(".")
        if not hostname:
            return self.cookie_file
        for cookie in cookies:
            domain = str(cookie.domain or "").casefold().lstrip(".")
            if not domain or hostname == domain or hostname.endswith(f".{domain}"):
                return self.cookie_file
        return None

    def import_cookie_file(self, source: Path) -> Path:
        """Install a Netscape cookie file into Ghostblood's private store.

        This is the non-UI foundation used by future login/import controls.
        """
        source = Path(source)
        if not source.is_file():
            raise FileNotFoundError(source)
        jar = http.cookiejar.MozillaCookieJar(str(source))
        jar.load(ignore_discard=True, ignore_expires=True)
        if not any(True for _cookie in jar):
            raise ValueError("The cookie file does not contain any cookies.")
        self.root.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, self.cookie_file)
        return self.cookie_file
