from __future__ import annotations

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
) -> AudioExtractionResult:
    """Copy the first readable audio stream from downloaded media."""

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
    output = _unique_audio_path(destination, media_file.stem, audio_extension_for_codec(codec))
    progress_callback("Extracting audio", None, output.name)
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
            "copy",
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
