"""Cancelling never blocks the GUI thread (plan v9 Phase 5, GB-020)."""
from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PySide6.QtCore import QCoreApplication

from PySide6.QtWidgets import QApplication
from ghostblood.downloader import DownloadRequest, DownloadWorker, SourceInspector


class CancelTests(unittest.TestCase):
    def setUp(self) -> None:
        QApplication.instance() or QApplication([])  # a full app, so later GUI tests still work
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.store = SimpleNamespace(path=root / "profiles" / "profiles.json")
        self.dest = root / "out"

    def worker(self) -> DownloadWorker:
        return DownloadWorker(self.store, DownloadRequest(url="https://a.test/v", mode="video",
                                                          quality="High", destination=self.dest))

    def test_three_workers_with_blocking_kills_return_at_once(self) -> None:
        kills = []
        release = threading.Event()

        def slow_kill(self_):
            kills.append(threading.current_thread().name)
            release.wait(3)

        workers = [self.worker() for _ in range(3)]
        with mock.patch.object(DownloadWorker, "_terminate_active_process_tree", slow_kill):
            started = time.monotonic()
            for w in workers:
                w.cancel()
                w.cancel()  # idempotent: no second stopper
            elapsed = time.monotonic() - started
            deadline = time.monotonic() + 2
            while len(kills) < 3 and time.monotonic() < deadline:
                time.sleep(0.01)
            release.set()
        self.assertLess(elapsed, 0.3, "cancel waited for the kill")
        self.assertEqual(len(kills), 3, "one stopper per worker")
        self.assertNotIn(threading.main_thread().name, kills)
        self.assertTrue(all(w._cancel_requested for w in workers))

    def test_inspector_cancel_does_not_wait_for_taskkill(self) -> None:
        inspector = SourceInspector(self.store, "https://a.test/v", "video")
        inspector._active_processes = {mock.Mock(pid=1)} if isinstance(getattr(inspector, "_active_processes", None), set) else [mock.Mock(pid=1)]
        release = threading.Event()
        with mock.patch.object(SourceInspector, "_terminate_process", staticmethod(lambda _p: release.wait(3))):
            started = time.monotonic()
            inspector.cancel()
            elapsed = time.monotonic() - started
            release.set()
        self.assertLess(elapsed, 0.3)
        self.assertTrue(inspector._cancel_requested)


if __name__ == "__main__":
    unittest.main()
