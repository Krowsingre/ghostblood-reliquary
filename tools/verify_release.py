from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

APP_FOLDER_NAME = "Ghostblood Reliquary"
ALLOWED_TOP_LEVEL = {f"{APP_FOLDER_NAME}.exe", "_internal"}
FORBIDDEN_PARTS = {
    "__pycache__",
    ".git",
    ".pytest_cache",
    ".mypy_cache",
    "tests",
    "tools",
    "docs",
}
FORBIDDEN_FILENAMES = {
    "TASKS.md",
    "TEST_RESULTS.txt",
    "README.md",
    "CHANGELOG.md",
}
FORBIDDEN_SUFFIXES = {".py", ".pyc", ".pyo", ".bak", ".tmp"}
REQUIRED_ASSETS = {
    "ghostblood-home-background.png",
    "ghostblood-dark-stone.png",
    "ghostblood-red-stone.png",
    "the ghostblood reliquary - album cover.png",
    "preferences_background_parchment.png",
    "preferences_sigil_right_viewport_4x.png",
    "preferences_sigil_left_4x.png",
    "ornament_section_heading_4x.png",
    "ornament_footer_center_4x.png",
    "ornament_active_navigation_marker_4x.png",
    "sidebar_general_active_128.png",
    "sidebar_general_inactive_128.png",
    "sidebar_downloads_active_128.png",
    "sidebar_downloads_inactive_128.png",
    "sidebar_maintenance_active_128.png",
    "sidebar_maintenance_inactive_128.png",
    "media_play.png",
    "media_pause.png",
    "media_previous.png",
    "media_next.png",
    "media_volume.png",
    "media_mute.png",
    "media_mini.png",
    "media_fullscreen.png",
    "central_ornament_transparent_extracted.png",
    "loaded_bar_clean_transparent_exactderived.png",
    "loaded_bar_frame_transparent_exactderived.png",
    "flavor_0@4x.png",
    "flavor_1@4x.png",
    "flavor_2@4x.png",
    "ready@4x.png",
    "unsealing@4x.png",
    "ellipsis_3@4x.png",
    "percent_100@4x.png",
    "ghostblood_launch_background_exact.png",
    "main_title_word_transparent_extracted.png",
    "subtitle_word_transparent_extracted.png",
    "status_tagline_transparent_extracted.png",
    "progress_bar_frame_only_exactderived.png",
    "progress_bar_fill_channel_exactderived.png",
    "progress_bar_frame_complete_exactderived.png",
    "progress_bar_fill_texture_full_exactderived.png",
    "progress_bar_empty_track_exactderived.png",
    "reliquary_left_flank_exactderived.png",
    "reliquary_right_flank_clean_exactderived.png",
    "os_bar_locked_exactderived.png",
    "launch_button_clean_exactderived.png",
    "motto_line_transparent_extracted.png",
    "footer_version_text_transparent_extracted.png",
}
EXPECTED_OST_TRACKS = 13
REQUIRED_RUNTIME_FILES: set[str] = set()
FORBIDDEN_BUNDLED_RUNTIME_PARTS = {"handler_runtime", "media_tools"}
# yt-dlp is the one tool that ships with the application. Everything else is
# downloaded on request. The path is relative to the release folder.
ALLOWED_BUNDLED_PROFILE_FILES = {"_internal/data/bundled/yt-dlp.exe"}
FORBIDDEN_MEDIA_RUNTIME_FILENAMES = {
    "yt-dlp.exe",
    "gallery-dl.exe",
    "deno.exe",
    "ffmpeg.exe",
    "ffprobe.exe",
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_release(release_dir: Path) -> dict[str, object]:
    release_dir = release_dir.resolve()
    if not release_dir.is_dir():
        raise ValueError(f"Release folder does not exist: {release_dir}")

    top_level = {path.name for path in release_dir.iterdir()}
    unexpected = sorted(top_level - ALLOWED_TOP_LEVEL)
    missing = sorted(ALLOWED_TOP_LEVEL - top_level)
    if unexpected or missing:
        details = []
        if unexpected:
            details.append(f"unexpected top-level entries: {', '.join(unexpected)}")
        if missing:
            details.append(f"missing top-level entries: {', '.join(missing)}")
        raise ValueError("; ".join(details))

    files = sorted(path for path in release_dir.rglob("*") if path.is_file())
    violations: list[str] = []
    for path in files:
        relative = path.relative_to(release_dir)
        lower_parts = {part.lower() for part in relative.parts}
        if lower_parts & {part.lower() for part in FORBIDDEN_PARTS}:
            violations.append(str(relative))
            continue
        if path.name in FORBIDDEN_FILENAMES or path.suffix.lower() in FORBIDDEN_SUFFIXES:
            violations.append(str(relative))
    if violations:
        raise ValueError("development files found in release: " + ", ".join(violations))

    relative_files = {
        str(path.relative_to(release_dir)).replace("\\", "/")
        for path in files
    }
    missing_runtime = sorted(REQUIRED_RUNTIME_FILES - relative_files)
    if missing_runtime:
        raise ValueError("required runtime tools missing: " + ", ".join(missing_runtime))
    bundled_runtime = sorted(
        relative
        for relative in relative_files
        if relative not in ALLOWED_BUNDLED_PROFILE_FILES
        and (
            set(Path(relative).parts) & FORBIDDEN_BUNDLED_RUNTIME_PARTS
            or Path(relative).name.casefold()
            in {name.casefold() for name in FORBIDDEN_MEDIA_RUNTIME_FILENAMES}
        )
    )
    if bundled_runtime:
        raise ValueError(
            "media profiles/runtime tools must not be bundled with the application: "
            + ", ".join(bundled_runtime)
        )

    asset_names = {path.name for path in files}
    missing_assets = sorted(REQUIRED_ASSETS - asset_names)
    if missing_assets:
        raise ValueError("required assets missing: " + ", ".join(missing_assets))

    ost_tracks = [path for path in files if path.suffix.lower() == ".mp3"]
    if len(ost_tracks) != EXPECTED_OST_TRACKS:
        raise ValueError(
            f"expected {EXPECTED_OST_TRACKS} OST tracks, found {len(ost_tracks)}"
        )

    entries = [
        {
            "path": str(path.relative_to(release_dir)).replace("\\", "/"),
            "size": path.stat().st_size,
            "sha256": sha256(path),
        }
        for path in files
    ]
    return {
        "application": APP_FOLDER_NAME,
        "file_count": len(entries),
        "total_bytes": sum(entry["size"] for entry in entries),
        "files": entries,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify a Ghostblood Reliquary folder release.")
    parser.add_argument("release_dir", type=Path)
    parser.add_argument("--manifest", type=Path)
    args = parser.parse_args()

    try:
        manifest = verify_release(args.release_dir)
    except ValueError as exc:
        print(f"Release verification failed: {exc}")
        return 1

    manifest_path = args.manifest
    if manifest_path is None:
        release_dir = args.release_dir.resolve()
        manifest_path = release_dir.parent / f"{release_dir.name}.release-manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Release verified: {manifest['file_count']} files")
    print(f"Manifest written: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
