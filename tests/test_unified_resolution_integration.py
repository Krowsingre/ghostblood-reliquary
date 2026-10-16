from __future__ import annotations

import importlib
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from ghostblood.profiles import default_profiles
from ghostblood.source_resolver import ResolvedSource, ResolutionState


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _install_qtcore_stub() -> None:
    if "PySide6.QtCore" in sys.modules:
        return

    qtcore = types.ModuleType("PySide6.QtCore")

    class DummySignal:
        def __init__(self, *_args) -> None:
            pass

        def __get__(self, _instance, _owner):
            return self

        def emit(self, *_args) -> None:
            pass

        def connect(self, *_args) -> None:
            pass

    class DummyThread:
        def __init__(self, _parent=None) -> None:
            pass

    qtcore.QThread = DummyThread
    qtcore.Signal = DummySignal
    pyside = types.ModuleType("PySide6")
    pyside.QtCore = qtcore
    sys.modules["PySide6"] = pyside
    sys.modules["PySide6.QtCore"] = qtcore


def _downloader_module():
    _install_qtcore_stub()
    return importlib.import_module("ghostblood.downloader")


def _preview_module():
    _install_qtcore_stub()
    return importlib.import_module("ghostblood.preview_stream")


class UnifiedResolutionIntegrationTests(unittest.TestCase):
    def test_history_never_persists_temporary_resolved_url(self) -> None:
        downloader = _downloader_module()
        original = "https://page.test/watch/123"
        temporary = "https://cdn.test/master.m3u8?token=short-lived"
        request = downloader.DownloadRequest(
            url=original,
            mode="video",
            quality="Highest",
            destination=Path("downloads"),
            resolved_url=temporary,
            resolver_method="hls",
            temporary_source=True,
        )
        record = downloader.history_record(
            request,
            downloader.DownloadResult(success=True, title="Example", output_path="downloads/example.mp4"),
        )
        self.assertEqual(record["url"], original)
        self.assertNotIn("resolved_url", record)
        self.assertEqual(record["resolver_method"], "hls")
        self.assertTrue(record["temporary_source"])

    def test_preflighted_download_does_not_repeat_source_resolution(self) -> None:
        downloader = _downloader_module()

        class Store:
            def load(self):
                return default_profiles()

        request = downloader.DownloadRequest(
            url="https://page.test/watch/123",
            mode="video",
            quality="Highest",
            destination=Path("downloads"),
            preferred_profile_id="yt-dlp",
            preflight_resolved=True,
            resolved_url="https://cdn.test/master.m3u8?token=current",
            resolver_method="hls",
        )
        worker = downloader.DownloadWorker(Store(), request)
        worker._emit_progress = lambda *_args, **_kwargs: None
        worker._missing_programs = lambda _profile: []
        worker._download_with_profile = lambda _profile: downloader.DownloadResult(
            success=True, title="Example", output_path="downloads/example.mp4"
        )

        class UnexpectedResolver:
            def __init__(self, **_kwargs) -> None:
                raise AssertionError("preflighted download repeated source resolution")

        with patch.object(downloader, "SourceResolver", UnexpectedResolver):
            result = worker._route_and_download()

        self.assertTrue(result.success)
        self.assertEqual(result.profile_id, "yt-dlp")

    def test_direct_worker_resolves_once_before_download(self) -> None:
        downloader = _downloader_module()
        original = "https://page.test/watch/123"
        calls: list[tuple[str, str]] = []

        class Store:
            def load(self):
                return default_profiles()

        resolved = ResolvedSource(
            success=True,
            state=ResolutionState.DOWNLOADABLE,
            original_url=original,
            resolved_url="https://cdn.test/master.m3u8?token=current",
            method="hls",
            profile_id="yt-dlp",
            profile_name="yt-dlp",
        )

        class FakeResolver:
            def __init__(self, **_kwargs) -> None:
                pass

            def resolve(self, _profiles, url, mode):
                calls.append((url, mode))
                return resolved

        request = downloader.DownloadRequest(
            url=original,
            mode="video",
            quality="Highest",
            destination=Path("downloads"),
        )
        worker = downloader.DownloadWorker(Store(), request)
        worker._emit_progress = lambda *_args, **_kwargs: None
        worker._missing_programs = lambda _profile: []
        worker._download_with_profile = lambda _profile: downloader.DownloadResult(
            success=True, title="Example", output_path="downloads/example.mp4"
        )

        with patch.object(downloader, "SourceResolver", FakeResolver):
            result = worker._route_and_download()

        self.assertTrue(result.success)
        self.assertEqual(calls, [(original, "video")])
        self.assertTrue(worker.request.preflight_resolved)
        self.assertEqual(worker.request.preferred_profile_id, "yt-dlp")

    def test_download_worker_refreshes_expired_temporary_source_from_original_url(self) -> None:
        downloader = _downloader_module()
        original = "https://page.test/watch/123"
        old = "https://cdn.test/master.m3u8?token=old"
        new = "https://cdn.test/master.m3u8?token=new"

        class Store:
            def load(self):
                return default_profiles()

        request = downloader.DownloadRequest(
            url=original,
            mode="video",
            quality="Highest",
            destination=Path("downloads"),
            resolved_url=old,
            resolver_method="hls",
            request_headers=(("Referer", original),),
            temporary_source=True,
        )
        worker = downloader.DownloadWorker(Store(), request)
        worker._emit_progress = lambda *_args, **_kwargs: None

        refreshed = ResolvedSource(
            success=True,
            state=ResolutionState.DOWNLOADABLE,
            original_url=original,
            resolved_url=new,
            method="hls",
            profile_id="yt-dlp",
            profile_name="yt-dlp",
            request_headers=(("Referer", "https://player.test/embed/123"),),
            temporary_source=True,
        )

        class FakeResolver:
            def __init__(self, **_kwargs) -> None:
                pass

            def resolve(self, _profiles, url, mode):
                self_url = url
                self_mode = mode
                if self_url != original or self_mode != "video":
                    raise AssertionError("refresh did not use the original media URL")
                return refreshed

        with patch.object(downloader, "SourceResolver", FakeResolver):
            failure = worker._refresh_source()

        self.assertIsNone(failure)
        self.assertEqual(worker.request.url, original)
        self.assertEqual(worker.request.resolved_url, new)
        self.assertEqual(worker.request.headers["Referer"], "https://player.test/embed/123")
        self.assertEqual(worker.request.preferred_profile_id, "yt-dlp")
        self.assertTrue(worker.request.temporary_source)
        self.assertTrue(worker.request.preflight_resolved)

    def test_preview_consumes_shared_resolver_result_and_request_context(self) -> None:
        preview = _preview_module()
        original = "https://page.test/watch/123"
        manifest = "https://cdn.test/master.m3u8?token=current"

        class Store:
            def load(self):
                return default_profiles()

        resolved = ResolvedSource(
            success=True,
            state=ResolutionState.DOWNLOADABLE,
            original_url=original,
            resolved_url=manifest,
            method="hls",
            profile_id="yt-dlp",
            profile_name="yt-dlp",
            media_title="Example",
            request_headers=(("Referer", "https://player.test/embed/123"),),
            temporary_source=True,
        )

        class FakeResolver:
            def __init__(self, **_kwargs) -> None:
                pass

            def resolve(self, _profiles, url, mode):
                if url != original or mode != "video":
                    raise AssertionError("Preview did not use the unified source request")
                return resolved

        payload = {
            "title": "Example",
            "url": "https://cdn.test/selected.m3u8?token=current",
            "vcodec": "h264",
            "acodec": "aac",
            "http_headers": {"User-Agent": "preview-agent"},
        }
        resolver = preview.PreviewResolver(Store(), original, "video", "Highest")
        resolver._run_capture = lambda _args: (0, json.dumps(payload))
        with patch.object(preview, "SourceResolver", FakeResolver), patch.object(
            preview, "sandbox_which", side_effect=lambda name: name
        ):
            result = resolver._resolve()

        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.source_url, original)
        self.assertEqual(result.profile_id, "yt-dlp")
        self.assertEqual(result.inputs[0].url, payload["url"])
        self.assertEqual(result.inputs[0].headers["Referer"], "https://player.test/embed/123")
        self.assertEqual(result.inputs[0].headers["User-Agent"], "preview-agent")

    def test_window_redownload_and_preview_use_shared_resolver_services(self) -> None:
        controller = (PROJECT_ROOT / "ghostblood" / "download_controller.py").read_text(encoding="utf-8")
        self.assertIn("def _history_source_inspection_finished", controller)
        self.assertIn("home.begin_progress(\"Probing beyond the veil\")", controller)
        self.assertIn("session_store=self.site_session_store", controller)
        self.assertNotIn("Original Profile Unavailable", controller)
        self.assertIn("select_source_item(result, request.item_key)", controller)
        self.assertIn("_download_request_from_item", controller)
        self.assertIn("build_execution_plan", controller)
        self.assertIn("preflight_resolved=True", controller)
        self.assertIn("def _queue_item_source_type", controller)
        self.assertIn("item.source_type", controller)
        self.assertIn("_record_queue_failure_before_worker", controller)

    def test_preview_no_longer_runs_an_independent_profile_gauntlet(self) -> None:
        preview = (PROJECT_ROOT / "ghostblood" / "preview_stream.py").read_text(encoding="utf-8")
        self.assertIn("SourceResolver(", preview)
        self.assertIn("resolver.resolve(profiles, self.url, self.mode)", preview)
        self.assertNotIn("for profile in self.profile_store.load()", preview)
        self.assertIn("source.original_url or self.url", preview)

    def test_gallery_progress_contract_is_newline_delimited_and_byte_based(self) -> None:
        downloader = _downloader_module()
        mode = json.loads(downloader._gallery_output_mode_option())
        self.assertTrue(mode["start"].endswith("\n"))
        self.assertTrue(mode["progress"].endswith("\n"))
        self.assertTrue(mode["progress-total"].endswith("\n"))
        self.assertIn("{3}|{0}|{2}|{1}", mode["progress-total"])
        self.assertEqual(downloader._gallery_formatted_bytes("72.40M"), 72_400_000)
        self.assertEqual(downloader._gallery_formatted_bytes("1.5G"), 1_500_000_000)
        self.assertIsNone(downloader._gallery_formatted_bytes("unknown"))

    def test_gallery_status_waits_for_real_bytes_before_downloading(self) -> None:
        downloader = _downloader_module()

        class Store:
            def load(self):
                return default_profiles()

        worker = downloader.DownloadWorker(
            Store(),
            downloader.DownloadRequest(
                url="https://page.test/media",
                mode="video",
                quality="Highest",
                destination=Path("downloads"),
            ),
        )
        updates = []
        worker._emit_progress = lambda stage, **kwargs: updates.append((stage, kwargs))
        state = {"filename": "", "started": False}

        worker._parse_gallery_progress(
            downloader._GALLERY_START_PREFIX + "downloads/example.mp4",
            "Downloading video",
            state,
        )
        self.assertEqual(updates[-1][0], "Connecting to media")

        worker._parse_gallery_progress(
            downloader._GALLERY_PROGRESS_PREFIX + "25|25.00M|100.00M|5.00M",
            "Downloading video",
            state,
        )
        stage, payload = updates[-1]
        self.assertEqual(stage, "Downloading video")
        self.assertEqual(payload["percent"], 25.0)
        self.assertEqual(payload["downloaded_bytes"], 25_000_000)
        self.assertEqual(payload["total_bytes"], 100_000_000)
        self.assertEqual(payload["speed_bytes"], 5_000_000.0)

    def test_ytdlp_progress_derives_percent_from_bytes_when_template_percent_is_missing(self) -> None:
        downloader = _downloader_module()

        class Store:
            def load(self):
                return default_profiles()

        worker = downloader.DownloadWorker(
            Store(),
            downloader.DownloadRequest(
                url="https://page.test/media",
                mode="video",
                quality="Highest",
                destination=Path("downloads"),
            ),
        )
        updates = []
        worker._emit_progress = lambda stage, **kwargs: updates.append((stage, kwargs))
        state = {"title": "", "output_path": "", "download_stage": "Downloading video", "protocol": ""}
        worker._parse_ytdlp_line(
            "__GHOSTBLOOD_PROGRESS__:NA|250|1000||50|3|Example",
            state,
        )
        self.assertEqual(updates[-1][0], "Downloading video")
        self.assertEqual(updates[-1][1]["percent"], 25.0)
        self.assertEqual(updates[-1][1]["downloaded_bytes"], 250)
        self.assertEqual(updates[-1][1]["total_bytes"], 1000)



if __name__ == "__main__":
    unittest.main()
