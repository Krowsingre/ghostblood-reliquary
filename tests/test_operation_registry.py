"""Opt-in operation ownership (plan 4.7 / GB-028), off by default.

The registry tests run with the preference on. Every GB-007 busy-check test
runs again here with the preference on, to show the GB-007 guard stays active
in both modes.
"""
from __future__ import annotations

import threading
import unittest
from unittest import mock

from ghostblood.operation_registry import (
    CACHE_CLEAR_SET, DOWNLOAD_SET, EXCLUSIVE, INSPECT_SET, SHARED, TOOL_REPLACE_SET,
    CoordinationMixin, OperationRegistry, Resource,
)
from tests import test_parallel_downloads as gb007


class RegistryTests(unittest.TestCase):
    def test_shared_coexist_and_exclusive_refuses(self) -> None:
        r = OperationRegistry()
        self.assertTrue(r.try_acquire("dl1", DOWNLOAD_SET))
        self.assertTrue(r.try_acquire("dl2", DOWNLOAD_SET))
        self.assertTrue(r.try_acquire("inspect", INSPECT_SET))
        self.assertFalse(r.try_acquire("cache", CACHE_CLEAR_SET))
        self.assertFalse(r.try_acquire("tool", TOOL_REPLACE_SET))
        for owner in ("dl1", "dl2", "inspect"):
            self.assertTrue(r.release(owner))
        self.assertTrue(r.try_acquire("cache", CACHE_CLEAR_SET))
        self.assertFalse(r.try_acquire("dl3", DOWNLOAD_SET), "a download cannot start during cache clearing")

    def test_all_or_nothing(self) -> None:
        r = OperationRegistry()
        self.assertTrue(r.try_acquire("maint", {Resource.MAINTENANCE: EXCLUSIVE}))
        self.assertFalse(r.try_acquire("tool", TOOL_REPLACE_SET))
        self.assertEqual(r.holder_of(Resource.RUNTIME), [], "the refused set took nothing")

    def test_release_exactly_once_and_no_upgrade(self) -> None:
        r = OperationRegistry()
        self.assertTrue(r.try_acquire("a", {Resource.RUNTIME: SHARED}))
        self.assertFalse(r.try_acquire("a", {Resource.RUNTIME: EXCLUSIVE}), "no shared-to-exclusive upgrade")
        self.assertTrue(r.release("a"))
        self.assertFalse(r.release("a"))

    def test_atomic_under_contention(self) -> None:
        r = OperationRegistry()
        wins: list[str] = []
        barrier = threading.Barrier(16)

        def go(n):
            barrier.wait()
            if r.try_acquire(f"o{n}", CACHE_CLEAR_SET):
                wins.append(n)

        threads = [threading.Thread(target=go, args=(n,)) for n in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(wins), 1)


class _Settings:
    def __init__(self, on: bool) -> None:
        self.on = on

    def value(self, key, default=None, type=None):  # noqa: A002
        return self.on


class _Host(CoordinationMixin):
    def __init__(self, on: bool) -> None:
        self.settings = _Settings(on)
        self.busy = False

    def _operation_active(self) -> bool:
        return self.busy


class PreferenceTests(unittest.TestCase):
    def test_off_by_default_means_no_registry(self) -> None:
        host = _Host(False)
        self.assertTrue(host._own("x", CACHE_CLEAR_SET))
        self.assertTrue(host._own("y", CACHE_CLEAR_SET), "off: only the GB-007 check applies")

    def test_on_uses_the_registry(self) -> None:
        host = _Host(True)
        self.assertTrue(host._own("x", CACHE_CLEAR_SET))
        self.assertFalse(host._own("y", CACHE_CLEAR_SET))
        host._disown("x")
        self.assertTrue(host._own("y", CACHE_CLEAR_SET))

    def test_a_change_waits_until_nothing_runs(self) -> None:
        host = _Host(False)
        self.assertFalse(host._strict_coordination())
        host.busy = True
        host.settings.on = True
        self.assertFalse(host._strict_coordination(), "not while a task runs")
        host.busy = False
        self.assertTrue(host._strict_coordination())
        self.assertTrue(host._own("x", DOWNLOAD_SET))
        host.settings.on = False
        self.assertTrue(host._strict_coordination(), "not while the registry holds anything")
        host._disown("x")
        self.assertFalse(host._strict_coordination())


class GB007WithPreferenceOn(gb007.ParallelBusyCheckTests):
    """The GB-007 tests again, with Stricter Task Coordination on."""

    def setUp(self) -> None:
        patcher = mock.patch.object(CoordinationMixin, "_strict_coordination", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()


if __name__ == "__main__":
    unittest.main()
