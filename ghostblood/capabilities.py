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


# GB-029: one answer to "can feature F run, and if not, why".
_FEATURE_NEEDS: dict[str, tuple[tuple[str, ...], str]] = {
    "download": (("yt-dlp",), "Ghostblood's yt-dlp is missing. Open Maintenance > Tools to repair it."),
    "inspect": (("yt-dlp",), "Ghostblood's yt-dlp is missing. Open Maintenance > Tools to repair it."),
    "gallery": (("gallery-dl",), "gallery-dl is an optional tool: install it from Maintenance > Tools."),
    "preview": (("ffmpeg",), "Streaming Preview needs FFmpeg, an optional tool: install it from Maintenance > Tools."),
    "audio-extraction": (("ffmpeg", "ffprobe"),
                         "Saving audio needs FFmpeg, an optional tool: install it from Maintenance > Tools."),
    "merge": (("ffmpeg",), "Joining separate video and audio needs FFmpeg, an optional tool."),
    "verify": (("ffprobe",), "Checking finished files needs FFprobe (part of FFmpeg), an optional tool."),
    "javascript": (("deno",), JS_RUNTIME_MESSAGE),
}


def feature_status(feature: str, which=None) -> tuple[bool, str]:
    """(True, "") when ``feature`` can run now, else (False, the reason to show)."""
    if which is None:
        from .runtime_tools import sandbox_ready_which as which
    needs = _FEATURE_NEEDS.get(feature)
    if needs is None:
        raise KeyError(feature)
    programs, reason = needs
    missing = [p for p in programs if which(p) is None]
    return (not missing, "" if not missing else reason)


__all__ = ["JS_RUNTIME_MESSAGE", "feature_status", "javascript_runtime_hint", "needs_javascript_runtime", "with_runtime_hint"]
