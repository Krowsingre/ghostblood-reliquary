"""Server connections across threads (plan v9 Phase 5, GB-018, GB-019)."""
from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import QCoreApplication

from PySide6.QtWidgets import QApplication
from ghostblood.server_controller import ServerController
from ghostblood.servers.base import RemoteError, RemoteSession
from ghostblood.servers.sites import SavedSite


class FakeSession(RemoteSession):
    opened: list["FakeSession"] = []

    def __init__(self, name: str) -> None:
        self.name, self.closed = name, False
        self._in_call = threading.Lock()
        FakeSession.opened.append(self)

    def _guard(self):
        if self.closed:
            raise RemoteError("used after close")
        if not self._in_call.acquire(blocking=False):
            raise AssertionError("overlapping calls on one session")
        self._in_call.release()

    def home(self) -> str:
        self._guard()
        return "/"

    def listdir(self, path):
        self._guard()
        return []

    def mkdir(self, path):
        self._guard()

    def size(self, path):
        return 1

    def close(self) -> None:
        self.closed = True


def site(name: str) -> SavedSite:
    return SavedSite(name, "ftp", f"{name}.test", 21, "u", id=name)


class Base(unittest.TestCase):
    def setUp(self) -> None:
        QApplication.instance() or QApplication([])  # a full app, so later GUI tests still work
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ctl = ServerController(Path(self.tmp.name))
        FakeSession.opened = []

    def wait(self, predicate, seconds: float = 5.0) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            QCoreApplication.processEvents()
            if predicate():
                return True
            time.sleep(0.01)
        return False


class BackgroundSendTests(Base):
    def run_jobs(self, connect, jobs):
        done: list[tuple[str, bool, str]] = []
        self.ctl.background_done.connect(lambda name, ok, msg: done.append((name, ok, msg)))
        src = Path(self.tmp.name) / "f.txt"
        src.write_text("x")
        with mock.patch("ghostblood.server_controller.connect", side_effect=connect), \
                mock.patch("ghostblood.server_controller.upload_paths") as upload:
            upload.return_value = mock.Mock(sent=[], failed=[], skipped=[], conflicts=[], done=[src])
            for job_site in jobs:
                self.ctl.upload_background(job_site, "pw", [src], "/")
            self.assertTrue(self.wait(lambda: len(done) == len(jobs)), done)
        return done

    def test_errors_of_every_kind_are_reported_and_later_jobs_still_run(self) -> None:
        import paramiko

        errors = iter([OSError("disk"), paramiko.SSHException("raw ssh"), RuntimeError("construction")])

        def connect(s, _pw, _trust):
            if s.id == "bad":
                raise next(errors)
            return FakeSession(s.id)

        done = self.run_jobs(connect, [site("bad"), site("bad"), site("bad"), site("good")])
        self.assertEqual([ok for _n, ok, _m in done], [False, False, False, True])
        self.assertEqual(len(done), 4, "exactly one result per job")

    def test_a_failed_connect_never_reuses_the_closed_session(self) -> None:
        def connect(s, _pw, _trust):
            if s.id == "b":
                raise RemoteError("refused")
            return FakeSession(s.id)

        done = self.run_jobs(connect, [site("a"), site("b"), site("a")])
        self.assertEqual([ok for _n, ok, _m in done], [True, False, True])
        self.assertEqual([s.name for s in FakeSession.opened], ["a", "a"])


class ForegroundTests(Base):
    def test_busy_is_claimed_once(self) -> None:
        self.ctl._session = FakeSession("x")
        gate = threading.Event()
        results: list[bool] = []
        with mock.patch("ghostblood.server_controller.compare_folders", side_effect=lambda *a: gate.wait(5) and []):
            threads = [threading.Thread(target=lambda: results.append(self.ctl.compare(Path("."), "/")))
                       for _ in range(8)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            gate.set()
        self.assertEqual(results.count(True), 1)

    def test_disconnect_clears_busy_for_dropped_work(self) -> None:
        self.ctl._session = FakeSession("x")
        self.ctl._busy = True
        self.ctl.disconnect_site()
        self.assertFalse(self.ctl.busy())

    def test_a_second_open_closes_the_first_connection(self) -> None:
        first_started = threading.Event()
        release_first = threading.Event()

        def connect(s, _pw, _trust):
            if s.id == "first":
                first_started.set()
                release_first.wait(5)
            return FakeSession(s.id)

        with mock.patch("ghostblood.server_controller.connect", side_effect=connect):
            self.ctl.open_site(site("first"), password="pw")
            self.assertTrue(first_started.wait(5))
            self.ctl.open_site(site("second"), password="pw")
            self.assertTrue(self.wait(lambda: self.ctl.current_site() is not None))
            release_first.set()
            self.assertTrue(self.wait(lambda: len(FakeSession.opened) == 2))
            by_name = {x.name: x for x in FakeSession.opened}
            self.assertTrue(self.wait(lambda: by_name["first"].closed), "the late first connection is closed")
        self.assertEqual(self.ctl.current_site().id, "second")
        self.assertFalse(by_name["second"].closed)


if __name__ == "__main__":
    unittest.main()
