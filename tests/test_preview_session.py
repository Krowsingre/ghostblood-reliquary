"""Preview playback resources belong to one session (plan v9 Phase 5, GB-026)."""
from __future__ import annotations

import subprocess
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from ghostblood import preview_stream
from ghostblood.preview_stream import PreviewStreamProxy


def fake_ffmpeg(_self, _start=0.0):
    # Streams forever until stopped, like a live remux.
    return subprocess.Popen(
        [sys.executable, "-c", "import sys,time\nwhile True:\n sys.stdout.buffer.write(b'x'*1024); sys.stdout.flush(); time.sleep(0.01)"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )


class PreviewSessionTests(unittest.TestCase):
    def setUp(self) -> None:
        patches = [
            mock.patch.object(preview_stream, "sandbox_which", return_value="ffmpeg"),
            mock.patch.object(PreviewStreamProxy, "_launch_ffmpeg", fake_ffmpeg),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.proxy = PreviewStreamProxy(mock.Mock())
        self.url = self.proxy.start()
        self.addCleanup(self.proxy.stop)

    def read_some(self, url: str) -> bytes:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.read(4096)

    def test_a_request_without_the_session_token_is_refused(self) -> None:
        base = self.url.rsplit("/", 2)[0]
        with self.assertRaises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(base + "/preview.ts", timeout=5)
        self.assertEqual(caught.exception.code, 404)
        self.assertIn("/preview.ts", self.url)
        self.assertGreater(len(self.url.rsplit("/", 2)[1]), 16)

    def test_seeks_keep_the_process_count_bounded_and_still_play(self) -> None:
        readers = []
        for n in range(5):
            # Keep each connection open, as a player that seeks would.
            response = urllib.request.urlopen(f"{self.url}?start={n * 10}", timeout=5)
            self.assertTrue(response.read(1024))
            readers.append(response)
            time.sleep(0.1)
        time.sleep(0.5)
        with self.proxy._lock:
            running = [p for p in self.proxy._processes if p.poll() is None]
        self.assertLessEqual(len(running), preview_stream.MAX_PREVIEW_PROCESSES)
        for r in readers:
            r.close()

    def test_stop_leaves_no_process(self) -> None:
        response = urllib.request.urlopen(self.url, timeout=5)
        response.read(1024)
        with self.proxy._lock:
            processes = list(self.proxy._processes)
        self.proxy.stop()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and any(p.poll() is None for p in processes):
            time.sleep(0.05)
        response.close()
        self.assertTrue(all(p.poll() is not None for p in processes))


if __name__ == "__main__":
    unittest.main()
