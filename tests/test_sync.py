from __future__ import annotations

import os
import time
import unittest
from pathlib import Path

from ghostblood.servers import sync
from ghostblood.servers.base import Cancelled
from ghostblood.servers.sftp import SftpSession
from tests import test_servers as servers_tests
from tests.test_servers import PASSWORD, USER, FtpFixture, SftpFixture


def _wait_a_little(app) -> None:
    # QTest.qWait keeps the GIL for most of its wait, which starves the
    # server and worker threads (badly on Windows). Sleeping in Python
    # lets them run; events are still processed between waits.
    app.processEvents()
    time.sleep(0.05)

OLD, NEW = 1_600_000_000, 1_700_000_000


def put(path: Path, text: str, when: float = NEW) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    os.utime(path, (when, when))


class CompareTests(unittest.TestCase):
    def test_every_kind_is_reported(self) -> None:
        local = {"a": (3, NEW), "b": (3, NEW), "c": (3, OLD), "d": (3, NEW), "e": (3, NEW)}
        remote = {"b": (3, NEW + 1), "c": (3, NEW), "d": (3, OLD), "e": (9, NEW), "f": (1, NEW)}
        kinds = {d.rel: d.kind for d in sync.compare_maps(local, remote)}
        self.assertEqual(kinds, {
            "a": sync.ONLY_LOCAL, "b": sync.SAME, "c": sync.REMOTE_NEWER,
            "d": sync.LOCAL_NEWER, "e": sync.DIFFERENT, "f": sync.ONLY_REMOTE,
        })

    def test_size_only_ignores_dates(self) -> None:
        kinds = {d.rel: d.kind for d in sync.compare_maps({"x": (3, OLD), "y": (3, OLD)}, {"x": (3, NEW), "y": (4, NEW)}, sync.BY_SIZE)}
        self.assertEqual(kinds, {"x": sync.SAME, "y": sync.DIFFERENT})

    def test_plan_never_deletes_and_respects_direction(self) -> None:
        diffs = sync.compare_maps(
            {"up": (1, NEW), "both": (1, NEW), "same": (1, NEW)},
            {"down": (2, NEW), "both": (1, OLD), "same": (1, NEW)},
        )
        both = {(a.op, a.rel) for a in sync.plan_sync(diffs, sync.BOTH)}
        self.assertEqual(both, {("upload", "up"), ("upload", "both"), ("download", "down")})
        self.assertEqual({a.rel for a in sync.plan_sync(diffs, sync.UPLOAD)}, {"up", "both"})
        self.assertEqual({a.rel for a in sync.plan_sync(diffs, sync.DOWNLOAD)}, {"down"})


class SyncServerTests(unittest.TestCase):
    setUp = servers_tests.ServerTests.setUp

    def seed(self) -> None:
        put(self.local / "only-here.txt", "mine")
        put(self.local / "deep" / "new" / "x.txt", "x")
        put(self.local / "shared.txt", "newer local", NEW)
        put(self.remote / "shared.txt", "older remote", OLD)
        put(self.remote / "only-there.txt", "theirs")
        put(self.remote / "albums" / "b.txt", "b")
        put(self.local / "same.txt", "same", NEW)
        put(self.remote / "same.txt", "same", NEW)

    def check_roundtrip(self, session) -> None:
        self.seed()
        diffs = sync.compare(session, self.local, "/")
        kinds = {d.rel: d.kind for d in diffs}
        self.assertEqual(kinds["only-here.txt"], sync.ONLY_LOCAL)
        self.assertEqual(kinds["only-there.txt"], sync.ONLY_REMOTE)
        self.assertEqual(kinds["shared.txt"], sync.LOCAL_NEWER)
        self.assertEqual(kinds["same.txt"], sync.SAME)
        self.assertEqual(kinds["albums/b.txt"], sync.ONLY_REMOTE)
        self.assertEqual(kinds["deep/new/x.txt"], sync.ONLY_LOCAL)
        actions = sync.plan_sync(diffs, sync.BOTH)
        names = []
        summary = sync.run_sync(session, self.local, "/", actions, on_item=lambda rel, ok: names.append(rel))
        self.assertEqual(summary.failed, [])
        self.assertEqual((self.remote / "only-here.txt").read_text(encoding="utf-8"), "mine")
        self.assertEqual((self.remote / "deep" / "new" / "x.txt").read_text(encoding="utf-8"), "x")
        self.assertEqual((self.remote / "shared.txt").read_text(encoding="utf-8"), "newer local")
        self.assertEqual((self.local / "only-there.txt").read_text(encoding="utf-8"), "theirs")
        self.assertEqual((self.local / "albums" / "b.txt").read_text(encoding="utf-8"), "b")
        self.assertEqual(len(names), len(actions))
        # Nothing was deleted, and a second look finds everything in step.
        again = sync.compare(session, self.local, "/")
        self.assertEqual({d.kind for d in again}, {sync.SAME})
        self.assertFalse(list(self.local.rglob("*.ghostblood-part")))

    def test_ftp_compare_and_sync(self) -> None:
        self.remote.mkdir(parents=True, exist_ok=True)
        fixture = FtpFixture(self.remote)
        self.addCleanup(fixture.close)
        from ghostblood.servers.ftp import FtpSession

        session = FtpSession("127.0.0.1", fixture.port, USER, PASSWORD, secure=False)
        self.addCleanup(session.close)
        self.check_roundtrip(session)

    def test_sftp_compare_and_sync(self) -> None:
        self.remote.mkdir(parents=True, exist_ok=True)
        fixture = SftpFixture(self.remote)
        self.addCleanup(fixture.close)
        from ghostblood.servers.base import UnknownIdentity

        try:
            SftpSession("127.0.0.1", fixture.port, USER, PASSWORD, trust=self.trust)
        except UnknownIdentity as err:
            self.trust.trust(err.host, err.port, err.kind, err.fingerprint)
        session = SftpSession("127.0.0.1", fixture.port, USER, PASSWORD, trust=self.trust)
        self.addCleanup(session.close)
        self.check_roundtrip(session)

    def test_cancel_stops_between_files(self) -> None:
        import threading

        self.seed()
        self.remote.mkdir(parents=True, exist_ok=True)
        fixture = FtpFixture(self.remote)
        self.addCleanup(fixture.close)
        from ghostblood.servers.ftp import FtpSession

        session = FtpSession("127.0.0.1", fixture.port, USER, PASSWORD, secure=False)
        self.addCleanup(session.close)
        actions = sync.plan_sync(sync.compare(session, self.local, "/"), sync.BOTH)
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(Cancelled):
            sync.run_sync(session, self.local, "/", actions, cancel=cancel)


if __name__ == "__main__":
    unittest.main()


try:
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ModuleNotFoundError:  # GUI parts are skipped without Qt
    QApplication = None


@unittest.skipIf(QApplication is None, "PySide6 is required")
class SyncControllerTests(unittest.TestCase):
    setUp = servers_tests.ServerTests.setUp

    def test_controller_compare_then_dialog_then_sync(self) -> None:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication.instance() or QApplication([])
        from ghostblood.server_controller import ServerController
        from ghostblood.server_dialogs import CompareDialog
        from ghostblood.servers.sites import SavedSite

        put(self.local / "mine.txt", "mine")
        put(self.remote / "theirs.txt", "theirs")
        put(self.local / "both.txt", "same", NEW)
        put(self.remote / "both.txt", "same", NEW)
        fixture = FtpFixture(self.remote)
        self.addCleanup(fixture.close)
        controller = ServerController(self.root / "app")
        self.addCleanup(controller.shutdown)
        site = SavedSite(name="t", protocol="ftp", host="127.0.0.1", port=fixture.port, user=USER)
        listed = []
        controller.listing.connect(lambda path, entries: listed.append(path))
        controller.open_site(site, PASSWORD)
        for _ in range(400):
            if listed:
                break
            _wait_a_little(app)
        self.assertTrue(listed)

        dialog = CompareDialog(str(self.local), "/")
        controller.compared.connect(dialog.set_results)  # a bound slot, so it runs on the GUI thread
        dialog.compare_requested.connect(lambda by: controller.compare(self.local, "/", by))
        sent = []
        dialog.sync_requested.connect(sent.append)
        dialog.start()
        for _ in range(400):
            if dialog._differences:
                break
            _wait_a_little(app)
        self.assertEqual(sorted(d.kind for d in dialog._differences), sorted([sync.ONLY_LOCAL, sync.ONLY_REMOTE, sync.SAME]))
        self.assertEqual(dialog.table.rowCount(), 2)  # matching files stay hidden
        self.assertTrue(dialog.both_button.isEnabled())
        self.assertIn("(2)", dialog.both_button.text())
        self.assertIn("(1)", dialog.upload_button.text())
        dialog.table.selectRow(0)  # one row chosen: only that one is copied
        app.processEvents()
        dialog._update_buttons()
        self.assertEqual(len(dialog._chosen()), 1)
        self.assertIn("(1)", dialog.both_button.text())
        dialog.table.clearSelection()
        dialog.both_button.click()
        self.assertEqual(len(sent[0]), 2)

        done = []
        controller.finished.connect(lambda ok, message: done.append((ok, message)))
        controller.sync(self.local, "/", sent[0])
        for _ in range(400):
            if done:
                break
            _wait_a_little(app)
        self.assertTrue(done[0][0], done)
        self.assertEqual((self.remote / "mine.txt").read_text(encoding="utf-8"), "mine")
        self.assertEqual((self.local / "theirs.txt").read_text(encoding="utf-8"), "theirs")
        dialog.deleteLater()
