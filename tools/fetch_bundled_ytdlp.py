"""Download the current stable yt-dlp.exe into data/bundled for the release build.

The file is verified against the SHA-256 published with the GitHub release and
a small sidecar (yt-dlp.json) records what was bundled. Run before PyInstaller.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ghostblood.profile_updates import _download_file, _yt_dlp_release  # noqa: E402


def main() -> int:
    release = _yt_dlp_release("stable")
    if not release.sha256:
        print("The yt-dlp release publishes no SHA-256; refusing to bundle it.", file=sys.stderr)
        return 1
    target = ROOT / "data" / "bundled"
    target.mkdir(parents=True, exist_ok=True)
    executable = target / "yt-dlp.exe"
    digest = _download_file(release.download_url, executable, expected_size=release.size_bytes)
    if digest.lower() != release.sha256.lower():
        executable.unlink(missing_ok=True)
        print("The downloaded yt-dlp.exe failed SHA-256 verification.", file=sys.stderr)
        return 1
    (target / "yt-dlp.json").write_text(
        json.dumps(
            {
                "handler": "yt-dlp",
                "file": "yt-dlp.exe",
                "version": release.version,
                "tag": release.tag,
                "sha256": digest.lower(),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"Bundled yt-dlp {release.version} ({executable.stat().st_size} bytes).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
