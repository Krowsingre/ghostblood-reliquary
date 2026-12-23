from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QObject, QSettings, Signal
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("PySide6 is required for parallel download tests") from exc

from ghostblood.download_queue import QueueItem, QueueRun
from ghostblood.downloader import DownloadRequest, DownloadResult, DownloadWorker, ProgressUpdate
from ghostblood.parallel_queue import ParallelPlan, looks_throttled, partial_key
from ghostblood.paths import AppPaths
from ghostblood.window import GhostbloodWindow

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def item(url: str, **kw) -> QueueItem:
    return QueueItem(url=url, title=url.rsplit("/", 1)[-1], **kw)


class ParallelPlanTests(unittest.TestCase):
    def test_limit_and_per_host_rules(self) -> None:
        items = [item("https://files.test/a"), item("https://files.test/b"),
                 item("https://other.test/c"), item("https://www.youtube.com/watch?v=1"),
                 item("https://www.youtube.com/watch?v=2")]
        plan = ParallelPlan(items, 3)
        first = plan.pick_next(); plan.mark_started(first)
        self.assertEqual(first, 0)
        second = plan.pick_next(); plan.mark_started(second)
        # files.test is a file host: only one at a time, so the next host starts.
        self.assertEqual(second, 2)
        third = plan.pick_next(); plan.mark_started(third)
        self.assertEqual(third, 3)
        self.assertIsNone(plan.pick_next())  # the limit of 3 is reached
        plan.mark_finished(0)
        items[0].set_status("completed")
        self.assertEqual(plan.pick_next(), 1)

    def test_recognised_platform_has_no_per_host_limit_until_throttled(self) -> None:
        items = [item(f"https://www.youtube.com/watch?v={n}") for n in range(3)]
        plan = ParallelPlan(items, 3)
        for _ in range(3):
            index = plan.pick_next(); plan.mark_started(index)
        self.assertEqual(len(plan.running), 3)
        items2 = [item(f"https://www.youtube.com/watch?v={n}") for n in range(3)]
        plan2 = ParallelPlan(items2, 3)
        plan2.throttle("youtube.com")
        index = plan2.pick_next(); plan2.mark_started(index)
        self.assertIsNone(plan2.pick_next())

    def test_live_recording_runs_alone(self) -> None:
        items = [item("https://a.test/x"), item("https://b.test/live", is_live=True), item("https://c.test/y")]
        plan = ParallelPlan(items, 3)
        index = plan.pick_next(); plan.mark_started(index)
        self.assertEqual(index, 0)
        self.assertEqual(plan.pick_next(), 2)  # the live item waits for an empty queue
        plan.mark_started(2)
        plan.mark_finished(0); plan.mark_finished(2)
        items[0].set_status("completed"); items[2].set_status("completed")
        live = plan.pick_next(); plan.mark_started(live)
        self.assertEqual(live, 1)
        self.assertIsNone(plan.pick_next())

    def test_returned_item_goes_behind_the_others(self) -> None:
        items = [item("https://a.test/1"), item("https://b.test/2"), item("https://c.test/3")]
        plan = ParallelPlan(items, 1)
        first = plan.pick_next(); plan.mark_started(first)
        plan.return_to_queue(first)
        self.assertEqual(plan.pick_next(), 1)

    def test_throttle_markers_and_partial_key(self) -> None:
        self.assertTrue(looks_throttled("HTTP Error 429: Too Many Requests"))
        self.assertFalse(looks_throttled("File not found"))
        a, b = item("https://a.test/1"), item("https://a.test/1")
        self.assertEqual(partial_key("q", 0, a, "video", "High"), partial_key("q", 0, b, "video", "High"))
        self.assertNotEqual(partial_key("q", 0, a, "video", "High"), partial_key("q", 1, a, "video", "High"))


class StablePartialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def worker(self, root: Path, key: str = "abc123") -> DownloadWorker:
        store = SimpleNamespace(path=root / "profiles" / "profiles.json")
        request = DownloadRequest(
            url="https://a.test/v", mode="video", quality="High", destination=root / "out", partial_key=key
        )
        return DownloadWorker(store, request)

    def test_returned_item_keeps_and_reuses_its_partial_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "profiles").mkdir()
            first = self.worker(root)
            first._prepare_staging_workspace()
            self.assertFalse(first._resumed)
            folder = first._staging_root
            (folder / "clip.mp4.part").write_bytes(b"x" * 100)
            first._cleanup_staging_workspace(keep_partial=True)
            self.assertTrue((folder / "clip.mp4.part").exists())
            second = self.worker(root)
            second._prepare_staging_workspace()
            self.assertEqual(second._staging_root, folder)
            self.assertTrue(second._resumed)
            second._cleanup_staging_workspace()  # a normal finish or Remove deletes it
            self.assertFalse(folder.exists())

    def test_without_a_key_every_run_gets_a_fresh_folder(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "profiles").mkdir()
            a, b = self.worker(root, key=""), self.worker(root, key="")
            a._prepare_staging_workspace(); b._prepare_staging_workspace()
            self.assertNotEqual(a._staging_root, b._staging_root)
            a._cleanup_staging_workspace(); b._cleanup_staging_workspace()

    def test_refused_resume_restarts_from_zero_without_an_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "profiles").mkdir()
            seed = self.worker(root)
            seed._prepare_staging_workspace()
            (seed._staging_root / "clip.mp4.part").write_bytes(b"x" * 10)
            seed._cleanup_staging_workspace(keep_partial=True)

            worker = self.worker(root)
            calls: list[bool] = []
            results: list[DownloadResult] = []
            failure = DownloadResult(success=False, error="HTTP Error 416: Range Not Satisfiable")
            cancelled_later = DownloadResult(success=False, error="stop")

            def fake_route():
                calls.append(worker._resumed)
                if len(calls) == 1:
                    assert (worker._staging_root / "clip.mp4.part").exists()
                    return failure
                assert not (worker._staging_root / "clip.mp4.part").exists()
                return cancelled_later

            worker._route_and_download = fake_route  # type: ignore[method-assign]
            worker.finished_result.connect(results.append)
            worker.run()
            self.assertEqual(calls, [True, False])
            self.assertEqual(results[0].error, "stop")


class FakeWorker(QObject):
    status_changed = Signal(str)
    progress_changed = Signal(object)
    finished_result = Signal(object)
    finished = Signal()
    instances: list["FakeWorker"] = []

    def __init__(self, store, request, parent=None, **_kw) -> None:
        super().__init__(parent)
        self.request = request
        self.started = False
        self.cancelled_with: list[bool] = []
        FakeWorker.instances.append(self)

    def start(self) -> None:
        self.started = True

    def isRunning(self) -> bool:
        return self.started

    def cancel(self, keep_partial: bool = False) -> None:
        self.cancelled_with.append(keep_partial)

    def stop_process_for_shutdown(self) -> None:
        pass


class ParallelControllerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        FakeWorker.instances = []
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        for name in ("settings", "history", "profiles", "temporary", "logs", "site-sessions"):
            (root / name).mkdir(parents=True, exist_ok=True)
        (root / "history" / "download-history.json").write_text(
            json.dumps({"completed": [], "cancelled": [], "failed": []}), encoding="utf-8"
        )
        self.paths = AppPaths(
            app_data=root, settings=root / "settings", history=root / "history",
            profiles=root / "profiles", temporary=root / "temporary", logs=root / "logs",
            site_sessions=root / "site-sessions", runtime=root / "runtime",
            runtime_profiles=root / "runtime" / "profiles", runtime_tools=root / "runtime" / "tools",
            packaged_data=PROJECT_ROOT / "data", packaged_ost=PROJECT_ROOT / "data" / "ost",
        )
        self.settings = QSettings(str(root / "settings" / "ghostblood.ini"), QSettings.Format.IniFormat)
        self.settings.setValue("downloads/parallel_count", 2)
        self.settings.sync()
        self.window = GhostbloodWindow(self.paths, self.settings)
        self.window.show()
        self.app.processEvents()

    def tearDown(self) -> None:
        self.window._parallel_workers.clear()
        self.window.queue_run = None
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.temporary.cleanup()

    def spin(self, count: int = 30) -> None:
        for _ in range(count):
            self.app.processEvents()
            QTest.qWait(15)

    def start_run(self, urls: list[str]):
        window = self.window
        dest = Path(self.temporary.name) / "out"
        dest.mkdir()
        window.queue_run = QueueRun(
            items=[item(u) for u in urls], destination=dest, name="Test queue", quality="High", media_mode="video"
        )

        def fake_request(queue_item, **kw):
            return DownloadRequest(
                url=queue_item.url, mode=kw["mode"], quality=kw["quality"], destination=kw["destination"],
                queue_name=kw["queue_name"], queue_index=kw["queue_index"], queue_total=kw["queue_total"],
            )

        self.patches = [
            patch("ghostblood.download_controller.DownloadWorker", FakeWorker),
            patch.object(window, "_download_request_from_item", side_effect=fake_request),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        window._set_download_controls(False)
        window._start_parallel_run()
        self.spin()
        return window

    def done(self, name: str) -> str:
        path = Path(self.temporary.name) / "out" / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"x")
        return str(path)

    def finish(self, worker: FakeWorker, **kw) -> None:
        worker.finished_result.emit(DownloadResult(**kw))
        self.spin(10)

    def test_two_items_download_at_once_and_rows_show_in_the_card(self) -> None:
        window = self.start_run(["https://a.test/1", "https://b.test/2", "https://c.test/3"])
        home = window.pages["home"]
        self.assertEqual(len(FakeWorker.instances), 2)
        self.assertTrue(home.parallel_active())
        FakeWorker.instances[0].progress_changed.emit(ProgressUpdate(stage="Downloading", percent=40.0, speed_bytes=2_000_000))
        self.spin(25)
        self.assertEqual(home.parallel_card.row_count(), 2)
        self.assertIn("40%", home.parallel_card.row_details[0].text())
        # Finishing one starts the next waiting item.
        self.finish(FakeWorker.instances[0], success=True, output_path=self.done("x.mp4"), output_verified=True)
        self.assertEqual(len(FakeWorker.instances), 3)
        self.assertEqual(window.queue_run.counts["completed"], 1)

    def test_return_to_queue_keeps_the_partial_and_runs_the_item_again_later(self) -> None:
        window = self.start_run(["https://a.test/1", "https://b.test/2", "https://c.test/3"])
        first = FakeWorker.instances[0]
        window._parallel_row_action(0, "return")
        self.assertEqual(first.cancelled_with, [True])
        self.finish(first, success=False, cancelled=True, error="Download cancelled by the user.")
        run = window.queue_run
        self.assertEqual(run.items[0].status, "downloading" if len(FakeWorker.instances) > 3 else "waiting")
        self.assertEqual(run.counts["cancelled"], 0)
        # The third item took the free slot first; the returned one waits behind it.
        self.assertEqual(FakeWorker.instances[2].request.url, "https://c.test/3")
        self.finish(FakeWorker.instances[1], success=True, output_path=self.done("b.mp4"), output_verified=True)
        self.assertEqual(FakeWorker.instances[3].request.url, "https://a.test/1")

    def test_remove_deletes_the_partial_and_counts_as_cancelled(self) -> None:
        window = self.start_run(["https://a.test/1", "https://b.test/2"])
        first = FakeWorker.instances[0]
        window._parallel_row_action(0, "remove")
        self.assertEqual(first.cancelled_with, [False])
        self.finish(first, success=False, cancelled=True, error="Download cancelled by the user.")
        self.assertEqual(window.queue_run.counts["cancelled"], 1)
        self.assertEqual(window.queue_run.items[0].status, "cancelled")

    def test_cancel_all_stops_every_worker_and_ends_the_run(self) -> None:
        window = self.start_run(["https://a.test/1", "https://b.test/2", "https://c.test/3"])
        window._parallel_cancel_all()
        for worker in FakeWorker.instances:
            self.assertEqual(worker.cancelled_with, [False])
        for worker in list(FakeWorker.instances):
            self.finish(worker, success=False, cancelled=True, error="Download cancelled by the user.")
        self.spin(40)
        self.assertIsNone(window.queue_run)
        self.assertIsNone(window._parallel_plan)
        self.assertFalse(window.pages["home"].parallel_active())

    def test_a_rate_limited_host_drops_to_one_at_a_time(self) -> None:
        window = self.start_run(["https://www.youtube.com/watch?v=1", "https://www.youtube.com/watch?v=2",
                                 "https://www.youtube.com/watch?v=3"])
        self.assertEqual(len(FakeWorker.instances), 2)  # a platform: no per-host limit
        self.finish(FakeWorker.instances[0], success=False, error="HTTP Error 429: Too Many Requests")
        self.assertIn("youtube.com", window._parallel_plan.throttled_hosts)
        self.assertEqual(len(FakeWorker.instances), 2)  # one still running, so the next waits
        self.finish(FakeWorker.instances[1], success=True, output_path=self.done("2.mp4"), output_verified=True)
        self.assertEqual(len(FakeWorker.instances), 3)

    def test_all_done_shows_the_completion_flow(self) -> None:
        window = self.start_run(["https://a.test/1", "https://b.test/2"])
        self.finish(FakeWorker.instances[0], success=True, output_path=self.done("one.mp4"), output_verified=True)
        self.finish(FakeWorker.instances[1], success=True, output_path=self.done("two.mp4"), output_verified=True)
        self.spin(60)
        self.assertIsNone(window.queue_run)
        home = window.pages["home"]
        self.assertFalse(home.parallel_active())
        self.assertTrue(home.download_complete.isVisible())
        self.assertEqual(home._completion_path, self.done("one.mp4"))

    def test_preferences_has_the_simultaneous_setting_and_tool_status(self) -> None:
        prefs = self.window.pages["preferences"]
        self.assertEqual(prefs.parallel_combo.currentText(), "2")
        prefs.parallel_combo.setCurrentIndex(2)
        self.assertEqual(int(self.settings.value("downloads/parallel_count")), 3)
        prefs.set_tool_status([
            {"key": "ffmpeg", "label": "FFmpeg", "importance": "Recommended", "purpose": "x",
             "installed": False, "version": ""},
            {"key": "deno", "label": "Deno", "importance": "Recommended", "purpose": "y",
             "installed": True, "version": "2.1"},
        ])
        self.assertEqual(prefs.tool_rows["ffmpeg"].button.text(), "Install")
        self.assertTrue(prefs.tool_rows["ffmpeg"].button.isEnabled())
        self.assertEqual(prefs.tool_rows["deno"].button.text(), "Installed")
        self.assertFalse(prefs.tool_rows["deno"].button.isEnabled())
        seen = []
        with patch.object(self.window, "_install_single_tool", side_effect=seen.append):
            prefs.tool_rows["ffmpeg"].button.click()
        self.assertEqual(seen, ["ffmpeg"])

    def test_diagnostics_button_creates_a_bundle_without_secrets(self) -> None:
        import zipfile
        from PySide6.QtWidgets import QMessageBox

        (self.paths.logs / "message-log.txt").write_text("loaded https://x.test/a?token=SECRET\n", encoding="utf-8")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            self.window.handle_history_action("diagnostics")
        bundles = list(self.paths.logs.glob("diagnostics-*.zip"))
        self.assertEqual(len(bundles), 1)
        with zipfile.ZipFile(bundles[0]) as bundle:
            text = "".join(bundle.read(name).decode("utf-8", "replace") for name in bundle.namelist())
        self.assertNotIn("SECRET", text)
        self.assertIn("tools.txt", zipfile.ZipFile(bundles[0]).namelist())

from ghostblood.download_controller import DownloadWorkflowMixin as _DownloadWorkflowMixin  # noqa: E402


# ---------------------------------------------------------------- GB-007
class _Worker:
    def __init__(self, running: bool) -> None:
        self._running = running

    def isRunning(self) -> bool:
        return self._running


class _Busy(_DownloadWorkflowMixin):
    def __init__(self) -> None:
        self.download_worker = None
        self.source_inspector = None
        self.preview_worker = None
        self._parallel_plan = None
        self._parallel_workers = {}
        self.failures: list[str] = []
        self.updating = False

    def _profile_update_active(self) -> bool:
        return self.updating

    def _post_download_failure(self, detail: str) -> None:
        self.failures.append(detail)


class ParallelBusyCheckTests(unittest.TestCase):
    def test_idle_is_not_busy(self) -> None:
        self.assertFalse(_Busy()._operation_active())

    def test_a_parallel_queue_is_busy_for_its_whole_life(self) -> None:
        busy = _Busy()
        busy._parallel_plan = object()  # between items: no worker running
        self.assertTrue(busy._operation_active())
        busy._parallel_plan = None
        busy._parallel_workers = {1: _Worker(True)}  # finishing after the plan is gone
        self.assertTrue(busy._operation_active())
        busy._parallel_workers = {1: _Worker(False)}
        self.assertFalse(busy._operation_active())

    def test_the_serial_workers_still_count(self) -> None:
        for name in ("download_worker", "source_inspector", "preview_worker"):
            busy = _Busy()
            setattr(busy, name, _Worker(True))
            self.assertTrue(busy._operation_active(), name)

    def test_nothing_starts_while_tools_are_being_updated(self) -> None:
        busy = _Busy()
        self.assertFalse(busy._tools_update_blocks_start())
        busy.updating = True
        self.assertTrue(busy._tools_update_blocks_start())
        self.assertIn("updating its tools", busy.failures[-1])

    def test_every_download_entry_point_checks_for_a_tool_update(self) -> None:
        import inspect

        for name in ("start_download", "quick_redownload", "custom_redownload"):
            method = getattr(_DownloadWorkflowMixin, name, None)
            if method is None:
                continue
            self.assertIn("_tools_update_blocks_start", inspect.getsource(method), name)


if __name__ == "__main__":
    unittest.main()
