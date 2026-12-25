from __future__ import annotations

import subprocess
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .runtime_tools import sandbox_ready_which as sandbox_which


AUDIO_EXTRACTION_PROGRAMS = ("ffmpeg", "ffprobe")
_CODEC_EXTENSIONS = {
    "aac": "m4a",
    "alac": "m4a",
    "mp3": "mp3",
    "opus": "opus",
    "vorbis": "ogg",
    "flac": "flac",
    "ac3": "ac3",
    "eac3": "eac3",
}


# Settings > General > Audio Format. "original" keeps the source codec (no
# re-encode, no quality loss); the others convert when the source differs.
AUDIO_FORMATS = ("original", "mp3", "m4a", "opus")
AUDIO_FORMAT_LABELS = {
    "original": "Original",
    "mp3": "MP3",
    "m4a": "M4A (AAC)",
    "opus": "Opus",
}
DEFAULT_AUDIO_FORMAT = "original"
# format -> (ffmpeg encoder, file extension, codec name ffprobe reports)
AUDIO_FORMAT_TARGETS = {
    "mp3": ("libmp3lame", "mp3", "mp3"),
    "m4a": ("aac", "m4a", "aac"),
    "opus": ("libopus", "opus", "opus"),
}
# Download Quality -> bitrate when converting.
AUDIO_BITRATES = {
    "Highest": "256k",
    "High": "256k",
    "Medium": "192k",
    "Low": "128k",
    "Lowest": "96k",
}


def normalize_audio_format(value: object) -> str:
    text = str(value or "").strip().casefold()
    return text if text in AUDIO_FORMATS else DEFAULT_AUDIO_FORMAT


def audio_bitrate(quality: str) -> str:
    return AUDIO_BITRATES.get(str(quality or "").strip(), AUDIO_BITRATES["Highest"])


_ENCODER_CACHE: dict[str, frozenset[str]] = {}
_ENCODER_LOCK = threading.Lock()


def available_encoders(ffmpeg: str, *, run: Callable[[list[str]], str] | None = None) -> frozenset[str]:
    """Encoder names this ffmpeg build offers (asked once per ffmpeg path)."""
    with _ENCODER_LOCK:
        cached = _ENCODER_CACHE.get(ffmpeg)
    if cached is not None:
        return cached

    def default_run(args: list[str]) -> str:
        kwargs: dict = {"capture_output": True, "text": True, "timeout": 15}
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
        return subprocess.run(args, **kwargs).stdout or ""

    try:
        output = (run or default_run)([ffmpeg, "-hide_banner", "-encoders"])
    except (OSError, subprocess.SubprocessError):
        output = ""
    names = set()
    for line in output.splitlines():
        parts = line.split()
        # " A..... libmp3lame  libmp3lame MP3 (MPEG audio layer 3)"
        if len(parts) >= 2 and len(parts[0]) == 6 and parts[0][0] in "VAS":
            names.add(parts[1])
    result = frozenset(names)
    if result:
        with _ENCODER_LOCK:
            _ENCODER_CACHE[ffmpeg] = result
    return result


def audio_format_supported(target: str, encoders: frozenset[str]) -> bool:
    entry = AUDIO_FORMAT_TARGETS.get(target)
    return entry is not None and entry[0] in encoders


@dataclass(frozen=True)
class AudioExtractionResult:
    success: bool
    cancelled: bool = False
    output_path: str = ""
    error: str = ""


def audio_extension_for_codec(codec: str) -> str:
    codec = codec.strip().lower()
    return "wav" if codec.startswith("pcm_") else _CODEC_EXTENSIONS.get(codec, "mka")


def _unique_audio_path(directory: Path, stem: str, extension: str) -> Path:
    output = directory / f"{stem}.{extension}"
    counter = 1
    while output.exists():
        output = directory / f"{stem} ({counter}).{extension}"
        counter += 1
    return output


def extract_audio(
    media_file: Path,
    destination: Path,
    *,
    run_process: Callable[[list[str]], tuple[int, list[str]]],
    is_cancelled: Callable[[], bool],
    progress_callback: Callable[[str, float | None, str], None],
    tool_lookup: Callable[[str], str | None] = sandbox_which,
    target: str = DEFAULT_AUDIO_FORMAT,
    quality: str = "Highest",
) -> AudioExtractionResult:
    """Copy (or, for a chosen Audio Format, convert) the first audio stream.

    With ``target`` "original" the stream is copied into a container picked
    from its codec. Otherwise it is re-encoded to ``target`` at the bitrate for
    ``quality``, unless it already is that codec, in which case it is copied.
    """

    ffmpeg = tool_lookup("ffmpeg")
    ffprobe = tool_lookup("ffprobe")
    if ffmpeg is None or ffprobe is None:
        return AudioExtractionResult(
            success=False,
            error="Audio extraction requires Ghostblood's private ffmpeg and ffprobe runtime.",
        )

    code, lines = run_process(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_name",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_file),
        ]
    )
    if is_cancelled():
        return AudioExtractionResult(success=False, cancelled=True)

    codec = next((line.strip() for line in lines if line.strip()), "")
    if code != 0 or not codec:
        return AudioExtractionResult(
            success=False,
            error="The downloaded media does not contain a readable audio stream.",
        )

    destination.mkdir(parents=True, exist_ok=True)
    target = normalize_audio_format(target)
    encode = ["copy"]
    extension = audio_extension_for_codec(codec)
    stage = "Extracting audio"
    entry = AUDIO_FORMAT_TARGETS.get(target)
    if entry is not None:
        encoder, extension, target_codec = entry
        if codec.strip().lower() != target_codec:
            encode = [encoder, "-b:a", audio_bitrate(quality)]
            stage = "Converting audio"
        if target == "mp3":
            encode += ["-id3v2_version", "3"]  # older players read ID3v2.3
    output = _unique_audio_path(destination, media_file.stem, extension)
    progress_callback(stage, None, output.name)
    code, lines = run_process(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(media_file),
            "-map",
            "0:a:0",
            "-map_metadata",
            "0",
            "-vn",
            "-c:a",
            *encode,
            str(output),
        ]
    )
    if is_cancelled() or code != 0:
        try:
            output.unlink(missing_ok=True)
        except OSError:
            pass
        if is_cancelled():
            return AudioExtractionResult(success=False, cancelled=True)
        error = next((line for line in reversed(lines) if line.strip()), "Audio extraction failed")
        return AudioExtractionResult(success=False, error=error)

    progress_callback("Finalizing", 100.0, output.name)
    return AudioExtractionResult(success=True, output_path=str(output))
