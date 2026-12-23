"""What each feature needs, and what to tell the person when something is missing.

Only yt-dlp is required. Deno, FFmpeg/FFprobe and gallery-dl are optional:
their absence turns off the features that need them, never basic downloading
(product rule; GB-010, GB-029).
"""
from __future__ import annotations

# yt-dlp's own wording when a site needs a JavaScript runtime it does not have.
_JS_RUNTIME_MARKERS = (
    "no supported javascript runtime",
    "javascript runtime",
    "js runtime",
    "--js-runtimes",
    "n challenge solving failed",
    "signature solving failed",
    "challenge solving failed",
)

JS_RUNTIME_MESSAGE = (
    "This site needs a JavaScript runtime. Deno is an optional tool: install it from "
    "Maintenance > Tools, then try again."
)


def needs_javascript_runtime(text: str) -> bool:
    lowered = str(text or "").casefold()
    return any(marker in lowered for marker in _JS_RUNTIME_MARKERS)


def javascript_runtime_hint(text: str, *, deno_available: bool) -> str:
    """The specific message to add when yt-dlp asked for a runtime that is not installed."""
    if deno_available or not needs_javascript_runtime(text):
        return ""
    return JS_RUNTIME_MESSAGE


def with_runtime_hint(message: str, *, deno_available: bool) -> str:
    hint = javascript_runtime_hint(message, deno_available=deno_available)
    if not hint or hint in message:
        return message
    return f"{hint}\n\n{message}" if message else hint


__all__ = ["JS_RUNTIME_MESSAGE", "javascript_runtime_hint", "needs_javascript_runtime", "with_runtime_hint"]
