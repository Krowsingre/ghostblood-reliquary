"""Cancelling a long queue is quick and cannot half-update it (plan v9 Phase 5, GB-025)."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from ghostblood.download_controller import DownloadWorkflowMixin
from ghostblood.download_queue import QueueItem, QueueRun


class _Home:
    def __init__(self) -> None:
        self.statuses: dict[int, str] = {}

    def set_queue_item_status(self, index: int, status: str) -> None:
        self.statuses[index] = status


class _Ctl:
    _cancel_unstarted_queue_items = DownloadWorkflowMixin._cancel_unstarted_queue_items
    _queue_request_without_plan = DownloadWorkflowMixin._queue_request_without_plan
    _queue_item_source_type = staticmethod(DownloadWorkflowMixin._queue_item_source_type)

    def __init__(self, root: Path, items: int, history: bool = True) -> None:
        (root / "history").mkdir()
        self.paths = SimpleNamespace(history=root / "history")
        self.home = _Home()
        self.pages = {"home": self.home}
        self.queue_run = QueueRun([QueueItem(url=f"https://a.test/{n}") for n in range(items)],
                                  root / "out", "Q", "High", "video")
        self._history = history
        self.planned = 0

    def _history_enabled(self) -> bool:
        return self._history

    def _download_request_from_item(self, *a, **k):
        self.planned += 1
        raise AssertionError("an item that never starts must not be planned")


class QueueCancelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def history(self) -> Path:
        return self.root / "history" / "download-history.json"

    def wait_for_history(self, count: int) -> list:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                data = json.loads(self.history().read_text(encoding="utf-8"))
                if len(data["cancelled"]) == count:
                    return data["cancelled"]
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(0.02)
        self.fail("history was not written")

    def test_thousand_items_cancel_quickly_without_planning(self) -> None:
        ctl = _Ctl(self.root, 1000)
        started = time.monotonic()
        ctl._cancel_unstarted_queue_items()
        elapsed = time.monotonic() - started
        self.assertEqual(ctl.planned, 0)
        self.assertEqual(len(ctl.home.statuses), 1000)
        self.assertLess(elapsed, 2.0)
        self.assertEqual(len(self.wait_for_history(1000)), 1000)

    def test_history_write_failure_leaves_the_queue_fully_cancelled(self) -> None:
        ctl = _Ctl(self.root, 5)
        with mock.patch("ghostblood.download_controller.append_history_records", side_effect=OSError("disk")):
            ctl._cancel_unstarted_queue_items()
            time.sleep(0.2)
        self.assertEqual(set(ctl.home.statuses.values()), {"Cancelled"})
        self.assertEqual(ctl.queue_run.counts["cancelled"], 5)


if __name__ == "__main__":
    unittest.main()
