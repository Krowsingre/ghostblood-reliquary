"""Mandatory output checks shared by every download handler."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .media_capabilities import is_still_image, is_attached_picture


@dataclass(frozen=True)
class OutputContract:
    mode: str
    quality: str
    quality_policy: str = "preference"
    container_policy: str = "source-dependent"

    def validate_probe(self, payload: object) -> str:
        if self.mode not in {"audio", "video"}:
            return "The requested output mode is invalid."
        if not isinstance(payload, dict) or not isinstance(payload.get("streams"), list):
            return "Media inspection did not return stream information."
        streams = [s for s in payload["streams"] if isinstance(s, dict)]

        def readable(stream: dict) -> bool:
            return str(stream.get("codec_name") or "").lower() not in {"", "unknown", "none"}

        audio = any(
            s.get("codec_type") == "audio"
            and readable(s)
            and int(s.get("channels") or 0) > 0
            for s in streams
        )
        video = not is_still_image(payload) and any(
            s.get("codec_type") == "video"
            and readable(s)
            and int(s.get("width") or 0) > 0
            and int(s.get("height") or 0) > 0
            and not is_attached_picture(s)
            for s in streams
        )
        if self.mode == "video" and not video:
            return "Video was requested, but the finished file has no readable video stream."
        if self.mode == "audio" and not audio:
            return "Audio was requested, but the finished file has no readable audio stream."
        has_video = any(
            s.get("codec_type") == "video" and not is_attached_picture(s)
            for s in streams
        )
        if self.mode == "audio" and has_video:
            return "Audio was requested, but the finished file still contains video."
        return ""


def _clean_float(value: object) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number < 0:
        return None
    return round(number, 3)


def _clean_int(value: object) -> int | None:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _codec_list(streams: list[dict[str, Any]], kind: str) -> list[str]:
    values: list[str] = []
    for stream in streams:
        if stream.get("codec_type") != kind:
            continue
        if kind == "video" and is_attached_picture(stream):
            continue
        codec = str(stream.get("codec_name") or "").strip().lower()
        if codec and codec not in {"none", "unknown"} and codec not in values:
            values.append(codec)
    return values


def produced_media_summary(payload: object, path: Path | None = None) -> dict[str, object]:
    """Return a small path-free description of the media ffprobe actually saw."""
    if not isinstance(payload, dict):
        return {}
    raw_streams = payload.get("streams")
    streams = [stream for stream in raw_streams if isinstance(stream, dict)] if isinstance(raw_streams, list) else []
    still_image = is_still_image(payload)
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    video_streams = [
        stream for stream in streams
        if stream.get("codec_type") == "video"
        and not is_attached_picture(stream)
        and not still_image
    ]
    format_data = payload.get("format") if isinstance(payload.get("format"), dict) else {}
    video_widths = [_clean_int(stream.get("width")) for stream in video_streams]
    video_heights = [_clean_int(stream.get("height")) for stream in video_streams]
    audio_channels = [_clean_int(stream.get("channels")) for stream in audio_streams]
    sample_rates = [_clean_int(stream.get("sample_rate")) for stream in audio_streams]
    size_bytes: int | None = None
    extension = ""
    if path is not None:
        extension = path.suffix.lower().lstrip(".")
        try:
            size_bytes = path.stat().st_size if path.is_file() else None
        except OSError:
            size_bytes = None
    has_audio = bool(audio_streams)
    has_video = bool(video_streams)
    media_type = "video" if has_video else ("audio" if has_audio else "unknown")
    summary: dict[str, object] = {
        "media_type": media_type,
        "has_audio": has_audio,
        "has_video": has_video,
        "audio_codecs": _codec_list(streams, "audio"),
        "video_codecs": _codec_list(streams, "video") if not still_image else [],
    }
    container = str(format_data.get("format_name") or "").strip().lower()
    if container:
        summary["container"] = container
    if extension:
        summary["extension"] = extension
    width = max((value for value in video_widths if value), default=None)
    height = max((value for value in video_heights if value), default=None)
    channels = max((value for value in audio_channels if value), default=None)
    sample_rate = max((value for value in sample_rates if value), default=None)
    duration = _clean_float(format_data.get("duration"))
    bit_rate = _clean_int(format_data.get("bit_rate"))
    if width is not None:
        summary["width"] = width
    if height is not None:
        summary["height"] = height
    if channels is not None:
        summary["channels"] = channels
    if sample_rate is not None:
        summary["sample_rate"] = sample_rate
    if duration is not None:
        summary["duration_seconds"] = duration
    if bit_rate is not None:
        summary["bit_rate"] = bit_rate
    if size_bytes is not None:
        summary["size_bytes"] = size_bytes
    return summary


def inspect_output(
    path: Path,
    contract: OutputContract,
    *,
    executable: str | None,
    run_capture,
) -> tuple[str, dict[str, object]]:
    """Probe once, returning both the contract error and sanitized produced-media facts."""
    try:
        if not path.is_file() or path.stat().st_size <= 0:
            return "The finished media file is missing or empty.", {}
        if not executable:
            return "Output verification requires Ghostblood's private ffprobe runtime.", {}
        code, lines = run_capture(
            [
                executable,
                "-v",
                "error",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(path.resolve()),
            ],
            timeout=90,
        )
        if code != 0:
            return "The finished file could not be inspected as readable media.", {}
        text = lines if isinstance(lines, str) else "\n".join(lines)
        payload = json.loads(text)
        produced = produced_media_summary(payload, path)
        return contract.validate_probe(payload), produced
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        return f"Output verification could not complete: {exc}", {}


def verify_output(path: Path, contract: OutputContract, *, executable: str | None, run_capture) -> str:
    """Backward-compatible error-only verification API."""
    error, _produced = inspect_output(
        path,
        contract,
        executable=executable,
        run_capture=run_capture,
    )
    return error
