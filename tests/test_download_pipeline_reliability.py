from __future__ import annotations

import importlib
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from ghostblood.profiles import default_profiles
from ghostblood.source_resolver import ResolutionState, SourceResolver, classify_resolution_failure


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


class DownloadPipelineReliabilityTests(unittest.TestCase):
    def test_runtime_failure_outranks_media_and_fallback_classification(self) -> None:
        downloader = _downloader_module()
        detail = "ERROR: Postprocessing: ffmpeg not found. Please install or provide the path"
        self.assertEqual(classify_resolution_failure(detail), ResolutionState.RUNTIME_FAILURE)
        self.assertEqual(
            downloader.classify_download_failure(detail),
            downloader.DownloadFailureKind.RUNTIME,
        )

    def test_source_resolver_stops_when_private_runtime_fails(self) -> None:
        calls: list[str] = []

        def run_capture(args: list[str]):
            calls.append(args[0])
            if args[0] == "yt-dlp":
                return 1, "Traceback (most recent call last): runtime crash"
            raise AssertionError("resolver continued into fallback after runtime failure")

        resolver = SourceResolver(
            run_capture=run_capture,
            which_executable=lambda name: name,
        )
        result = resolver.resolve(default_profiles(), "https://example.test/watch", "video")
        self.assertFalse(result.success)
        self.assertEqual(result.state, ResolutionState.RUNTIME_FAILURE)
        self.assertEqual(calls, ["yt-dlp"])

    def test_runtime_failure_does_not_trigger_preflight_refresh(self) -> None:
        downloader = _downloader_module()

        class Store:
            def load(self):
                return default_profiles()

        worker = downloader.DownloadWorker(
            Store(),
            downloader.DownloadRequest(
                url="https://example.test/watch",
                mode="video",
                quality="Highest",
                destination=Path("downloads"),
                preflight_resolved=True,
                preferred_profile_id="yt-dlp",
            ),
        )
        result = downloader.DownloadResult(
            success=False,
            error="Ghostblood's private Deno runtime is missing.",
        )
        self.assertFalse(worker._preflight_source_needs_refresh(result))

    def test_ytdlp_chunk_progress_is_coalesced_and_reserves_completion(self) -> None:
        downloader = _downloader_module()

        class Store:
            def load(self):
                return default_profiles()

        worker = downloader.DownloadWorker(
            Store(),
            downloader.DownloadRequest(
                url="https://example.test/watch",
                mode="video",
                quality="Highest",
                destination=Path("downloads"),
            ),
        )
        updates: list[tuple[str, dict]] = []
        worker._emit_progress = lambda stage, **kwargs: updates.append((stage, kwargs))
        state: dict = {}
        with patch.object(downloader.time, "monotonic", side_effect=[1.0, 1.02, 1.04, 1.20]):
            worker._emit_ytdlp_transfer_progress(state, "Downloading video", percent=10.0)
            worker._emit_ytdlp_transfer_progress(state, "Downloading video", percent=10.2)
            worker._emit_ytdlp_transfer_progress(state, "Downloading video", percent=10.4)
            worker._emit_ytdlp_transfer_progress(state, "Downloading video", percent=10.6)
        self.assertEqual(len(updates), 2)

        worker._emit_ytdlp_transfer_progress(state, "Downloading video", percent=100.0)
        self.assertEqual(updates[-1][1]["percent"], 99.0)

    def test_ytdlp_postprocess_stages_are_explicit(self) -> None:
        downloader = _downloader_module()
        self.assertEqual(
            downloader.DownloadWorker._ytdlp_postprocess_stage('[Merger] Merging formats into "final.mp4"'),
            "Merging video and audio",
        )
        self.assertEqual(
            downloader.DownloadWorker._ytdlp_postprocess_stage('[ExtractAudio] Destination: final.m4a'),
            "Extracting audio",
        )
        self.assertEqual(
            downloader.DownloadWorker._ytdlp_postprocess_stage('[MoveFiles] Moving file "final.mp4"'),
            "Finalizing media",
        )

    def test_output_reconciliation_uses_exact_reported_final_in_staging(self) -> None:
        downloader = _downloader_module()

        class Store:
            def load(self):
                return default_profiles()

        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            component = root / "Example.f137.mp4"
            final = root / "Example.mp4"
            component.write_bytes(b"component")
            final.write_bytes(b"final-media")
            worker = downloader.DownloadWorker(
                Store(),
                downloader.DownloadRequest(
                    url="https://example.test/watch",
                    mode="video",
                    quality="Highest",
                    destination=root / "published",
                ),
            )
            worker._staging_root = root.resolve()
            worker._reported_output_paths = [final]
            result = worker._reconcile_completed_output(
                downloader.DownloadResult(
                    success=True,
                    title="Example",
                    output_path=str(component),
                )
            )
            self.assertTrue(result.success)
            self.assertEqual(Path(result.output_path), final.resolve())

    def test_output_reconciliation_rejects_ambiguous_unreported_workspace(self) -> None:
        downloader = _downloader_module()

        class Store:
            def load(self):
                return default_profiles()

        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            (root / "one.mp4").write_bytes(b"one")
            (root / "two.mp4").write_bytes(b"two")
            worker = downloader.DownloadWorker(
                Store(),
                downloader.DownloadRequest(
                    url="https://example.test/watch",
                    mode="video",
                    quality="Highest",
                    destination=root / "published",
                ),
            )
            worker._staging_root = root.resolve()
            result = worker._reconcile_completed_output(
                downloader.DownloadResult(success=True, title="Example")
            )
            self.assertFalse(result.success)
            self.assertIn("one exact final", result.error)

    def test_output_reconciliation_fails_success_without_media_file(self) -> None:
        downloader = _downloader_module()

        class Store:
            def load(self):
                return default_profiles()

        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            (root / "metadata.json").write_text("{}", encoding="utf-8")
            worker = downloader.DownloadWorker(
                Store(),
                downloader.DownloadRequest(
                    url="https://example.test/watch",
                    mode="video",
                    quality="Highest",
                    destination=root,
                ),
            )
            worker._staging_root = root.resolve()
            result = worker._reconcile_completed_output(
                downloader.DownloadResult(success=True, title="Example")
            )
            self.assertFalse(result.success)
            self.assertEqual(result.failure_kind, downloader.DownloadFailureKind.FILESYSTEM.value)

    def test_failed_history_preserves_failure_kind(self) -> None:
        downloader = _downloader_module()
        request = downloader.DownloadRequest(
            url="https://example.test/watch",
            mode="video",
            quality="Highest",
            destination=Path("downloads"),
        )
        result = downloader.DownloadResult(
            success=False,
            error="ffmpeg not found",
            failure_kind=downloader.DownloadFailureKind.RUNTIME.value,
        )
        record = downloader.failed_history_record(request, result)
        self.assertEqual(record["failure_kind"], "runtime")


if __name__ == "__main__":
    unittest.main()

class OutputContractTests(unittest.TestCase):
    def test_media_contract_matrix(self):
        from ghostblood.output_contract import OutputContract
        audio = {"codec_type": "audio", "codec_name": "aac", "channels": 2}
        video = {"codec_type": "video", "codec_name": "h264", "width": 320, "height": 240}
        cover = dict(video, disposition={"attached_pic": 1})
        cases = [("audio", [audio], True), ("audio", [audio, cover], True),
                 ("audio", [audio, video], False), ("audio", [video], False),
                 ("video", [audio], False), ("video", [audio, cover], False),
                 ("video", [video], True), ("video", [video, audio], True),
                 ("video", [], False), ("invalid", [audio], False)]
        for mode, streams, valid in cases:
            with self.subTest(mode=mode, streams=streams):
                self.assertEqual(not OutputContract(mode, "Highest").validate_probe({"streams": streams}), valid)

    def test_probe_fails_closed(self):
        from ghostblood.output_contract import OutputContract, verify_output
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fake.mp4"
            path.write_bytes(b"not media")
            # Without ffprobe only the file's existence can be checked.
            self.assertEqual(
                verify_output(path, OutputContract("video", "Highest"), executable=None,
                              run_capture=lambda *a, **k: (0, [])),
                "",
            )
            for executable, response in [("probe", (1, [])),
                                         ("probe", (0, ["not json"])),
                                         ("probe", (0, ['{"streams": []}']))]:
                self.assertTrue(verify_output(path, OutputContract("video", "Highest"), executable=executable,
                                             run_capture=lambda *a, **k: response))

    def test_worker_verifies_in_staging_before_publication(self):
        downloader = _downloader_module()
        class Store:
            def load(self):
                return default_profiles()
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "published"
            worker = downloader.DownloadWorker(Store(), downloader.DownloadRequest(
                url="https://example.test/media", mode="audio", quality="Highest", destination=destination))
            stages = []
            worker._emit_progress = lambda stage, **kwargs: stages.append(stage)
            def routed():
                staged = worker._staging_root / "Artist" / "audio.mp3"
                staged.parent.mkdir(parents=True, exist_ok=True)
                staged.write_bytes(b"fixture")
                worker._reported_output_paths.append(staged)
                return downloader.DownloadResult(success=True, output_path=str(staged))
            worker._route_and_download = routed
            worker._run_capture = lambda *a, **k: (0, ['{"streams":[{"codec_type":"audio","codec_name":"mp3","channels":2}]}'])
            results = []
            with patch.object(downloader, "sandbox_which", return_value="ffprobe"):
                try:
                    from PySide6.QtCore import Qt
                except ImportError:
                    with patch.object(downloader.DownloadWorker, "finished_result", types.SimpleNamespace(emit=results.append)):
                        worker.run()
                else:
                    worker.finished_result.connect(results.append, Qt.ConnectionType.DirectConnection)
                    worker.run()
                    worker.finished_result.disconnect(results.append)
            self.assertTrue(results[0].success, results[0].error)
            self.assertTrue(results[0].output_verified)
            output = Path(results[0].output_path)
            self.assertEqual(output.parent, destination / "Artist")
            self.assertTrue(output.is_file())
            self.assertIn("Binding the ghostblood", stages)
            self.assertIn("Publishing output", stages)
            self.assertIn("Completed", stages)
            self.assertIsNone(worker._staging_root)

    def test_wrong_media_is_never_published(self):
        downloader = _downloader_module()
        class Store:
            def load(self):
                return default_profiles()
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "published"
            worker = downloader.DownloadWorker(Store(), downloader.DownloadRequest(
                url="https://example.test/media", mode="video", quality="Highest", destination=destination))
            def routed():
                staged = worker._staging_root / "audio.mp3"
                staged.write_bytes(b"fixture")
                return downloader.DownloadResult(success=True, output_path=str(staged))
            worker._route_and_download = routed
            worker._run_capture = lambda *a, **k: (0, ['{"streams":[{"codec_type":"audio","codec_name":"mp3","channels":2}]}'])
            results = []
            with patch.object(downloader, "sandbox_which", return_value="ffprobe"):
                try:
                    from PySide6.QtCore import Qt
                except ImportError:
                    with patch.object(downloader.DownloadWorker, "finished_result", types.SimpleNamespace(emit=results.append)):
                        worker.run()
                else:
                    worker.finished_result.connect(results.append, Qt.ConnectionType.DirectConnection)
                    worker.run()
                    worker.finished_result.disconnect(results.append)
            self.assertFalse(results[0].success)
            self.assertFalse(any(destination.rglob("*")))
            self.assertIsNone(worker._staging_root)

    def test_real_generated_media(self):
        import shutil
        import subprocess
        from ghostblood.output_contract import OutputContract, verify_output
        ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            self.skipTest("ffmpeg and ffprobe unavailable")
        def capture(args, timeout):
            result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
            return result.returncode, result.stdout.splitlines()
        with tempfile.TemporaryDirectory() as folder:
            audio = Path(folder) / "audio.wav"
            video = Path(folder) / "silent.mp4"
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440", "-t", "0.2", str(audio)], check=True, capture_output=True)
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=size=64x64:rate=10", "-t", "0.2", "-c:v", "mpeg4", str(video)], check=True, capture_output=True)
            for path, mode, expected in [(audio,"audio",True),(audio,"video",False),(video,"video",True),(video,"audio",False)]:
                with self.subTest(path=path.name, mode=mode):
                    self.assertEqual(not verify_output(path, OutputContract(mode,"Highest"), executable=ffprobe, run_capture=capture), expected)


class CapabilityWorkerGuardTests(unittest.TestCase):
    def test_known_mismatch_never_reaches_handler(self):
        downloader = _downloader_module()
        worker = downloader.DownloadWorker(None, downloader.DownloadRequest(
            "https://test.example/audio", "video", "Highest", Path("downloads"),
            preflight_resolved=True, has_audio=True, has_video=False))
        with patch.object(worker, "_download_with_profile") as handler:
            result = worker._route_and_download()
        self.assertFalse(result.success)
        handler.assert_not_called()
        self.assertIn("no video stream", result.error)

    def test_refresh_replaces_stale_capabilities(self):
        from ghostblood.source_resolver import ResolvedSource, ResolutionState
        downloader = _downloader_module()
        worker = downloader.DownloadWorker(None, downloader.DownloadRequest(
            "https://test.example/media", "video", "Highest", Path("downloads"), has_video=True))
        worker._apply_resolved_source(ResolvedSource(True, ResolutionState.DOWNLOADABLE,
            worker.request.url, has_audio=True, has_video=False,
            media_items=({"has_audio": True, "has_video": False},)))
        self.assertIs(worker.request.has_video, False)
        self.assertFalse(worker._route_and_download_once().success)

class IsolatedStagingTests(unittest.TestCase):
    def test_publication_uses_unique_destination_without_touching_existing_file(self):
        downloader = _downloader_module()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            destination = root / "published"
            destination.mkdir()
            existing = destination / "media.mp4"
            existing.write_bytes(b"existing")
            staging = root / "stage"
            staging.mkdir()
            staged = staging / "media.mp4"
            staged.write_bytes(b"verified")
            worker = downloader.DownloadWorker(None, downloader.DownloadRequest(
                "https://example.test/media", "video", "Highest", destination))
            worker._staging_root = staging.resolve()
            result = worker._publish_completed_output(downloader.DownloadResult(
                success=True, output_verified=True, output_path=str(staged)))
            self.assertTrue(result.success, result.error)
            self.assertEqual(existing.read_bytes(), b"existing")
            published = Path(result.output_path)
            self.assertEqual(published.name, "media (1).mp4")
            self.assertEqual(published.read_bytes(), b"verified")
            self.assertFalse(staged.exists())

    def test_cancel_cleanup_only_removes_private_workspace(self):
        downloader = _downloader_module()
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            destination = root / "published"
            destination.mkdir()
            existing = destination / "keep.mp4"
            existing.write_bytes(b"keep")
            staging = root / "stage"
            staging.mkdir()
            (staging / "partial.part").write_bytes(b"partial")
            worker = downloader.DownloadWorker(None, downloader.DownloadRequest(
                "https://example.test/media", "video", "Highest", destination))
            worker._staging_root = staging.resolve()
            worker._cleanup_cancelled_download()
            self.assertEqual(existing.read_bytes(), b"keep")
            self.assertFalse(staging.exists())
            self.assertIsNone(worker._staging_root)

    def test_real_ffprobe_worker_publishes_only_after_verification(self):
        import shutil
        import subprocess
        downloader = _downloader_module()
        ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            self.skipTest("ffmpeg and ffprobe unavailable")
        class Store:
            def load(self):
                return default_profiles()
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "published"
            worker = downloader.DownloadWorker(Store(), downloader.DownloadRequest(
                "https://example.test/audio", "audio", "Highest", destination))
            def routed():
                staged = worker._staging_root / "Artist" / "tone.wav"
                staged.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run([
                    ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440",
                    "-t", "0.15", str(staged)
                ], check=True, capture_output=True)
                worker._reported_output_paths.append(staged)
                return downloader.DownloadResult(success=True, output_path=str(staged))
            worker._route_and_download = routed
            results = []
            with patch.object(downloader, "sandbox_which", side_effect=lambda name: ffprobe if name == "ffprobe" else shutil.which(name)):
                try:
                    from PySide6.QtCore import Qt
                except ImportError:
                    with patch.object(downloader.DownloadWorker, "finished_result", types.SimpleNamespace(emit=results.append)):
                        worker.run()
                else:
                    worker.finished_result.connect(results.append, Qt.ConnectionType.DirectConnection)
                    worker.run()
                    worker.finished_result.disconnect(results.append)
            self.assertTrue(results[0].success, results[0].error)
            self.assertTrue(results[0].output_verified)
            output = Path(results[0].output_path)
            self.assertTrue(output.is_file())
            self.assertTrue(str(output).startswith(str(destination)))
            self.assertIsNone(worker._staging_root)

class StagingLocationTests(unittest.TestCase):
    def test_normal_worker_stages_under_ghostblood_application_temporary(self):
        downloader = _downloader_module()
        with tempfile.TemporaryDirectory() as folder:
            app_data = Path(folder) / "Ghostblood"
            profile_path = app_data / "profiles" / "profiles.json"
            profile_path.parent.mkdir(parents=True)
            store = types.SimpleNamespace(path=profile_path)
            worker = downloader.DownloadWorker(store, downloader.DownloadRequest(
                "https://example.test/media", "video", "Highest", Path(folder) / "published"))
            worker._prepare_staging_workspace()
            try:
                self.assertEqual(worker._staging_root.parent, (app_data / "temporary").resolve())
                self.assertTrue(worker._staging_root.name.startswith(".media-item-"))
            finally:
                worker._cleanup_staging_workspace()


class Pass5IntegrationTests(unittest.TestCase):
    def test_output_inspection_returns_sanitized_produced_media(self):
        from ghostblood.output_contract import OutputContract, inspect_output
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "movie.mp4"
            path.write_bytes(b"fixture")
            payload = {
                "streams": [
                    {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080},
                    {"codec_type": "audio", "codec_name": "aac", "channels": 2, "sample_rate": "48000"},
                ],
                "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "12.5", "bit_rate": "1000000", "filename": str(path)},
            }
            error, produced = inspect_output(
                path,
                OutputContract("video", "High"),
                executable="ffprobe",
                run_capture=lambda *a, **k: (0, [__import__('json').dumps(payload)]),
            )
            self.assertEqual(error, "")
            self.assertEqual(produced["media_type"], "video")
            self.assertEqual(produced["extension"], "mp4")
            self.assertEqual(produced["width"], 1920)
            self.assertEqual(produced["height"], 1080)
            self.assertEqual(produced["audio_codecs"], ["aac"])
            self.assertEqual(produced["video_codecs"], ["h264"])
            self.assertEqual(produced["size_bytes"], len(b"fixture"))
            self.assertNotIn("filename", produced)
            self.assertNotIn(str(path), repr(produced))

    def test_failed_contract_still_reports_what_was_produced(self):
        from ghostblood.output_contract import OutputContract, inspect_output
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "audio.mp3"
            path.write_bytes(b"fixture")
            payload = {"streams": [{"codec_type": "audio", "codec_name": "mp3", "channels": 2}]}
            error, produced = inspect_output(
                path,
                OutputContract("video", "Highest"),
                executable="ffprobe",
                run_capture=lambda *a, **k: (0, [__import__('json').dumps(payload)]),
            )
            self.assertIn("Video was requested", error)
            self.assertEqual(produced["media_type"], "audio")
            self.assertTrue(produced["has_audio"])
            self.assertFalse(produced["has_video"])

    def test_history_records_requested_and_produced_output(self):
        downloader = _downloader_module()
        request = downloader.DownloadRequest(
            "https://example.test/media", "video", "High", Path("downloads"), source_type="gallery_item"
        )
        result = downloader.DownloadResult(
            success=True,
            output_verified=True,
            output_path="downloads/movie.mp4",
            produced_output={
                "media_type": "video", "has_audio": True, "has_video": True,
                "extension": "mp4", "video_codecs": ["h264"], "audio_codecs": ["aac"],
                "width": 1920, "height": 1080, "size_bytes": 1234,
            },
        )
        record = downloader.history_record(request, result)
        self.assertEqual(record["requested_output"]["media_type"], "video")
        self.assertEqual(record["requested_output"]["quality"], "High")
        self.assertEqual(record["produced_output"]["media_type"], "video")
        self.assertEqual(record["produced_output"]["size_bytes"], 1234)
        self.assertEqual(record["source_type"], "gallery_item")

    def test_failed_history_keeps_produced_mismatch_evidence(self):
        downloader = _downloader_module()
        request = downloader.DownloadRequest(
            "https://example.test/media", "video", "Highest", Path("downloads")
        )
        result = downloader.DownloadResult(
            success=False,
            error="Video was requested, but the finished file has no readable video stream.",
            failure_kind=downloader.DownloadFailureKind.POSTPROCESSING.value,
            produced_output={"media_type": "audio", "has_audio": True, "has_video": False},
        )
        record = downloader.failed_history_record(request, result)
        self.assertEqual(record["requested_output"]["media_type"], "video")
        self.assertEqual(record["produced_output"]["media_type"], "audio")
        self.assertEqual(record["failure_kind"], "postprocessing")

    def test_live_stop_is_completed_not_cancelled_and_is_recorded(self):
        downloader = _downloader_module()
        request = downloader.DownloadRequest(
            "https://example.test/live", "video", "Highest", Path("downloads"), is_live=True, source_type="live"
        )
        result = downloader.DownloadResult(
            success=True,
            output_verified=True,
            output_path="downloads/live.mp4",
            live_stopped=True,
            produced_output={"media_type": "video", "has_video": True, "has_audio": True},
        )
        record = downloader.history_record(request, result)
        self.assertTrue(record["live_stopped"])
        self.assertEqual(record["source_type"], "live")
        self.assertNotIn("cancelled_at", record)

    def test_no_handler_can_emit_100_before_completed(self):
        downloader = _downloader_module()
        worker = downloader.DownloadWorker(None, downloader.DownloadRequest(
            "https://example.test/media", "video", "Highest", Path("downloads")
        ))
        updates = []
        worker.status_changed = types.SimpleNamespace(emit=lambda *_args: None)
        worker.progress_changed = types.SimpleNamespace(emit=updates.append)
        worker._emit_progress("Downloading video", percent=100.0)
        worker._emit_progress("Finalizing", percent=100.0)
        worker._emit_progress("Completed", percent=100.0)
        self.assertEqual([update.percent for update in updates], [99.0, 99.0, 100.0])

    def test_real_worker_history_contains_produced_audio_description(self):
        import shutil
        import subprocess
        downloader = _downloader_module()
        ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            self.skipTest("ffmpeg and ffprobe unavailable")

        class Store:
            def load(self):
                return default_profiles()

        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "published"
            worker = downloader.DownloadWorker(Store(), downloader.DownloadRequest(
                "https://example.test/audio", "audio", "Highest", destination
            ))

            def routed():
                staged = worker._staging_root / "tone.wav"
                subprocess.run([
                    ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440",
                    "-t", "0.1", str(staged)
                ], check=True, capture_output=True)
                worker._reported_output_paths.append(staged)
                return downloader.DownloadResult(success=True, title="Tone", output_path=str(staged))

            worker._route_and_download = routed
            results = []
            with patch.object(downloader, "sandbox_which", side_effect=lambda name: ffprobe if name == "ffprobe" else shutil.which(name)):
                try:
                    from PySide6.QtCore import Qt
                except ImportError:
                    with patch.object(downloader.DownloadWorker, "finished_result", types.SimpleNamespace(emit=results.append)):
                        worker.run()
                else:
                    worker.finished_result.connect(results.append, Qt.ConnectionType.DirectConnection)
                    worker.run()
                    worker.finished_result.disconnect(results.append)
            self.assertTrue(results[0].success, results[0].error)
            self.assertEqual(results[0].produced_output["media_type"], "audio")
            self.assertTrue(results[0].produced_output["has_audio"])
            record = downloader.history_record(worker.request, results[0])
            self.assertEqual(record["requested_output"]["media_type"], "audio")
            self.assertEqual(record["produced_output"]["media_type"], "audio")

class GalleryHandlerExecutionSafetyTests(unittest.TestCase):
    def test_handler_backed_video_does_not_choose_one_of_multiple_outputs(self):
        downloader = _downloader_module()
        profile = next(item for item in default_profiles() if item.handler == "gallery-dl")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            worker = downloader.DownloadWorker(
                None,
                downloader.DownloadRequest(
                    "https://opaque.test/post",
                    "video",
                    "Highest",
                    root / "published",
                    preferred_profile_id="gallery-dl",
                ),
            )
            worker._staging_root = root / "stage"
            worker._staging_root.mkdir()
            worker._emit_progress = lambda *_args, **_kwargs: None

            def run_process(args, **_kwargs):
                destination = Path(args[args.index("-D") + 1])
                destination.mkdir(parents=True, exist_ok=True)
                (destination / "one.mp4").write_bytes(b"one")
                (destination / "two.mp4").write_bytes(b"two")
                return 0, []

            worker._run_process = run_process
            with patch.object(downloader, "sandbox_which", return_value="gallery-dl"):
                result = worker._download_gallery_dl_standard(profile)
            self.assertTrue(result.success)
            self.assertEqual(result.output_path, "")
            reconciled = worker._reconcile_completed_output(result)
            self.assertFalse(reconciled.success)
            self.assertIn("one exact final media file", reconciled.error)

    def test_handler_backed_audio_refuses_multiple_downloaded_media_files(self):
        downloader = _downloader_module()
        profile = next(item for item in default_profiles() if item.handler == "gallery-dl")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            worker = downloader.DownloadWorker(
                None,
                downloader.DownloadRequest(
                    "https://opaque.test/post",
                    "audio",
                    "Highest",
                    root / "published",
                    preferred_profile_id="gallery-dl",
                ),
            )
            worker._staging_root = root / "stage"
            worker._staging_root.mkdir()
            worker._emit_progress = lambda *_args, **_kwargs: None

            def run_process(args, **_kwargs):
                destination = Path(args[args.index("-D") + 1])
                destination.mkdir(parents=True, exist_ok=True)
                (destination / "one.mp3").write_bytes(b"one")
                (destination / "two.mp3").write_bytes(b"two")
                return 0, []

            worker._run_process = run_process
            with patch.object(downloader, "sandbox_which", return_value="gallery-dl"):
                result = worker._download_gallery_dl_standard(profile)
            self.assertFalse(result.success)
            self.assertEqual(result.failure_kind, downloader.DownloadFailureKind.MEDIA.value)
            self.assertIn("multiple media files", result.error)
