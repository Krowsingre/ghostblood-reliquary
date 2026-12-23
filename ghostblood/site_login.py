"""Step-by-step sign-in driven in a hidden browser.

The user types a username and password into Ghostblood's own bar. This module
puts them into the site's real login page, one screen at a time (username first
then password, one-time codes, "approve on your phone"), then hands back the
session cookies. Nothing is written to disk and the credentials are not kept.
"""
from __future__ import annotations

import json
import re
import random
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable
from urllib.parse import urlparse

from .hidden_browser import BrowserUnavailable, CDPError, HiddenBrowser


class StepKind(str, Enum):
    USERNAME = "username"
    PASSWORD = "password"
    BOTH = "both"
    CODE = "code"
    APPROVAL = "approval"
    CAPTCHA = "captcha"
    PASSKEY = "passkey"
    WARNING = "warning"
    SIGNED_IN = "signed_in"
    UNKNOWN = "unknown"


class Outcome(str, Enum):
    SIGNED_IN = "signed_in"
    WRONG_CREDENTIALS = "wrong_credentials"
    NEEDS_CODE = "needs_code"
    WAITING_APPROVAL = "waiting_approval"
    CAPTCHA = "captcha"
    LOCKED = "locked"
    PASSKEY_ONLY = "passkey_only"
    UNSUPPORTED = "unsupported"
    NO_BROWSER = "no_browser"
    ERROR = "error"
    CANCELLED = "cancelled"


@dataclass
class Step:
    kind: StepKind
    heading: str = ""
    url: str = ""
    error_text: str = ""


@dataclass
class LoginResult:
    outcome: Outcome
    message: str = ""
    heading: str = ""
    cookies: list[dict[str, Any]] = field(default_factory=list)


# Known login pages. Anything else opens the source page and looks for a form.
_LOGIN_PAGES = (
    ("facebook.com", "https://www.facebook.com/login/"),
    ("instagram.com", "https://www.instagram.com/accounts/login/"),
    ("twitter.com", "https://x.com/i/flow/login"),
    ("x.com", "https://x.com/i/flow/login"),
    ("tiktok.com", "https://www.tiktok.com/login/phone-or-email/email"),
    ("reddit.com", "https://www.reddit.com/login/"),
)
_GENERIC_LOGIN_PATHS = ("/login", "/signin", "/accounts/login", "/users/sign_in")


def login_url_for(source_url: str) -> str:
    host = (urlparse(source_url).hostname or "").casefold()
    for domain, page in _LOGIN_PAGES:
        if host == domain or host.endswith("." + domain):
            return page
    return source_url


_INSPECT_JS = r"""
(() => {
  const visible = (e) => {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'
      && s.opacity !== '0';
  };
  const labelOf = (e) => {
    let t = e.getAttribute('aria-label') || e.placeholder || '';
    if (!t && e.id) { const l = document.querySelector('label[for="' + CSS.escape(e.id) + '"]'); if (l) t = l.innerText; }
    if (!t) { const l = e.closest('label'); if (l) t = l.innerText; }
    return (t || '').trim().slice(0, 80);
  };
  document.querySelectorAll('[data-gb]').forEach((e) => e.removeAttribute('data-gb'));
  const skip = ['hidden','checkbox','radio','submit','button','image','file','reset','range','color'];
  const inputs = [];
  document.querySelectorAll('input,textarea').forEach((e) => {
    if (skip.includes((e.type || '').toLowerCase()) || !visible(e) || e.disabled || e.readOnly) return;
    e.setAttribute('data-gb', 'i' + inputs.length);
    inputs.push({ id: 'i' + inputs.length, type: (e.type || 'text').toLowerCase(), name: e.name || '',
      domid: e.id || '', ac: (e.autocomplete || '').toLowerCase(), label: labelOf(e),
      maxlength: e.maxLength > 0 ? e.maxLength : 0, inputmode: e.inputMode || '' });
  });
  const buttons = [];
  document.querySelectorAll('button,input[type=submit],input[type=button],[role=button],a').forEach((e) => {
    if (!visible(e) || e.disabled) return;
    const text = ((e.innerText || e.value || e.getAttribute('aria-label') || '') + '').trim().slice(0, 60);
    if (!text) return;
    e.setAttribute('data-gb', 'b' + buttons.length);
    buttons.push({ id: 'b' + buttons.length, text, submit: (e.type || '').toLowerCase() === 'submit',
      tag: e.tagName.toLowerCase() });
  });
  const heading = (document.querySelector('h1,h2,[role=heading]') || {}).innerText || document.title || '';
  const body = (document.body ? document.body.innerText : '') || '';
  const captcha = !!Array.from(document.querySelectorAll(
    'iframe[src*="recaptcha"],iframe[src*="hcaptcha"],iframe[src*="arkoselabs"],iframe[src*="captcha" i],' +
    '[data-sitekey],.g-recaptcha,.h-captcha,#captcha,[id*="captcha" i]')).some(visible);
  return { url: location.href, heading: heading.trim().slice(0, 120), body: body.slice(0, 1500),
           inputs, buttons, captcha };
})()
"""

_USER_RE = re.compile(r"user|e-?mail|login|phone|mobile|identifier|account|handle|name", re.I)
_CODE_RE = re.compile(r"code|otp|token|verif|2fa|pin|security|authenticat", re.I)
_APPROVE_RE = re.compile(
    r"approve|check your (phone|device|notifications?)|on your (phone|device)|waiting for|"
    r"we sent (a )?(notification|request)|tap (yes|approve)", re.I)
_PASSKEY_RE = re.compile(r"passkey|security key|windows hello|touch id|fingerprint|biometric", re.I)
_ALT_RE = re.compile(r"password|another way|other way|different way|try another|more options", re.I)
_SUBMIT_RE = re.compile(r"^(log ?in|sign ?in|next|continue|submit|verify|confirm|send|done)\b", re.I)
_CONSENT_RE = re.compile(
    r"^(allow all( cookies)?|accept all( cookies)?|accept( cookies)?|only allow essential cookies|"
    r"decline optional cookies|got it|i agree|agree)$", re.I)
_ERROR_RE = re.compile(
    r"incorrect|wrong|invalid|not recogni[sz]ed|doesn.t match|couldn.t find|try again|"
    r"unable to log|sorry, your|failed", re.I)
# The site is warning about the account or the sign-in itself. Ghostblood stops at
# the first one: pressing on is how an account gets locked for good.
_WARNING_RE = re.compile(
    r"(account|profile)\s+(has\s+been\s+|is\s+|was\s+)?(temporarily\s+)?(locked|disabled|suspended|restricted|limited)|"
    r"temporarily\s+(locked|blocked|restricted)|suspicious\s+(activity|login|sign-?in)|"
    r"unusual\s+(activity|login|sign-?in)|automated\s+(behaviou?r|activity)|"
    r"too\s+many\s+(failed\s+)?(attempts|requests|tries)|(try|come back)\s+again\s+(later|in\s+\d+)|"
    r"(we|we've)\s+(limited|restricted|locked)\s+your|violat\w+\s+(our|the)\s+(terms|community)", re.I)
_LOGIN_URL_RE = re.compile(r"login|signin|sign-in|log-in|auth|checkpoint|challenge|verify|two_factor", re.I)


def classify(page: dict[str, Any]) -> Step:
    """Decide what the page is asking for right now."""
    inputs = page.get("inputs") or []
    body = str(page.get("body") or "")
    heading = str(page.get("heading") or "")
    url = str(page.get("url") or "")
    if _WARNING_RE.search(heading + " " + body[:800]):
        return Step(StepKind.WARNING, heading, url, error_text=heading or body[:100])
    has_password = any(i["type"] == "password" for i in inputs)
    others = [i for i in inputs if i["type"] != "password"]

    def describe(i: dict[str, Any]) -> str:
        return " ".join((i["name"], i["domid"], i["ac"], i["label"]))

    code_inputs = [
        i for i in others
        if i["ac"] == "one-time-code"
        or (_CODE_RE.search(describe(i)) and not _USER_RE.search(i["ac"] + i["name"]))
        or (i["inputmode"] == "numeric" and 0 < i["maxlength"] <= 8)
    ]
    user_inputs = [i for i in others if i not in code_inputs]
    user_like = [i for i in user_inputs if _USER_RE.search(describe(i))] or (
        user_inputs[:1] if len(user_inputs) == 1 else []
    )
    if has_password and user_like:
        return Step(StepKind.BOTH, heading, url)
    if has_password:
        return Step(StepKind.PASSWORD, heading, url)
    if code_inputs:
        return Step(StepKind.CODE, heading, url)
    if user_like:
        return Step(StepKind.USERNAME, heading, url)
    if page.get("captcha"):
        return Step(StepKind.CAPTCHA, heading, url)
    if not inputs and _APPROVE_RE.search(body):
        return Step(StepKind.APPROVAL, heading, url)
    if not inputs and _PASSKEY_RE.search(heading + " " + body[:400]):
        return Step(StepKind.PASSKEY, heading, url)
    if not inputs and not _LOGIN_URL_RE.search(url):
        return Step(StepKind.SIGNED_IN, heading, url)
    return Step(StepKind.UNKNOWN, heading, url)


class SiteLogin:
    """One sign-in attempt in one hidden browser. Call close() when finished."""

    def __init__(self, browser: HiddenBrowser | None = None, *, human: bool = True,
                 sleep: Callable[[float], None] = time.sleep, rng: random.Random | None = None) -> None:
        self.browser = browser or HiddenBrowser()
        self._started = False
        self.last_page: dict[str, Any] = {}
        self.human = human
        self._sleep = sleep
        self._rng = rng or random.Random()

    def _pause(self, low: float, high: float) -> None:
        """A short, uneven wait, as a person has between actions."""
        if self.human:
            self._sleep(self._rng.uniform(low, high))

    def _type(self, text: str) -> None:
        """Type one character at a time with uneven gaps (a person, not a paste)."""
        if not self.human:
            self.browser.insert_text(text)
            return
        for index, char in enumerate(text):
            self.browser.insert_text(char)
            self._sleep(self._rng.uniform(0.05, 0.17))
            if index and index % self._rng.randint(5, 9) == 0:
                self._sleep(self._rng.uniform(0.2, 0.5))

    # -- lifecycle -----------------------------------------------------
    def open(self, source_url: str) -> Step:
        if not self._started:
            self.browser.start()
            self._started = True
        self.browser.navigate(login_url_for(source_url))
        self._dismiss_consent()
        step = self.inspect()
        if step.kind in (StepKind.UNKNOWN, StepKind.SIGNED_IN) and login_url_for(source_url) == source_url:
            # A generic site: try its usual login addresses.
            parts = urlparse(source_url)
            for path in _GENERIC_LOGIN_PATHS:
                self.browser.navigate(f"{parts.scheme}://{parts.netloc}{path}")
                self._dismiss_consent()
                candidate = self.inspect()
                if candidate.kind in (StepKind.BOTH, StepKind.USERNAME, StepKind.PASSWORD):
                    return candidate
            self.browser.navigate(source_url)
            step = self.inspect()
        return step

    def close(self) -> None:
        self.last_page = {}
        try:
            self.browser.close()
        finally:
            self._started = False

    # -- looking --------------------------------------------------------
    def inspect(self) -> Step:
        try:
            page = self.browser.evaluate(_INSPECT_JS) or {}
        except CDPError:
            time.sleep(0.5)
            page = self.browser.evaluate(_INSPECT_JS) or {}
        self.last_page = page
        step = classify(page)
        if _ERROR_RE.search(str(page.get("body") or "")):
            step.error_text = "The site reported a problem."
        return step

    def _dismiss_consent(self) -> None:
        try:
            page = self.browser.evaluate(_INSPECT_JS) or {}
        except CDPError:
            return
        for button in page.get("buttons", []):
            if _CONSENT_RE.match(button["text"].strip()):
                self._click(button["id"])
                time.sleep(0.6)
                return

    # -- acting ---------------------------------------------------------
    def _center(self, element_id: str) -> tuple[float, float] | None:
        value = self.browser.evaluate(
            "(() => { const e = document.querySelector('[data-gb=\"%s\"]'); if (!e) return null;"
            " e.scrollIntoView({block:'center'}); const r = e.getBoundingClientRect();"
            " return [r.x + r.width/2, r.y + r.height/2]; })()" % element_id
        )
        return (value[0], value[1]) if value else None

    def _click(self, element_id: str) -> bool:
        point = self._center(element_id)
        if point is None:
            return False
        self._pause(0.25, 0.7)
        self.browser.click_at(*point)
        return True

    def _fill(self, element_id: str, text: str) -> bool:
        point = self._center(element_id)
        if point is None:
            return False
        self._pause(0.3, 0.8)
        self.browser.click_at(*point)
        self.browser.evaluate(
            "(() => { const e = document.querySelector('[data-gb=\"%s\"]'); if (e) { e.focus();"
            " if (e.select) e.select(); } })()" % element_id
        )
        self._pause(0.15, 0.4)
        self._type(text)
        return True

    def _submit(self) -> None:
        page = self.last_page
        buttons = page.get("buttons", [])
        choice = next((b for b in buttons if b["submit"] and _SUBMIT_RE.match(b["text"])), None) \
            or next((b for b in buttons if _SUBMIT_RE.match(b["text"])), None) \
            or next((b for b in buttons if b["submit"]), None)
        if choice is not None and self._click(choice["id"]):
            return
        self.browser.press_enter()

    def _settle(self, before_url: str, before_sig: str) -> None:
        deadline = time.monotonic() + 14.0
        time.sleep(1.0)
        while time.monotonic() < deadline:
            try:
                ready = self.browser.evaluate("document.readyState", timeout=5) == "complete"
            except CDPError:
                ready = False
            if ready:
                url = self.browser.current_url()
                signature = self._signature()
                if url != before_url or signature != before_sig:
                    time.sleep(0.5)
                    return
            time.sleep(0.4)

    def _signature(self) -> str:
        try:
            page = self.browser.evaluate(_INSPECT_JS) or {}
        except CDPError:
            return ""
        return json.dumps([[i["type"], i["name"]] for i in page.get("inputs", [])]) + str(page.get("heading", ""))

    def submit(self, step: Step, *, username: str = "", password: str = "", code: str = "") -> Step:
        """Fill in what this screen asks for, press its button, return the next screen."""
        page = self.last_page
        inputs = page.get("inputs", [])
        before_url = self.browser.current_url()
        before_sig = self._signature()
        if step.kind in (StepKind.BOTH, StepKind.USERNAME):
            target = next((i for i in inputs if i["type"] != "password"), None)
            if target and username:
                self._fill(target["id"], username)
        if step.kind in (StepKind.BOTH, StepKind.PASSWORD):
            target = next((i for i in inputs if i["type"] == "password"), None)
            if target and password:
                self._fill(target["id"], password)
        if step.kind == StepKind.CODE:
            target = next((i for i in inputs if i["type"] != "password"), None)
            if target and code:
                self._fill(target["id"], code)
        self._pause(0.4, 1.0)
        self._submit()
        self._settle(before_url, before_sig)
        return self.inspect()

    def choose_password_option(self) -> bool:
        """On a screen with no fields, click "use password instead" style links."""
        for button in self.last_page.get("buttons", []):
            if _ALT_RE.search(button["text"]):
                url = self.browser.current_url()
                sig = self._signature()
                if self._click(button["id"]):
                    self._settle(url, sig)
                    return True
        return False

    def cookies(self) -> list[dict[str, Any]]:
        return self.browser.cookies()


def run_login(
    source_url: str,
    username: str,
    password: str,
    *,
    ask_code: Callable[[str], str | None],
    on_status: Callable[[str], None] = lambda _text: None,
    cancelled: Callable[[], bool] = lambda: False,
    login: SiteLogin | None = None,
    approval_seconds: float = 150.0,
    human: bool = True,
) -> LoginResult:
    """Drive a whole sign-in. ``ask_code`` is called when a code is needed."""
    login = login or SiteLogin(human=human)
    try:
        try:
            on_status("Opening the sign-in page")
            step = login.open(source_url)
        except BrowserUnavailable as exc:
            return LoginResult(Outcome.NO_BROWSER, str(exc))
        password_tries = 0
        for _ in range(12):
            if cancelled():
                return LoginResult(Outcome.CANCELLED)
            if step.kind is StepKind.WARNING:
                return LoginResult(Outcome.LOCKED, step.error_text, step.heading)
            if step.kind is StepKind.SIGNED_IN:
                # GB-016: a page without inputs is not proof. Look again once the
                # page has settled, and require the site to have set cookies.
                login._sleep(1.5)
                again = login.inspect()
                if again.kind is not StepKind.SIGNED_IN:
                    step = again
                    continue
                cookies = login.cookies()
                if not cookies:
                    return LoginResult(Outcome.UNSUPPORTED, heading=again.heading or again.url)
                return LoginResult(Outcome.SIGNED_IN, cookies=cookies, heading=again.heading)
            if step.kind in (StepKind.BOTH, StepKind.PASSWORD):
                password_tries += 1
                if password_tries > 1:
                    return LoginResult(Outcome.WRONG_CREDENTIALS, step.error_text or "", step.heading)
                on_status("Signing in")
                step = login.submit(step, username=username, password=password)
            elif step.kind is StepKind.USERNAME:
                on_status("Entering your username")
                step = login.submit(step, username=username)
            elif step.kind is StepKind.CODE:
                code = ask_code(step.heading or "Enter the code the site sent you")
                if not code:
                    return LoginResult(Outcome.CANCELLED)
                on_status("Checking the code")
                step = login.submit(step, code=code)
            elif step.kind is StepKind.APPROVAL:
                on_status("Waiting for you to approve the sign-in on your phone")
                deadline = time.monotonic() + approval_seconds
                while time.monotonic() < deadline and not cancelled():
                    time.sleep(2.0)
                    step = login.inspect()
                    if step.kind is not StepKind.APPROVAL:
                        break
                else:
                    return LoginResult(Outcome.WAITING_APPROVAL, "Nobody approved the sign-in in time.")
            elif step.kind is StepKind.PASSKEY:
                if login.choose_password_option():
                    step = login.inspect()
                    continue
                return LoginResult(Outcome.PASSKEY_ONLY, heading=step.heading)
            elif step.kind is StepKind.CAPTCHA:
                return LoginResult(Outcome.CAPTCHA, heading=step.heading)
            else:  # unknown
                if login.choose_password_option():
                    step = login.inspect()
                    continue
                return LoginResult(Outcome.UNSUPPORTED, heading=step.heading or step.url)
        return LoginResult(Outcome.UNSUPPORTED, heading=step.heading)
    except BrowserUnavailable as exc:
        return LoginResult(Outcome.NO_BROWSER, str(exc))
    except CDPError as exc:
        return LoginResult(Outcome.ERROR, str(exc))
    finally:
        login.close()


_PROGID_BROWSERS = (
    ("msedgehtm", "edge"), ("chromehtml", "chrome"), ("firefox", "firefox"),
    ("bravehtml", "brave"), ("vivaldi", "vivaldi"), ("opera", "opera"),
    ("chromium", "chromium"),
)
_DESKTOP_BROWSERS = (
    ("microsoft-edge", "edge"), ("google-chrome", "chrome"), ("firefox", "firefox"),
    ("brave", "brave"), ("vivaldi", "vivaldi"), ("opera", "opera"), ("chromium", "chromium"),
)


def _match_browser(text: str, table) -> str:
    lowered = text.casefold()
    for marker, name in table:
        if marker in lowered:
            return name
    return ""


def default_browser() -> str:
    """The browser the system opens web links with, or "" when unknown."""
    import subprocess
    import sys

    try:
        if sys.platform == "win32":
            import winreg

            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice",
            )
            with key:
                progid = str(winreg.QueryValueEx(key, "ProgId")[0])
            return _match_browser(progid, _PROGID_BROWSERS)
        out = subprocess.run(
            ["xdg-settings", "get", "default-web-browser"],
            capture_output=True, text=True, timeout=3,
        ).stdout
        return _match_browser(out, _DESKTOP_BROWSERS)
    except Exception:
        return ""


def installed_cookie_browsers() -> list[str]:
    """Browsers whose existing sign-in yt-dlp can read; the default one comes first."""
    import os
    import shutil
    import sys
    from pathlib import Path

    found: list[str] = []

    def exists(*paths: str) -> bool:
        return any(path and Path(path).is_file() for path in paths)

    if sys.platform == "win32":
        roots = [os.environ.get(v, "") for v in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")]
        for name, relative in (
            ("edge", "Microsoft/Edge/Application/msedge.exe"),
            ("chrome", "Google/Chrome/Application/chrome.exe"),
            ("firefox", "Mozilla Firefox/firefox.exe"),
            ("brave", "BraveSoftware/Brave-Browser/Application/brave.exe"),
            ("vivaldi", "Vivaldi/Application/vivaldi.exe"),
            ("opera", "Opera/opera.exe"),
        ):
            if exists(*[str(Path(r) / relative) for r in roots if r]):
                found.append(name)
    else:
        for program, name in _DESKTOP_BROWSERS:
            if shutil.which(program):
                found.append(name)
    preferred = default_browser()
    if preferred in found:
        found.remove(preferred)
        found.insert(0, preferred)
    return found
