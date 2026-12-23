"""Pick the real error out of a tool's output, and keep secrets out of it (GB-013, RP-022).

yt-dlp and gallery-dl print progress and warnings after an error, so the last
line of output is often not the reason a run failed. The tools mark their
errors as records ("ERROR:" for yt-dlp, "[error]" for gallery-dl); those are
used first, and English phrases only as a fallback. Everything that is shown
or stored goes through ``redact`` first.
"""
from __future__ import annotations

import re
from typing import Iterable

_PROGRESS = re.compile(r"^\s*\[(?:download|hlsnative|dashsegments|Merger|ExtractAudio|info)\]", re.IGNORECASE)
_PERCENT = re.compile(r"^\s*\d{1,3}(?:\.\d+)?%")
_YTDLP_ERROR = re.compile(r"^\s*ERROR:\s*(.*)$")
_GALLERY_ERROR = re.compile(r"^\s*(?:\[[^\]]*\])*\[error\]\s*(.*)$", re.IGNORECASE)
_WARNING = re.compile(r"^\s*(?:WARNING:|(?:\[[^\]]*\])*\[warning\])", re.IGNORECASE)
_HTTP_STATUS = re.compile(r"(?:http error|status code|http status|\bHTTP/\d(?:\.\d)?)\s*:?\s*(\d{3})\b", re.IGNORECASE)

_SECRET_PARAMS = re.compile(
    r"([?&](?:[\w.-]*token|sig|signature|key|api_key|apikey|auth|authorization|session|sessionid|"
    r"password|pass|pwd|secret|policy|credential|x-amz-signature|x-amz-credential|x-amz-security-token)=)[^&\s\"'#]+",
    re.IGNORECASE,
)
_SECRET_HEADERS = re.compile(r"((?:cookie|authorization|set-cookie|x-api-key)\s*[:=]\s*)[^\r\n]+", re.IGNORECASE)
_USERINFO = re.compile(r"(https?://)[^/\s:@]+:[^/\s@]+@", re.IGNORECASE)


def _lines(output: str | Iterable[str]) -> list[str]:
    if isinstance(output, str):
        return output.splitlines()
    return [str(line) for line in output]


def error_records(output: str | Iterable[str]) -> list[str]:
    """The tool's own error records, in order."""
    found = []
    for line in _lines(output):
        match = _YTDLP_ERROR.match(line) or _GALLERY_ERROR.match(line)
        if match and match.group(1).strip():
            found.append(match.group(1).strip())
    return found


def primary_error(output: str | Iterable[str], fallback: str) -> str:
    """The best single reason a run failed, already redacted."""
    records = error_records(output)
    if records:
        return redact(records[-1])
    for line in reversed(_lines(output)):
        text = line.strip()
        if not text or _PROGRESS.match(text) or _PERCENT.match(text) or _WARNING.match(text):
            continue
        return redact(text)
    return redact(fallback)


def http_status(text: str) -> int | None:
    match = _HTTP_STATUS.search(str(text or ""))
    return int(match.group(1)) if match else None


def redact(text: str) -> str:
    """Remove tokens, signatures, cookies, credentials and URL passwords."""
    text = _SECRET_PARAMS.sub(r"\1REDACTED", str(text or ""))
    text = _SECRET_HEADERS.sub(r"\1REDACTED", text)
    return _USERINFO.sub(r"\1REDACTED@", text)


__all__ = ["error_records", "http_status", "primary_error", "redact"]
