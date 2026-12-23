"""Quitting stops tool downloads at once (plan v9 Phase 5, GB-021)."""
from __future__ import annotations

import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ghostblood import profile_updates, runtime_setup, tool_downloads


class _Slow(BaseHTTPRequestHandler):
    requests = 0

    def do_GET(self):  # noqa: N802
        type(self).requests += 1
        self.send_response(200)
        self.send_header("Content-Length", str(50 * 1024 * 1024))
        self.end_headers()
        try:
            for _ in range(500):
                self.wfile.write(b"x" * 100_000)
                time.sleep(0.01)
        except OSError:
            pass

    def log_message(self, *_a):
        pass


class ToolDownloadQuitTests(unittest.TestCase):
    def setUp(self) -> None:
        tool_downloads.reset()
        self.addCleanup(tool_downloads.reset)
        _Slow.requests = 0
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Slow)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/tool.zip"
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def _stop_soon(self) -> None:
        threading.Timer(0.3, tool_downloads.request_cancel).start()

    def test_setup_download_stops_without_retrying(self) -> None:
        target = Path(self.tmp.name) / "a.zip"
        self._stop_soon()
        started = time.monotonic()
        with self.assertRaises(tool_downloads.DownloadCancelled):
            runtime_setup._download(self.url, target, expected_size=0, callback=None, attempts=3)
        self.assertLess(time.monotonic() - started, 3.0)
        self.assertFalse(target.exists())
        self.assertEqual(_Slow.requests, 1, "a stop is not retried")

    def test_update_download_stops_without_retrying(self) -> None:
        target = Path(self.tmp.name) / "b.zip"
        self._stop_soon()
        started = time.monotonic()
        with self.assertRaises(tool_downloads.DownloadCancelled):
            profile_updates._download_file(self.url, target, attempts=3)
        self.assertLess(time.monotonic() - started, 3.0)
        self.assertFalse(target.exists())
        self.assertEqual(_Slow.requests, 1)

    def test_close_asks_instead_of_ignoring(self) -> None:
        source = (Path(runtime_setup.__file__).parent / "window.py").read_text(encoding="utf-8")
        self.assertIn("Stop the tools update and quit?", source)
        self.assertIn("tool_downloads.request_cancel()", source)


if __name__ == "__main__":
    unittest.main()
