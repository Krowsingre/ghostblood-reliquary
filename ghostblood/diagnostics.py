"""Redaction and formatting helpers for the existing message log.

Ghostblood keeps one diagnostic file, ``logs/message-log.txt``. These helpers
make what goes into it useful (which methods were tried and why each failed)
and safe (no query strings, cookies or authorization values).
"""
from __future__ import annotations

import platform
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .version import APP_VERSION

MAX_LOG_BYTES = 1_000_000
MAX_DETAIL_CHARS = 400

_URL_RE = re.compile(r"https?://[^\s\"'<>]+", re.IGNORECASE)
_HEADER_RE = re.compile(
    r"(?i)\b(authorization|proxy-authorization|cookie|set-cookie|x-api-key|x-auth-token)\b(\s*[:=]\s*)([^\r\n]+)"
)
_SECRET_ARG_RE = re.compile(
    r"(?i)(--?(?:password|username|video-password|ap-password|cookies-from-browser|netrc-cmd)\s+)(\S+)"
)


def redact_url(url: str) -> str:
    """Drop the query string and fragment, and any user info, from a URL."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    query = "?<redacted>" if parts.query else ""
    base = urlunsplit((parts.scheme, host, parts.path, "", ""))
    return f"{base}{query}"


def redact_text(text: str) -> str:
    cleaned = _HEADER_RE.sub(lambda m: f"{m.group(1)}{m.group(2)}<redacted>", str(text or ""))
    cleaned = _SECRET_ARG_RE.sub(lambda m: f"{m.group(1)}<redacted>", cleaned)
    return _URL_RE.sub(lambda m: redact_url(m.group(0)), cleaned)


def clip(text: str, limit: int = MAX_DETAIL_CHARS) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def environment_line() -> str:
    return f"{APP_VERSION}; {platform.system()} {platform.release()}; Python {platform.python_version()}"


def attempt_started(attempt_id: str, mode: str, urls: list[str]) -> str:
    shown = ", ".join(redact_url(url) for url in urls)
    return f"[{attempt_id}] Download started: mode={mode}; {environment_line()}; url={shown}"


def resolution_lines(attempt_id: str, source_url: str, result: Any) -> list[str]:
    """One summary line plus one line per attempted method, in the order tried."""
    state = getattr(getattr(result, "state", None), "value", getattr(result, "state", ""))
    summary = (
        f"[{attempt_id}] Resolution {'succeeded' if result.success else 'failed'} "
        f"for {redact_url(source_url)}: state={state}; method={result.method or '-'}; "
        f"checked={', '.join(result.checked_methods) or '-'}"
    )
    if result.success and result.resolved_url:
        summary += f"; media={redact_url(result.resolved_url)}"
    lines = [summary]
    for item in getattr(result, "diagnostics", ()) or ():
        item_state = getattr(item.state, "value", item.state)
        lines.append(
            f"[{attempt_id}]   {item.method}: {item_state}: {clip(redact_text(item.detail))}"
        )
    return lines


def failure_line(attempt_id: str, kind: str, checked: tuple[str, ...], error: str) -> str:
    return (
        f"[{attempt_id}] Download failed: kind={kind or 'unknown'}; "
        f"checked={', '.join(checked) or '-'}; {clip(redact_text(error), 900)}"
    )
