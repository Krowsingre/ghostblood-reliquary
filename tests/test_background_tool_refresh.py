"""The first-install yt-dlp refresh runs after Home, in the background (plan v9 Phase 5, GB-022)."""
from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PySide6.QtCore import QCoreApplication, QObject

from PySide6.QtWidgets import QApplication
from ghostblood import launch
from ghostblood.runtime_setup import BundledRefreshWorker
from ghostblood.window import GhostbloodWindow


class _Win(QObject):
    start_background_tool_refresh = GhostbloodWindow.start_background_tool_refresh
    _background_refresh_finished = GhostbloodWindow._background_refresh_finished

    def __init__(self, root: Path, busy: bool = False, updating: bool = False) -> None:
        super().__init__()
        self.paths = SimpleNamespace(app_data=root, profiles=root / "profiles")
        self._busy, self._updating = busy, updating
        self.synced: list[set] = []
        self._background_refresh_worker = None

    def _operation_active(self) -> bool:
        return self._busy

    def _profile_update_active(self) -> bool:
        return self._updating

    def sync_ready_handlers(self, ready) -> None:
        self.synced.append(set(ready))


class BackgroundRefreshTests(unittest.TestCase):
    def setUp(self) -> None:
        QApplication.instance() or QApplication([])  # a full app, so later GUI tests still work
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_startup_no_longer_waits_for_the_network(self) -> None:
        source = Path(launch.__file__).read_text(encoding="utf-8")
        self.assertNotIn("refresh_bundled_profile(self.paths.app_data)", source)

    def test_never_starts_while_something_downloads_or_updates(self) -> None:
        with mock.patch("ghostblood.window.BundledRefreshWorker") as worker:
            self.assertFalse(_Win(self.root, busy=True).start_background_tool_refresh())
            self.assertFalse(_Win(self.root, updating=True).start_background_tool_refresh())
        worker.assert_not_called()

    def test_runs_reassesses_and_reports_once(self) -> None:
        win = _Win(self.root)
        assessment = SimpleNamespace(ready_handlers=("yt-dlp",))
        with mock.patch("ghostblood.profile_updates.refresh_bundled_profile", return_value=object()), \
                mock.patch("ghostblood.runtime_setup.assess_initial_setup", return_value=assessment), \
                mock.patch("ghostblood.runtime_tools.runtime_mutation_blocked", return_value=False):
            self.assertTrue(win.start_background_tool_refresh())
            self.assertFalse(win.start_background_tool_refresh(), "only one at a time")
            deadline = time.monotonic() + 5
            while win.synced == [] and time.monotonic() < deadline:
                QCoreApplication.processEvents()
                time.sleep(0.01)
        self.assertEqual(win.synced, [{"yt-dlp"}])
        self.assertIsNone(win._background_refresh_worker)

    def test_worker_emits_exactly_one_result_even_on_failure(self) -> None:
        results = []
        worker = BundledRefreshWorker(self.root, self.root / "p.json")
        worker.finished_result.connect(results.append)
        with mock.patch("ghostblood.profile_updates.refresh_bundled_profile", side_effect=RuntimeError("offline")), \
                mock.patch("ghostblood.runtime_setup.assess_initial_setup", side_effect=OSError("x")):
            worker.run()
        self.assertEqual(results, [None])


if __name__ == "__main__":
    unittest.main()
