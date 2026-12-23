from __future__ import annotations

import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("PySide6 is required for startup speed tests") from exc

from ghostblood import runtime_tools
from ghostblood.launch import LaunchProgressBar
from ghostblood.source_resolver import SourceResolver

PROJECT_ROOT = Path(__file__).resolve().parents[1]
TICK_SECONDS = 0.016


def _ticks_until_ready(bar: LaunchProgressBar, limit: int = 5000) -> int:
    for tick in range(1, limit):
        bar._advance_progress()
        if bar.is_ready:
            return tick
    raise AssertionError("launch bar never reached ready")


class LaunchBarSpeedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def make_bar(self) -> LaunchProgressBar:
        bar = LaunchProgressBar(PROJECT_ROOT / "data")
        # Drive the animation by hand instead of waiting on the real timer.
        bar._progress_timer.stop()
        bar._progress_timer.start = lambda *args, **kwargs: None  # type: ignore[method-assign]
        return bar

    def test_bar_finishes_in_about_two_seconds_when_no_real_work_remains(self) -> None:
        bar = self.make_bar()
        bar.begin_stage(0, 3)
        bar.complete_stage(94)
        bar.finish_startup()
        seconds = _ticks_until_ready(bar) * TICK_SECONDS
        # Fast enough to feel instant, slow enough to show every flavor line.
        self.assertGreater(seconds, 1.0)
        self.assertLess(seconds, 3.0)

    def test_bar_never_runs_ahead_of_the_real_startup_stage(self) -> None:
        bar = self.make_bar()
        bar.begin_stage(18, 60)
        for _ in range(3000):
            bar._advance_progress()
        self.assertLessEqual(bar._progress, 60.0)
        self.assertFalse(bar.is_ready)


class VersionProbeCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        runtime_tools._VERSION_CACHE.clear()
        runtime_tools._FAILED_PROBES.clear()
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.tool = Path(self.temporary.name) / "tool"
        self.tool.write_text("one", encoding="utf-8")

    def test_unchanged_file_is_probed_only_once(self) -> None:
        with patch.object(
            runtime_tools, "_probe_version_uncached", return_value="2026.01.01"
        ) as probe:
            for _ in range(5):
                self.assertEqual(runtime_tools._probe_version(self.tool), "2026.01.01")
        probe.assert_called_once()

    def test_replaced_file_is_probed_again(self) -> None:
        with patch.object(
            runtime_tools, "_probe_version_uncached", side_effect=["1.0", "2.0"]
        ) as probe:
            self.assertEqual(runtime_tools._probe_version(self.tool), "1.0")
            self.tool.write_text("a different and longer file", encoding="utf-8")
            self.assertEqual(runtime_tools._probe_version(self.tool), "2.0")
        self.assertEqual(probe.call_count, 2)

    def test_failed_probe_is_cached_briefly_and_a_retry_bypasses_it(self) -> None:
        # GB-023: a failure is not repeated at once; an explicit retry or the
        # end of the short window probes again.
        with patch.object(
            runtime_tools, "_probe_version_uncached", side_effect=["", "1.0", "2.0"]
        ) as probe:
            self.assertEqual(runtime_tools._probe_version(self.tool), "")
            self.assertEqual(runtime_tools._probe_version(self.tool), "")
            self.assertEqual(probe.call_count, 1)
            self.assertEqual(runtime_tools._probe_version(self.tool, fresh=True), "1.0")
        self.assertEqual(probe.call_count, 2)

    def test_failure_window_ends(self) -> None:
        with patch.object(runtime_tools, "_probe_version_uncached", side_effect=["", "1.0"]) as probe, \
                patch.object(runtime_tools, "_NEGATIVE_TTL_SECONDS", 0.0):
            self.assertEqual(runtime_tools._probe_version(self.tool), "")
            self.assertEqual(runtime_tools._probe_version(self.tool), "1.0")
        self.assertEqual(probe.call_count, 2)

    def test_simultaneous_probes_run_once(self) -> None:
        import threading
        import time as _time

        def slow(*_a):
            _time.sleep(0.2)
            return "3.0"

        results: list[str] = []
        with patch.object(runtime_tools, "_probe_version_uncached", side_effect=slow) as probe:
            threads = [threading.Thread(target=lambda: results.append(runtime_tools._probe_version(self.tool)))
                       for _ in range(5)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
        self.assertEqual(results, ["3.0"] * 5)
        probe.assert_called_once()


class PlaylistInspectionTests(unittest.TestCase):
    ENTRIES = [
        {"url": f"https://example.com/v/{index}", "metadata": {"title": f"Video {index}"}}
        for index in range(1, 6)
    ]

    def inspect(self, parallel: int):
        import threading
        import time

        active = 0
        peak = 0
        lock = threading.Lock()

        def run_capture(args):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.05)
            with lock:
                active -= 1
            return 0, '{"vcodec": "avc1", "acodec": "mp4a", "duration": 10}', ""

        resolver = SourceResolver(
            run_capture=lambda args: run_capture(args)[:2],
            run_capture_split=run_capture,
            which_executable=lambda name, **kwargs: f"/usr/bin/{name}",
            max_parallel_inspections=parallel,
        )
        from ghostblood.source_resolver import ResolvedSource, ResolutionState

        result = ResolvedSource(
            success=True,
            state=ResolutionState.RESOLVED if hasattr(ResolutionState, "RESOLVED") else list(ResolutionState)[0],
            original_url="https://example.com/playlist",
            resolved_url="https://example.com/playlist",
        )
        with patch("ghostblood.source_resolver.ytdlp_runtime_args", return_value=[]):
            prefetched = resolver._prefetch_capability_inspections(self.ENTRIES, result)
        return prefetched, peak

    def test_entries_are_inspected_several_at_a_time(self) -> None:
        prefetched, peak = self.inspect(parallel=4)
        self.assertEqual(sorted(prefetched), [0, 1, 2, 3, 4])
        self.assertGreater(peak, 1)
        self.assertLessEqual(peak, 4)

    def test_default_resolver_inspects_one_at_a_time(self) -> None:
        prefetched, peak = self.inspect(parallel=1)
        self.assertEqual(prefetched, {})
        self.assertEqual(peak, 0)


@unittest.skipIf(os.name == "nt", "uses POSIX sleep as a stand-in for a slow extractor")
class SourceInspectorProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def make_inspector(self):
        from ghostblood.downloader import SourceInspector

        return SourceInspector(profile_store=None, url="https://example.com", mode="audio")  # type: ignore[arg-type]

    def test_timeout_ends_only_that_command_and_is_not_a_cancellation(self) -> None:
        inspector = self.make_inspector()
        started = time.monotonic()
        self.assertEqual(inspector._run_capture(["sleep", "30"], timeout=1), (124, ""))
        self.assertLess(time.monotonic() - started, 10)
        self.assertFalse(inspector._cancel_requested)
        self.assertEqual(inspector._run_capture(["true"])[0], 0)

    def test_cancel_stops_every_running_inspection(self) -> None:
        inspector = self.make_inspector()
        outcomes: list[int] = []
        threads = [
            threading.Thread(
                target=lambda: outcomes.append(inspector._run_capture(["sleep", "30"], timeout=60)[0])
            )
            for _ in range(3)
        ]
        started = time.monotonic()
        for thread in threads:
            thread.start()
        while len(inspector._active_processes) < 3 and time.monotonic() - started < 10:
            time.sleep(0.02)
        self.assertEqual(len(inspector._active_processes), 3)
        inspector.cancel()
        for thread in threads:
            thread.join(timeout=10)
        self.assertEqual(len(outcomes), 3)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual(inspector._active_processes, set())
        # Anything started after cancellation is refused immediately.
        self.assertEqual(inspector._run_capture(["sleep", "30"]), (130, ""))


if __name__ == "__main__":
    unittest.main()
