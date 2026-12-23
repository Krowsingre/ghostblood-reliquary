from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QThread, Signal

# (key, label, importance, what it is for). "ffmpeg" covers FFmpeg and FFprobe.
TOOLS: tuple[tuple[str, str, str, str], ...] = (
    ("yt-dlp", "yt-dlp", "Required", "Downloads from most sites. Included with Ghostblood."),
    ("ffmpeg", "FFmpeg", "Recommended",
     "Merges separate video and audio, extracts audio, and checks finished files."),
    ("deno", "Deno", "Recommended", "Lets yt-dlp solve the checks some sites (YouTube) now use."),
    ("gallery-dl", "gallery-dl", "Optional", "Image galleries and sites yt-dlp does not cover."),
)


def _version_of(name: str) -> str | None:
    from .runtime_tools import _probe_version, _version_argument, sandbox_which

    found = sandbox_which(name)
    if not found:
        return None
    # The tool list is what the person opens to check: never answer from the failure cache.
    return _probe_version(Path(found), _version_argument(name), fresh=True) or "installed"


def collect_tool_status() -> list[dict]:
    """One row per tool: installed or not, its version, and what it is for."""
    rows: list[dict] = []
    for key, label, importance, purpose in TOOLS:
        if key == "ffmpeg":
            ffmpeg, ffprobe = _version_of("ffmpeg"), _version_of("ffprobe")
            installed = ffmpeg is not None and ffprobe is not None
            version = (ffmpeg or "").split(" ")[2] if ffmpeg and ffmpeg.startswith("ffmpeg version") else (ffmpeg or "")
        else:
            version = _version_of(key)
            installed = version is not None
            version = version or ""
        rows.append(
            {
                "key": key, "label": label, "importance": importance, "purpose": purpose,
                "installed": installed, "version": str(version).splitlines()[0][:40] if version else "",
            }
        )
    return rows


class ToolStatusWorker(QThread):
    completed = Signal(object)

    def run(self) -> None:
        try:
            rows = collect_tool_status()
        except Exception:
            rows = []
        self.completed.emit(rows)
