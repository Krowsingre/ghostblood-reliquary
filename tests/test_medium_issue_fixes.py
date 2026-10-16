from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ghostblood import downloader
from ghostblood.profiles import default_profiles
from ghostblood.source_resolver import decode_header_value, write_header_cookie_file


class Store:
    def load(self):
        return default_profiles()


def make_worker(root: Path, **kwargs) -> downloader.DownloadWorker:
    request = downloader.DownloadRequest(
        url="https://example.test/watch",
        mode=kwargs.pop("mode", "video"),
        quality="Highest",
        destination=root / "published",
        **kwargs,
    )
    return downloader.DownloadWorker(Store(), request)


class GalleryProgressSizeTests(unittest.TestCase):
    def test_uppercase_and_lowercase_k_are_accepted(self) -> None:
        self.assertEqual(downloader._gallery_formatted_bytes("32.78K"), 32780)
        self.assertEqual(downloader._gallery_formatted_bytes("32.78k"), 32780)
        self.assertEqual(downloader._gallery_formatted_bytes("72.40M"), 72400000)
        self.assertIsNone(downloader._gallery_formatted_bytes("abc"))


class HeaderDecodingTests(unittest.TestCase):
    def test_bytes_literal_header_is_decoded(self) -> None:
        self.assertEqual(decode_header_value("b'http://example.test/'"), "http://example.test/")
        self.assertEqual(decode_header_value("plain"), "plain")
        self.assertEqual(decode_header_value("b'unterminated"), "b'unterminated")


class HistoryRecoveryTests(unittest.TestCase):
    def test_corrupt_history_is_set_aside_not_erased(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            history = Path(name) / "download-history.json"
            history.write_text("{not json", encoding="utf-8")
            downloader.append_history_record(history, "completed", {"title": "x"})
            kept = list(Path(name).glob("download-history.corrupt-*.json"))
            self.assertEqual(len(kept), 1)
            self.assertEqual(kept[0].read_text(encoding="utf-8"), "{not json")
            data = json.loads(history.read_text(encoding="utf-8"))
            self.assertEqual(data["completed"], [{"title": "x"}])

    def test_missing_history_is_simply_created(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            history = Path(name) / "download-history.json"
            downloader.append_history_record(history, "failed", {"title": "y"})
            self.assertEqual(list(Path(name).glob("*.corrupt-*")), [])
            self.assertEqual(downloader.read_history(history)["failed"], [{"title": "y"}])


class FailureClassificationTests(unittest.TestCase):
    kind = downloader.DownloadFailureKind

    def test_only_ghostblood_cancel_message_is_a_cancellation(self) -> None:
        self.assertIs(
            downloader.classify_download_failure("Download cancelled by the user."),
            self.kind.CANCELLED,
        )
        self.assertIsNot(
            downloader.classify_download_failure(
                "ERROR: [site] 123: The cancelled event page is unavailable"
            ),
            self.kind.CANCELLED,
        )

    def test_tool_name_far_from_not_found_is_not_a_runtime_failure(self) -> None:
        detail = "ERROR: Video not found. Try the deno-based player or a different link."
        self.assertIsNot(downloader.classify_download_failure(detail), self.kind.RUNTIME)
        self.assertIs(
            downloader.classify_download_failure("ERROR: Postprocessing: ffmpeg not found."),
            self.kind.RUNTIME,
        )


class StagingFailureTests(unittest.TestCase):
    def test_destination_failure_still_reports_a_result(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            blocker = root / "blocker"
            blocker.write_text("a file, not a folder", encoding="utf-8")
            worker = downloader.DownloadWorker(
                Store(),
                downloader.DownloadRequest(
                    url="https://example.test/watch",
                    mode="video",
                    quality="Highest",
                    destination=blocker / "child",
                ),
            )
            results = []
            worker.finished_result.connect(results.append)
            worker.run()
            self.assertEqual(len(results), 1)
            self.assertFalse(results[0].success)


class FilenameOverrideTests(unittest.TestCase):
    def test_publish_applies_typed_name_for_any_route(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            worker = make_worker(root, filename_override="My Clip")
            worker._prepare_staging_workspace()
            staged = worker._staging_root / "gallery-file.mp4"
            staged.write_bytes(b"media")
            result = worker._publish_completed_output(
                downloader.DownloadResult(success=True, output_path=str(staged))
            )
            self.assertTrue(result.success, result.error)
            self.assertEqual(Path(result.output_path).name, "My Clip.mp4")
            self.assertTrue((root / "published" / "My Clip.mp4").is_file())
            worker._cleanup_staging_workspace()


class CookieHandlingTests(unittest.TestCase):
    HEADER = "session=SECRETVALUE; theme=dark"

    def test_cookie_header_never_reaches_ytdlp_command_line(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            worker = make_worker(
                root,
                request_headers=(("Cookie", self.HEADER), ("Referer", "https://example.test/")),
            )
            worker._prepare_staging_workspace()
            args = worker._ytdlp_request_context_args()
            self.assertNotIn("SECRETVALUE", " ".join(args))
            self.assertIn("--cookies", args)
            cookie_path = Path(args[args.index("--cookies") + 1])
            self.assertIn("SECRETVALUE", cookie_path.read_text(encoding="utf-8"))
            self.assertTrue(any(a.startswith("Referer:") for a in args))
            worker._cleanup_staging_workspace()
            self.assertFalse(cookie_path.exists())

    def test_gallery_dl_gets_a_cookie_file_not_a_header(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            stored = root / "cookies.txt"
            stored.write_text("# Netscape HTTP Cookie File\n", encoding="utf-8")
            worker = make_worker(root, cookie_file=str(stored))
            self.assertEqual(worker._gallery_cookie_args(), ["--cookies", str(stored)])

    def test_header_cookie_file_is_netscape_and_private(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            target = Path(name) / "c.txt"
            write_header_cookie_file(target, "https://example.test/x", self.HEADER)
            text = target.read_text(encoding="utf-8")
            self.assertIn("example.test", text)
            self.assertIn("session", text)
            if os.name == "posix":
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)


class LaunchFooterFontTests(unittest.TestCase):
    def test_finished_footer_keeps_the_target_font_under_the_app_stylesheet(self) -> None:
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QApplication

        from ghostblood.launch import FooterDisintegrationLabel

        app = QApplication.instance() or QApplication([])
        app.setStyleSheet('* { font-family: "Segoe UI"; font-size: 10px; }')
        try:
            label = FooterDisintegrationLabel("unseal. retrieve. preserve.")
            font = QFont("Georgia")
            font.setPixelSize(11)
            label.complete_morph("v1.2.5 alpha", font)
            sheet = label.styleSheet()
            self.assertIn("font-family: 'Georgia'", sheet)
            self.assertIn("font-size: 11px", sheet)
        finally:
            app.setStyleSheet("")


class ChecksumTests(unittest.TestCase):
    NAME = "tool.zip"
    HASH = "ab" * 32

    def test_parse_common_checksum_formats(self) -> None:
        from ghostblood.release_checksums import parse_checksum_text

        self.assertEqual(parse_checksum_text(f"{self.HASH}  {self.NAME}\n", self.NAME), self.HASH)
        self.assertEqual(parse_checksum_text(f"{self.HASH} *{self.NAME}", self.NAME), self.HASH)
        self.assertEqual(parse_checksum_text(f"SHA256 ({self.NAME}) = {self.HASH}", self.NAME), self.HASH)
        self.assertEqual(parse_checksum_text(self.HASH, self.NAME), self.HASH)
        other = f"{'cd' * 32}  other.zip\n{self.HASH}  {self.NAME}\n"
        self.assertEqual(parse_checksum_text(other, self.NAME), self.HASH)
        self.assertEqual(parse_checksum_text(f"{'cd' * 32}  other.zip\n{self.HASH}  x.zip", self.NAME), "")

    def test_release_asset_checksum_sources(self) -> None:
        from ghostblood.release_checksums import checksum_from_release_assets

        with_digest = {"assets": [{"name": self.NAME, "digest": "sha256:" + self.HASH}]}
        self.assertEqual(checksum_from_release_assets(with_digest, self.NAME), self.HASH)
        sidecar = {"assets": [
            {"name": self.NAME},
            {"name": self.NAME + ".sha256sum", "browser_download_url": "https://x/a"},
        ]}
        self.assertEqual(
            checksum_from_release_assets(sidecar, self.NAME, fetch=lambda _u: f"{self.HASH}  {self.NAME}"),
            self.HASH,
        )
        listing = {"assets": [
            {"name": self.NAME},
            {"name": "SHA2-256SUMS", "browser_download_url": "https://x/b"},
        ]}
        self.assertEqual(
            checksum_from_release_assets(listing, self.NAME, fetch=lambda _u: f"{self.HASH}  {self.NAME}"),
            self.HASH,
        )
        self.assertEqual(checksum_from_release_assets({"assets": [{"name": self.NAME}]}, self.NAME), "")

    def test_verify_rejects_mismatch_and_missing_checksum(self) -> None:
        from ghostblood.release_checksums import (
            ChecksumMismatch, ChecksumUnavailable, sha256_of_file, verify_file_sha256,
        )

        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "f.bin"
            path.write_bytes(b"payload")
            good = sha256_of_file(path)
            verify_file_sha256(path, good)
            with self.assertRaises(ChecksumMismatch):
                verify_file_sha256(path, "0" * 64)
            with self.assertRaises(ChecksumUnavailable):
                verify_file_sha256(path, "")

    def test_profile_install_is_refused_without_a_checksum(self) -> None:
        from ghostblood import profile_updates

        release = profile_updates.ProfileRelease(
            handler="gallery-dl", channel="stable", channel_label="Stable",
            version="1.0", tag="1.0", download_url="https://example.invalid/gallery-dl.exe",
        )
        called = []
        with tempfile.TemporaryDirectory() as name, patch.object(
            profile_updates, "_download_file", side_effect=lambda *a, **k: called.append(1) or ""
        ):
            result = profile_updates.install_profile_release(Path(name), release)
        self.assertFalse(result.success)
        self.assertIn("checksum", result.message.lower())
        self.assertEqual(called, [])

    def test_profile_install_is_refused_on_a_wrong_checksum(self) -> None:
        from ghostblood import profile_updates

        release = profile_updates.ProfileRelease(
            handler="yt-dlp", channel="stable", channel_label="Stable",
            version="1.0", tag="1.0", download_url="https://example.invalid/yt-dlp.exe",
            sha256="a" * 64,
        )

        def fake_download(_url, destination, **_kwargs):
            destination.write_bytes(b"x" * (70 * 1024))
            return "b" * 64

        with tempfile.TemporaryDirectory() as name, patch.object(
            profile_updates, "_download_file", side_effect=fake_download
        ):
            result = profile_updates.install_profile_release(Path(name), release)
        self.assertFalse(result.success)
        self.assertIn("SHA-256", result.message)


class ChosenVideoNoteTests(unittest.TestCase):
    def _source(self, **kwargs):
        from ghostblood.source_resolver import ResolvedSource, ResolutionState

        base = dict(
            success=True, state=ResolutionState.DOWNLOADABLE, original_url="https://x.test/p",
            resolved_url="https://cdn.test/long.mp4", media_title="Page",
        )
        base.update(kwargs)
        return ResolvedSource(**base)

    def test_names_the_chosen_video_when_a_page_has_several(self) -> None:
        from ghostblood.download_controller import chosen_video_note

        source = self._source(
            requires_target_selection=True,
            target_candidates=(
                {"url": "https://cdn.test/short.mp4", "title": "Trailer", "duration_seconds": 30},
                {"url": "https://cdn.test/long.mp4", "title": "Full Episode", "duration_seconds": 3725},
            ),
        )
        self.assertEqual(
            chosen_video_note(source),
            "2 videos on this page. Downloading Full Episode (1:02:05).",
        )

    def test_no_note_for_a_single_video(self) -> None:
        from ghostblood.download_controller import chosen_video_note

        self.assertEqual(chosen_video_note(self._source()), "")


class RecorderInterruptTests(unittest.TestCase):
    def test_hidden_console_recorders_get_ctrl_c_through_the_console(self) -> None:
        from ghostblood.console_signals import HIDDEN_CONSOLE, interrupt_recorder

        class Proc:
            pid = 4242

            def poll(self):
                return None

        sent = []
        self.assertTrue(interrupt_recorder(Proc(), HIDDEN_CONSOLE, ctrl_c=lambda pid: sent.append(pid) or True))
        self.assertEqual(sent, [4242])
        # If the console signal cannot be sent the caller must fall back to ending it.
        self.assertFalse(interrupt_recorder(Proc(), HIDDEN_CONSOLE, ctrl_c=lambda pid: False))

    @unittest.skipUnless(os.name == "posix", "POSIX signal path")
    def test_posix_recorder_stops_on_sigint_and_keeps_its_output(self) -> None:
        import subprocess
        import sys
        import time

        from ghostblood.console_signals import POSIX, interrupt_recorder

        code = (
            "import signal,sys,time\n"
            "def stop(*a):\n"
            "    print('finalized', flush=True); sys.exit(0)\n"
            "signal.signal(signal.SIGINT, stop)\n"
            "print('ready', flush=True)\n"
            "time.sleep(30)\n"
        )
        process = subprocess.Popen(
            [sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, start_new_session=True
        )
        self.assertEqual(process.stdout.readline().strip(), "ready")
        self.assertTrue(interrupt_recorder(process, POSIX))
        deadline = time.time() + 10
        while process.poll() is None and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(process.returncode, 0)
        self.assertEqual(process.stdout.read().strip(), "finalized")
        process.stdout.close()

    def test_spawn_options_on_this_platform(self) -> None:
        from ghostblood.console_signals import POSIX, recorder_spawn_options

        flags, info, mode = recorder_spawn_options(own_console=False)
        if os.name == "nt":
            self.assertNotEqual(flags & 0x10, 0)  # CREATE_NEW_CONSOLE
            self.assertIsNotNone(info)
        else:
            self.assertEqual((flags, info, mode), (0, None, POSIX))


class FfmpegChecksumTests(unittest.TestCase):
    def test_ffmpeg_install_is_refused_without_a_published_checksum(self) -> None:
        from ghostblood import runtime_setup
        from ghostblood.release_checksums import ChecksumUnavailable

        with patch.object(runtime_setup, "fetch_checksum_text", side_effect=OSError("offline")):
            with self.assertRaises(ChecksumUnavailable):
                runtime_setup._ffmpeg_checksum()
        good = "ab" * 32
        with patch.object(
            runtime_setup, "fetch_checksum_text", return_value=f"{good}  ffmpeg-release-essentials.zip"
        ):
            self.assertEqual(runtime_setup._ffmpeg_checksum(), good)


class TolerantSetupTests(unittest.TestCase):
    """H4: a failed component never blocks the app or the other components."""

    def _run(self, outcomes, ready_after, **kwargs):
        from ghostblood import runtime_setup as rs

        calls = []

        def fake_setup(app_data, profiles_file, **kw):
            key = (tuple(kw["handlers"]), tuple(kw["runtime_tools"]))
            calls.append(key)
            value = outcomes[key]
            if isinstance(value, Exception):
                raise value
            return rs.InitialSetupResult(value, "ok" if value else "no network", None, None)

        assessment = rs.InitialSetupAssessment(
            complete=False,
            ready_handlers=ready_after,
            registered_handlers=ready_after,
            missing_handlers=(),
            missing_runtime_tools=(),
        )
        with patch.object(rs, "perform_initial_setup", side_effect=fake_setup), patch.object(
            rs, "assess_initial_setup", return_value=assessment
        ):
            result = rs.perform_tolerant_setup(Path("a"), Path("b"), **kwargs)
        return result, calls

    def test_optional_failures_do_not_stop_core_or_each_other(self) -> None:
        outcomes = {
            (("yt-dlp",), ()): True,
            (("gallery-dl",), ()): False,
            ((), ("ffmpeg", "ffprobe")): RuntimeError("boom"),
            ((), ("deno",)): True,
        }
        result, calls = self._run(outcomes, ("yt-dlp",))
        self.assertEqual(len(calls), 4)
        self.assertTrue(result.core_ready)
        self.assertEqual([f.component for f in result.failures], ["gallery-dl", "ffmpeg"])
        self.assertIn("Downloads are ready", result.notice())

    def test_core_failure_is_reported_but_optional_tools_still_attempted(self) -> None:
        outcomes = {
            (("yt-dlp",), ()): False,
            (("gallery-dl",), ()): True,
            ((), ("ffmpeg", "ffprobe")): True,
            ((), ("deno",)): True,
        }
        result, calls = self._run(outcomes, ())
        self.assertEqual(len(calls), 4)
        self.assertFalse(result.core_ready)
        self.assertTrue(result.failures[0].core)
        self.assertIn("downloads are unavailable", result.notice())

    def test_retry_only_runs_named_components(self) -> None:
        outcomes = {((), ("deno",)): True}
        result, calls = self._run(outcomes, ("yt-dlp",), only=("deno",))
        self.assertEqual(calls, [((), ("deno",))])
        self.assertTrue(result.complete)

    def test_launch_worker_never_emits_failed_for_setup(self) -> None:
        source = (Path(__file__).resolve().parent.parent / "ghostblood" / "launch.py").read_text(encoding="utf-8")
        self.assertNotIn("Initial Setup failed", source)
        self.assertIn("perform_tolerant_setup", source)
        self.assertIn("setup_issues", source)

    def test_restricted_initial_setup_ignores_unrequested_components(self) -> None:
        from ghostblood import runtime_setup as rs

        before = rs.InitialSetupAssessment(
            complete=False,
            ready_handlers=("yt-dlp",),
            registered_handlers=("yt-dlp",),
            missing_handlers=("gallery-dl",),
            missing_runtime_tools=("ffmpeg", "ffprobe", "deno"),
        )
        with tempfile.TemporaryDirectory() as tmp, patch.object(
            rs, "assess_initial_setup", return_value=before
        ), patch.object(rs, "record_existing_initial_setup_state", return_value=None):
            result = rs.perform_initial_setup(
                Path(tmp), Path(tmp) / "profiles.json", handlers=("yt-dlp",), runtime_tools=()
            )
        self.assertTrue(result.success)


class CleanupTests(unittest.TestCase):
    def test_reserved_windows_names_are_avoided_everywhere(self) -> None:
        from ghostblood.execution_plan import safe_name
        from ghostblood.download_location import safe_output_component

        self.assertEqual(downloader._windows_safe_name("NUL"), "_NUL")
        self.assertEqual(downloader._windows_safe_name("con.txt"), "_con.txt")
        self.assertEqual(safe_name("COM1"), "_COM1")
        self.assertEqual(safe_output_component("LPT3"), "_LPT3")
        self.assertEqual(downloader._windows_safe_name("Normal name"), "Normal name")

    def test_queue_progress_never_exceeds_100(self) -> None:
        from ghostblood.download_queue import QueueItem, QueueRun

        run = QueueRun([QueueItem("https://a.example/x")], Path("."), "q", "Highest", "video")
        run.index = 1
        self.assertEqual(run.overall_percent(100.0), 100.0)

    def test_relative_media_urls_do_not_create_bogus_candidates(self) -> None:
        from ghostblood.source_resolver import _script_media_urls

        found = _script_media_urls('"https://cdn.host/a.mp4" "//cdn2.host/b.m3u8" "/media/c.mp4"')
        self.assertEqual(found, ["https://cdn.host/a.mp4", "//cdn2.host/b.m3u8", "/media/c.mp4"])

    def test_ffprobe_ignores_stderr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            worker = make_worker(Path(tmp))
            with patch.object(
                downloader.DownloadWorker,
                "_run_capture",
                return_value=(0, ['{"streams": []}'], ["warning: noisy"]),
            ):
                self.assertEqual(worker._run_probe_capture(["ffprobe"], 5), (0, ['{"streams": []}']))


class SpecTests(unittest.TestCase):
    def test_upx_is_disabled(self) -> None:
        spec = (Path(__file__).resolve().parent.parent / "ghostblood.spec").read_text(encoding="utf-8")
        self.assertNotIn("upx=True", spec)


if __name__ == "__main__":
    unittest.main()
