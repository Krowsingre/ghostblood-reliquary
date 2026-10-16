from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

try:
    from ghostblood import profile_updates
except ModuleNotFoundError as exc:
    if exc.name and exc.name.startswith("PySide6"):
        raise unittest.SkipTest("PySide6 is required for profile update worker tests") from exc
    raise


class ProfileUpdateTests(unittest.TestCase):
    def test_channel_contract_distinguishes_each_profile(self) -> None:
        self.assertEqual(
            profile_updates.PROFILE_CHANNELS["yt-dlp"],
            ("stable", "nightly", "master"),
        )
        self.assertEqual(
            profile_updates.PROFILE_CHANNELS["gallery-dl"],
            ("stable", "dev"),
        )
        self.assertEqual(
            profile_updates.channel_label("gallery-dl", "dev"),
            "Dev / Nightly",
        )

    def test_yt_dlp_release_uses_requested_channel_asset(self) -> None:
        payload = {
            "tag_name": "2026.08.22.123456",
            "assets": [
                {
                    "name": "yt-dlp.exe",
                    "browser_download_url": "https://example.invalid/yt-dlp.exe",
                    "digest": "sha256:" + "a" * 64,
                    "size": 7340032,
                }
            ],
        }
        with patch.object(profile_updates, "_fetch_json", return_value=payload):
            release = profile_updates.latest_profile_release("yt-dlp", "nightly")
        self.assertEqual(release.channel, "nightly")
        self.assertEqual(release.version, "2026.08.22.123456")
        self.assertEqual(release.download_url, "https://example.invalid/yt-dlp.exe")
        self.assertEqual(release.sha256, "a" * 64)
        self.assertEqual(release.size_bytes, 7340032)


    def test_progress_percent_uses_real_overall_bytes(self) -> None:
        progress = profile_updates.ProfileInstallProgress(
            handler="yt-dlp",
            channel="stable",
            channel_label="Stable",
            stage="downloading",
            downloaded_bytes=25,
            total_bytes=100,
            overall_downloaded_bytes=125,
            overall_total_bytes=500,
        )
        self.assertEqual(progress.percent, 25.0)



    def test_profile_download_retries_after_truncated_known_size_transfer(self) -> None:
        class Response:
            def __init__(self, payload: bytes) -> None:
                self.payload = io.BytesIO(payload)
                self.headers = {"Content-Length": "5"}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def read(self, size: int = -1) -> bytes:
                return self.payload.read(size)

        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "profile.exe"
            with patch.object(
                profile_updates.urllib.request,
                "urlopen",
                side_effect=[Response(b"abc"), Response(b"abcde")],
            ) as urlopen, patch.object(profile_updates.time, "sleep"):
                digest = profile_updates._download_file(
                    "https://example.invalid/profile.exe",
                    destination,
                    expected_size=5,
                    attempts=2,
                )
            self.assertEqual(urlopen.call_count, 2)
            self.assertEqual(destination.read_bytes(), b"abcde")
            self.assertEqual(len(digest), 64)

    def test_invalid_sandbox_executable_is_reported_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            app_data = Path(temporary)
            fake = profile_updates.profile_executable_path(app_data, "yt-dlp")
            fake.parent.mkdir(parents=True, exist_ok=True)
            fake.write_bytes(b"broken")
            with patch.object(profile_updates, "probe_profile_executable", return_value=""):
                state = profile_updates.installed_profile_state(app_data, "yt-dlp")
            self.assertEqual(state.channel, "unavailable")
            self.assertEqual(state.source, "invalid-sandbox")
            self.assertEqual(state.version, "unknown")

    def test_storage_failure_stops_before_profile_download(self) -> None:
        release = profile_updates.ProfileRelease(
            handler="yt-dlp",
            channel="stable",
            channel_label="Stable",
            version="2026.08.19",
            tag="2026.08.19",
            download_url="https://example.invalid/yt-dlp.exe",
        )
        with tempfile.TemporaryDirectory() as temporary, patch.object(
            profile_updates, "sandbox_storage_error", return_value="runtime is read only"
        ), patch.object(profile_updates, "_download_file") as download:
            result = profile_updates.install_profile_release(Path(temporary), release)
        self.assertFalse(result.success)
        self.assertIn("read only", result.message)
        download.assert_not_called()

    def test_install_stages_verifies_and_records_selected_channel(self) -> None:
        release = profile_updates.ProfileRelease(
            handler="yt-dlp",
            channel="nightly",
            channel_label="Nightly",
            version="2026.08.22.123456",
            tag="2026.08.22.123456",
            download_url="https://example.invalid/yt-dlp.exe",
            sha256="a" * 64,
        )

        def fake_download(_url: str, destination: Path, **_kwargs) -> str:
            destination.write_bytes(b"x" * (70 * 1024))
            return "a" * 64

        with tempfile.TemporaryDirectory() as temporary:
            app_data = Path(temporary)
            with patch.object(profile_updates, "_download_file", side_effect=fake_download), patch.object(
                profile_updates, "probe_profile_executable", return_value="2026.08.22.123456"
            ):
                result = profile_updates.install_profile_release(app_data, release)

            self.assertTrue(result.success)
            executable = profile_updates.profile_executable_path(app_data, "yt-dlp")
            self.assertTrue(executable.exists())
            metadata = json.loads(
                profile_updates.profile_metadata_path(app_data, "yt-dlp").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(metadata["channel"], "nightly")
            self.assertEqual(metadata["release_tag"], "2026.08.22.123456")

    def test_failed_activation_restores_previous_profile(self) -> None:
        release = profile_updates.ProfileRelease(
            handler="gallery-dl",
            channel="dev",
            channel_label="Dev / Nightly",
            version="2026.08.23",
            tag="2026.08.23",
            download_url="https://example.invalid/gallery-dl.exe",
            sha256="b" * 64,
        )

        def fake_download(_url: str, destination: Path, **_kwargs) -> str:
            destination.write_bytes(b"n" * (70 * 1024))
            return "b" * 64

        with tempfile.TemporaryDirectory() as temporary:
            app_data = Path(temporary)
            executable = profile_updates.profile_executable_path(app_data, "gallery-dl")
            executable.parent.mkdir(parents=True, exist_ok=True)
            executable.write_bytes(b"previous-profile")
            with patch.object(profile_updates, "_download_file", side_effect=fake_download), patch.object(
                profile_updates,
                "probe_profile_executable",
                side_effect=("1.33.0-dev", ""),
            ):
                result = profile_updates.install_profile_release(app_data, release)

            self.assertFalse(result.success)
            self.assertEqual(executable.read_bytes(), b"previous-profile")


if __name__ == "__main__":
    unittest.main()
