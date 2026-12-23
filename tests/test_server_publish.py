"""Server transfers that never lose a file (plan v9 Phase 2).

A1      a finished download must match the server's size, else it is not saved
4.1     a missing size or date is unknown, never zero
4.4     a local download never replaces a file unless the person chose to
4.6     uploads go to a temp name and are renamed in (posix-rename or backup)
RP-005  a folder listing that fails is a failed item, not "nothing there"
GB-005  sync re-checks both sides before copying and before publishing
GB-006  sync stops comparing when part of the local folder cannot be read
2A      one job at a time on the browsing connection, old jobs dropped
"""
from __future__ import annotations

import os
import threading
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QApplication
from ghostblood.servers import sync
from ghostblood.servers.base import RemoteError, RemoteStat, SizeMismatch
from ghostblood.servers.ftp import FtpSession, _check_size
from ghostblood.servers.publish import (
    PublishConflict, is_leftover, publish_unique, publish_upload, temp_name,
)
from ghostblood.servers.sftp import SftpSession
from ghostblood.servers.tree import OVERWRITE, RENAME, download_paths, upload_paths
from ghostblood.servers.base import UnknownIdentity
from tests import test_servers as fx

OLD, NEW = 1_600_000_000, 1_700_000_000


def put(path: Path, text: str, when: float | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if when:
        os.utime(path, (when, when))


class _Base(unittest.TestCase):
    setUp = fx.ServerTests.setUp

    def ftp(self) -> FtpSession:
        fixture = fx.FtpFixture(self.remote)
        self.addCleanup(fixture.close)
        session = FtpSession("127.0.0.1", fixture.port, fx.USER, fx.PASSWORD, secure=False)
        self.addCleanup(session.close)
        return session

    def sftp(self) -> SftpSession:
        fixture = fx.SftpFixture(self.remote)
        self.addCleanup(fixture.close)
        try:
            SftpSession("127.0.0.1", fixture.port, fx.USER, fx.PASSWORD, trust=self.trust)
        except UnknownIdentity as err:
            self.trust.trust(err.host, err.port, err.kind, err.fingerprint)
        session = SftpSession("127.0.0.1", fixture.port, fx.USER, fx.PASSWORD, trust=self.trust)
        self.addCleanup(session.close)
        return session

    def leftovers(self) -> list[str]:
        return [p.name for p in self.remote.rglob("*") if is_leftover(p.name)]


class DownloadSizeCheckTests(_Base):
    """A1 (owner-approved): compare exact bytes with what the server reported."""

    def test_size_check_rules(self) -> None:
        f = self.local / "f.bin"
        f.write_bytes(b"12345")
        _check_size(f, 5, "/f.bin")
        _check_size(f, None, "/f.bin")  # no size from the server: saved as usual
        for wrong in (4, 6):
            with self.assertRaises(SizeMismatch):
                _check_size(f, wrong, "/f.bin")

    def _mismatch(self, session, reported: int) -> None:
        self.remote.mkdir(parents=True, exist_ok=True)
        (self.remote / "f.bin").write_bytes(b"x" * 100)
        with mock.patch.object(type(session), "size", return_value=reported):
            summary = download_paths(session, [("/f.bin", False)], self.local)
        self.assertEqual(len(summary.failed), 1)
        self.assertIn("Not saved", summary.failed[0][1])
        self.assertFalse((self.local / "f.bin").exists(), "a size mismatch must not be saved")
        self.assertTrue((self.local / "f.bin.ghostblood-part").exists(), "the partial is kept")

    def test_ftp_short_and_long_are_not_saved(self) -> None:
        session = self.ftp()
        self._mismatch(session, 150)

    def test_sftp_mismatch_is_not_saved(self) -> None:
        session = self.sftp()
        self._mismatch(session, 150)

    def test_unknown_size_still_downloads(self) -> None:
        session = self.ftp()
        self.remote.mkdir(parents=True, exist_ok=True)
        (self.remote / "f.bin").write_bytes(b"x" * 100)
        with mock.patch.object(FtpSession, "size", return_value=None):
            summary = download_paths(session, [("/f.bin", False)], self.local)
        self.assertEqual(summary.failed, [])
        self.assertEqual((self.local / "f.bin").read_bytes(), b"x" * 100)


class LocalPublishTests(unittest.TestCase):
    def test_unique_never_replaces(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.txt").write_text("mine")
            part = root / "a.txt.ghostblood-part"
            part.write_text("new")
            out = publish_unique(part, root / "a.txt")
            self.assertEqual(out.name, "a (1).txt")
            self.assertEqual((root / "a.txt").read_text(), "mine")
            self.assertEqual(out.read_text(), "new")
            self.assertFalse(part.exists())


class UploadPublishTests(_Base):
    def _replace(self, session) -> None:
        put(self.remote / "a.txt", "old remote")
        put(self.local / "a.txt", "new local")
        summary = upload_paths(session, [self.local / "a.txt"], "/", conflict=OVERWRITE)
        self.assertEqual(summary.failed, [])
        self.assertEqual((self.remote / "a.txt").read_text(), "new local")
        self.assertEqual(self.leftovers(), [])

    def test_ftp_replace_uses_backup_and_leaves_nothing(self) -> None:
        self._replace(self.ftp())

    def test_sftp_replace_with_posix_rename(self) -> None:
        fx._SftpFiles.posix_rename_enabled = True
        self._replace(self.sftp())

    def test_sftp_replace_without_posix_rename(self) -> None:
        fx._SftpFiles.posix_rename_enabled = False
        self.addCleanup(setattr, fx._SftpFiles, "posix_rename_enabled", True)
        self._replace(self.sftp())

    def test_keep_both_uploads_a_new_name(self) -> None:
        session = self.ftp()
        put(self.remote / "a.txt", "theirs")
        put(self.local / "a.txt", "mine")
        summary = upload_paths(session, [self.local / "a.txt"], "/", conflict=RENAME)
        self.assertEqual(summary.failed, [])
        self.assertEqual((self.remote / "a.txt").read_text(), "theirs")
        self.assertEqual((self.remote / "a (1).txt").read_text(), "mine")
        self.assertEqual(self.leftovers(), [])

    def test_target_that_appears_is_left_alone(self) -> None:
        session = self.sftp()
        put(self.remote / "t.txt", "late arrival")
        temp = "/" + temp_name("t.txt", "op1")
        put(self.remote / temp.lstrip("/"), "mine")
        with self.assertRaises(PublishConflict):
            publish_upload(session, temp, "/t.txt", replace=False, op="op1")
        self.assertEqual((self.remote / "t.txt").read_text(), "late arrival")
        self.assertEqual(self.leftovers(), [], "the temp is removed")

    def test_failed_listing_is_a_failed_item(self) -> None:
        """RP-005: never treat an unreadable folder as empty and upload blind."""
        session = self.ftp()
        put(self.local / "a.txt", "mine")
        with mock.patch.object(FtpSession, "listdir", side_effect=RemoteError("listing refused")):
            summary = upload_paths(session, [self.local / "a.txt"], "/", conflict=RENAME)
        self.assertTrue(summary.failed)
        self.assertFalse((self.remote / "a.txt").exists())

    def test_leftovers_are_recognised(self) -> None:
        self.assertTrue(is_leftover(".a.txt.abc.ghostblood-up"))
        self.assertTrue(is_leftover(".a.txt.abc.ghostblood-old"))
        self.assertFalse(is_leftover("a.txt"))
        self.assertFalse(is_leftover("notes.ghostblood-up.txt"))


class SyncSafetyTests(_Base):
    def test_unknown_facts_are_not_zero(self) -> None:
        diffs = sync.compare_maps({"x": (3, NEW)}, {"x": (None, NEW)})
        self.assertEqual(diffs[0].kind, sync.UNKNOWN)
        diffs = sync.compare_maps({"x": (3, NEW)}, {"x": (3, None)})
        self.assertEqual(diffs[0].kind, sync.UNKNOWN)
        self.assertIn("Cannot compare", sync.describe(diffs[0]))
        # Size-only mode never needs dates.
        diffs = sync.compare_maps({"x": (3, NEW)}, {"x": (3, None)}, sync.BY_SIZE)
        self.assertEqual(diffs[0].kind, sync.SAME)
        self.assertEqual(sync.describe(diffs[0]), "Same size")
        self.assertEqual(sync.plan_sync(sync.compare_maps({"x": (3, NEW)}, {"x": (None, NEW)}), sync.BOTH), [],
                         "Both directions never guess which side wins")

    def test_unreadable_local_folder_stops_the_comparison(self) -> None:
        put(self.local / "a" / "x.txt", "x")
        real = os.scandir

        def refuse(path):
            if Path(path).name == "a":
                raise PermissionError(13, "denied")
            return real(path)

        with mock.patch("ghostblood.servers.sync.os.scandir", side_effect=refuse):
            with self.assertRaises(sync.ScanIncomplete):
                sync.scan_local(self.local)

    def test_remote_scan_skips_leftovers(self) -> None:
        session = self.ftp()
        put(self.remote / ".a.txt.abc.ghostblood-up", "half")
        put(self.remote / "a.txt", "real")
        diffs = sync.compare(session, self.local, "/")
        self.assertEqual([d.rel for d in diffs], ["a.txt"])

    def test_remote_change_after_compare_is_left_alone(self) -> None:
        session = self.ftp()
        put(self.local / "s.txt", "newer local", NEW)
        put(self.remote / "s.txt", "older remote", OLD)
        actions = sync.plan_sync(sync.compare(session, self.local, "/"), sync.UPLOAD)
        self.assertEqual([a.rel for a in actions], ["s.txt"])
        put(self.remote / "s.txt", "someone else edited this", NEW + 50)
        summary = sync.run_sync(session, self.local, "/", actions)
        self.assertEqual(len(summary.conflicts), 1)
        self.assertEqual((self.remote / "s.txt").read_text(), "someone else edited this")
        self.assertEqual(self.leftovers(), [])

    def test_local_source_change_after_compare_is_left_alone(self) -> None:
        session = self.ftp()
        put(self.remote / "d.txt", "remote", NEW)
        actions = sync.plan_sync(sync.compare(session, self.local, "/"), sync.DOWNLOAD)
        put(self.local / "d.txt", "made locally meanwhile", NEW)
        summary = sync.run_sync(session, self.local, "/", actions)
        self.assertEqual(len(summary.conflicts), 1)
        self.assertEqual((self.local / "d.txt").read_text(), "made locally meanwhile")

    def test_download_keeps_server_date(self) -> None:
        session = self.sftp()
        put(self.remote / "d.txt", "remote", OLD)
        actions = sync.plan_sync(sync.compare(session, self.local, "/"), sync.DOWNLOAD)
        summary = sync.run_sync(session, self.local, "/", actions)
        self.assertEqual(summary.done, ["d.txt"])
        self.assertEqual(int((self.local / "d.txt").stat().st_mtime), OLD)
        self.assertEqual({d.kind for d in sync.compare(session, self.local, "/")}, {sync.SAME})


class SessionQueueTests(unittest.TestCase):
    """2A: one worker, in order, and jobs for an old connection never run."""

    def test_jobs_run_in_order_and_stale_ones_are_dropped(self) -> None:
        import tempfile
        from PySide6.QtCore import QCoreApplication
        from ghostblood.server_controller import ServerController

        QApplication.instance() or QApplication([])  # a full app, so later GUI tests still work
        with tempfile.TemporaryDirectory() as tmp:
            controller = ServerController(Path(tmp))
            ran: list[str] = []
            gate = threading.Event()
            done = threading.Event()
            threads: set[str] = set()

            def job(name):
                def fn():
                    threads.add(threading.current_thread().name)
                    if name == "first":
                        gate.wait(5)
                    ran.append(name)
                    if name == "last":
                        done.set()
                return fn

            controller._background(job("first"))
            controller._background(job("stale"))
            controller._generation += 1  # the connection changed while "stale" waited
            controller._background(job("last"))
            gate.set()
            self.assertTrue(done.wait(5))
            self.assertEqual(ran, ["first", "last"])
            self.assertEqual(len(threads), 1)


if __name__ == "__main__":
    unittest.main()
