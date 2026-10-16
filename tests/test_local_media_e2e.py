from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    from PySide6.QtCore import QCoreApplication
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("PySide6 is required for local media end-to-end tests") from exc

from ghostblood.downloader import DownloadRequest, DownloadWorker, SourceInspector
from ghostblood.preview_stream import PreviewResolver, PreviewStreamProxy
from ghostblood.profiles import ProfileStore
from ghostblood.runtime_tools import (
    configure_sandbox_runtime,
    sandbox_profile_executable,
    sandbox_tool_executable,
)


REQUIRED_TOOLS = ("yt-dlp", "gallery-dl", "deno", "ffmpeg", "ffprobe")


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, _format: str, *_args) -> None:
        return


@unittest.skipUnless(
    all(shutil.which(tool) for tool in REQUIRED_TOOLS),
    "local media regression requires yt-dlp, gallery-dl, Deno, FFmpeg, and FFprobe as test fixtures",
)
class LocalMediaEndToEndTests(unittest.TestCase):
    def test_real_inspection_download_audio_video_and_preview(self) -> None:
        # Qt Multimedia can leave process-global FFmpeg state after GUI tests.
        # The Windows build scripts run this real tool-chain regression in its
        # own Python process, while the combined suite skips this duplicate pass.
        if QCoreApplication.instance() is not None:
            self.skipTest("local media regression runs in an isolated process")

        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            source_root = root / "source"
            source_root.mkdir()
            source = source_root / "sample.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=160x90:d=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=1",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-shortest",
                    str(source),
                ],
                check=True,
            )

            handler = partial(QuietHandler, directory=str(source_root))
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            server_thread = threading.Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            url = f"http://127.0.0.1:{server.server_port}/sample.mp4"

            proxy: PreviewStreamProxy | None = None
            try:
                app_data = root / "app-data"
                configure_sandbox_runtime(app_data)
                for handler_name in ("yt-dlp", "gallery-dl"):
                    source_program = shutil.which(handler_name)
                    assert source_program is not None
                    target_program = sandbox_profile_executable(app_data, handler_name)
                    target_program.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source_program, target_program)
                for tool_name in ("deno", "ffmpeg", "ffprobe"):
                    source_program = shutil.which(tool_name)
                    assert source_program is not None
                    target_program = sandbox_tool_executable(app_data, tool_name)
                    target_program.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source_program, target_program)

                store = ProfileStore(root / "profiles.json")
                store.ensure_handler("yt-dlp")
                store.ensure_handler("gallery-dl")
                inspection = SourceInspector(store, url, "video")._inspect()
                self.assertTrue(inspection.success, inspection.error)
                self.assertEqual(inspection.profile_id, "yt-dlp")
                self.assertEqual(inspection.checked_profiles, ("yt-dlp",))
                self.assertFalse(inspection.is_grouped)

                video = self._run_download(
                    store,
                    DownloadRequest(
                        url=url,
                        mode="video",
                        quality="Highest",
                        destination=root / "video",
                    ),
                )
                self.assertTrue(video.success, video.error)
                video_path = Path(video.output_path)
                self.assertTrue(video_path.is_file())
                self.assertEqual(self._stream_types(video_path), {"audio", "video"})

                audio = self._run_download(
                    store,
                    DownloadRequest(
                        url=url,
                        mode="audio",
                        quality="Highest",
                        destination=root / "audio",
                    ),
                )
                self.assertTrue(audio.success, audio.error)
                audio_path = Path(audio.output_path)
                self.assertTrue(audio_path.is_file())
                self.assertEqual(self._stream_types(audio_path), {"audio"})

                resolution = PreviewResolver(
                    store,
                    url,
                    "video",
                    "Highest",
                )._resolve()
                self.assertIsNotNone(resolution)
                assert resolution is not None
                self.assertEqual(resolution.profile_id, "yt-dlp")
                self.assertEqual(resolution.source_url, url)
                self.assertTrue(resolution.inputs)

                proxy = PreviewStreamProxy(resolution)
                preview_url = proxy.start()
                with urllib.request.urlopen(preview_url, timeout=15) as response:
                    preview_bytes = response.read(4096)
                    self.assertEqual(response.headers.get_content_type(), "video/mp2t")
                self.assertGreater(len(preview_bytes), 0)
            finally:
                if proxy is not None:
                    proxy.stop()
                server.shutdown()
                server.server_close()
                server_thread.join(timeout=2)

    @staticmethod
    def _run_download(store: ProfileStore, request: DownloadRequest):
        results = []
        worker = DownloadWorker(store, request)
        worker.finished_result.connect(results.append)
        worker.run()
        if not results:
            raise AssertionError("Download worker did not emit a result.")
        return results[-1]

    @staticmethod
    def _stream_types(path: Path) -> set[str]:
        completed = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type",
                "-of",
                "json",
                str(path),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            check=True,
        )
        payload = json.loads(completed.stdout)
        return {
            str(stream.get("codec_type"))
            for stream in payload.get("streams", [])
            if stream.get("codec_type")
        }


if __name__ == "__main__":
    unittest.main()
