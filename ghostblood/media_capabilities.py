"""Shared, conservative interpretation of resolver evidence."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class MediaCapabilities:
    has_audio: bool | None = None
    has_video: bool | None = None
    evidence: tuple[str, ...] = ()


def is_attached_picture(stream: dict) -> bool:
    disposition = stream.get("disposition")
    return isinstance(disposition, dict) and str(disposition.get("attached_pic", 0)).lower() in {"1", "true"}


def is_still_image(metadata: dict[str, Any]) -> bool:
    container = metadata.get("format") or {}
    names = str(container.get("format_name") or "").split(",") if isinstance(container, dict) else []
    return any(name in {"image2", "image2pipe", "png_pipe", "jpeg_pipe", "bmp_pipe", "webp_pipe", "tiff_pipe"} for name in names)


def normalize_capabilities(metadata: dict[str, Any]) -> MediaCapabilities:
    streams = metadata.get("streams")
    if isinstance(streams, list) and streams and all(isinstance(s, dict) for s in streams):
        # A successful stream inventory can establish absence. Artwork is not video.
        audio = any(s.get("codec_type") == "audio" for s in streams)
        video = not is_still_image(metadata) and any(s.get("codec_type") == "video"
                    and not is_attached_picture(s) for s in streams)
        if all(s.get("codec_type") in {"audio", "video", "subtitle", "data", "attachment"} for s in streams):
            return MediaCapabilities(audio, video, ("stream inventory",))
    formats = metadata.get("formats")
    rows = [s for s in formats if isinstance(s, dict) and not s.get("has_drm")
            and s.get("protocol") != "mhtml" and s.get("vcodec") != "images"] if isinstance(formats, list) else []
    if not rows:
        rows = [metadata]
    def presence(key: str) -> bool | None:
        values = [str(row.get(key) or "").strip().lower() for row in rows]
        if any(v not in {"", "none", "unknown", "null"} for v in values):
            return True
        if values and all(v == "none" for v in values):
            return False
        return None
    audio, video = presence("acodec"), presence("vcodec")
    evidence = ("codec metadata",) if audio is not None or video is not None else ()
    # File names, MIME types and manifests are retained as hints, not proof of streams.
    return MediaCapabilities(audio, video, evidence)


def compatibility_error(mode: str, items: tuple[dict, ...], has_audio=None, has_video=None) -> str:
    if mode not in {"audio", "video"}:
        return "The requested media mode is invalid."
    key = "has_audio" if mode == "audio" else "has_video"
    checks = items or ({"has_audio": has_audio, "has_video": has_video},)
    for index, item in enumerate(checks, 1):
        if item.get(key) is False:
            return (f"{mode.title()} was requested, but source item {index} has no {mode} stream. "
                    "Choose another mode or source and try again.")
    return ""


@dataclass(frozen=True)
class MediaCapabilityDecision:
    action: str
    message: str = ""


def media_capability_decision(mode: str, items: tuple[dict, ...]) -> MediaCapabilityDecision:
    """Return the user-facing capability gate without exposing resolver internals."""
    requested = str(mode or "").strip().lower()
    if requested not in {"audio", "video"}:
        return MediaCapabilityDecision("stop", "Media signature invalid.")

    checks = items or ({"has_audio": None, "has_video": None},)
    key = "has_audio" if requested == "audio" else "has_video"

    for item in checks:
        if item.get(key) is False:
            if item.get("has_audio") is False and item.get("has_video") is False:
                return MediaCapabilityDecision("stop", "Audio and video signatures absent.")
            return MediaCapabilityDecision("stop", f"{requested.title()} signature absent.")

    if any(item.get(key) is None for item in checks):
        if any(
            item.get("has_audio") is None and item.get("has_video") is None
            for item in checks
        ):
            return MediaCapabilityDecision(
                "prompt", "Target found, type unknown."
            )
        return MediaCapabilityDecision(
            "prompt", f"{requested.title()} signature unconfirmed."
        )

    if requested == "video":
        if any(item.get("has_audio") is False for item in checks):
            return MediaCapabilityDecision("prompt", "Audio signature absent.")
        if any(item.get("has_audio") is None for item in checks):
            return MediaCapabilityDecision(
                "prompt", "Audio signature unconfirmed."
            )

    return MediaCapabilityDecision("continue")
