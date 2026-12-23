"""Regression tests for the top-priority fixes of the remediation plan (v9).

P-2 / A6  Send After Download removes a local copy only with per-file proof.
P-1       A known empty server file never keeps an old partial.
P-3       FTP asks for sizes in binary mode, also after a folder listing.
GB-007    The busy check covers a parallel queue; nothing starts during a tool update.
"""
from __future__ import annotations

import ftplib
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from ghostblood.download_controller import DownloadWorkflowMixin
from ghostblood.send_after_download import SendAfterDownloadMixin, SendJob
from ghostblood.servers.ftp import FtpSession
from ghostblood.servers.sftp import SftpSession


# ---------------------------------------------------------------- helpers
class _Panel:
    def set_recent(self, *_args) -> None:
        pass

    def set_status(self, *_args) -> None:
        pass


class _Sender(SendAfterDownloadMixin):
    """The mixin with just enough window around it to finish a job."""

    def __init__(self) -> None:
        self.log: list[str] = []
        self._recent_downloads = []
        self.pumped = 0

    def _panel(self):
        return _Panel()

    def _append_message_log(self, text: str) -> None:
        self.log.append(text)

    def _pump_outbox(self) -> None:
        self.pumped += 1


def _job(sender: _Sender, paths: list[Path], kind: str, remove: bool = True) -> SendJob:
    jobs = sender._outbox()
    job = SendJob(-1, list(paths), {"kind": kind, "id": "x", "name": "Box"}, remove, state="sending", attempt=1)
    job.snapshot = {str(p): s for p in paths if (s := sender._file_snapshot(p)) is not None}
    jobs.append(job)
    return job


class SendAfterDownloadDeletionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.sender = _Sender()

    def _file(self, name: str, data: bytes = b"hello") -> Path:
        path = self.root / name
        path.write_bytes(data)
        return path

    def test_success_with_an_empty_arrival_list_deletes_nothing(self) -> None:
        # V7A-006: this used to fall back to every original path and delete it.
        clip = self._file("clip.mp4")
        job = _job(self.sender, [clip], "device")
        self.sender._finish_job(job, 1, True, [])
        self.assertTrue(clip.exists())
        self.assertNotIn("removed", self.sender.log[-1])

    def test_server_send_removes_only_when_the_server_size_matches(self) -> None:
        same, other, unknown = self._file("a.mp4"), self._file("b.mp4"), self._file("c.mp4")
        job = _job(self.sender, [same, other, unknown], "site")
        sizes = {str(same): 5, str(other): 4, str(unknown): None}
        self.sender._finish_job(job, 1, True, [same, other, unknown], sizes)
        self.assertFalse(same.exists())
        self.assertTrue(other.exists())
        self.assertTrue(unknown.exists())
        line = self.sender.log[-1]
        self.assertIn("1 local copy removed", line)
        self.assertIn("b.mp4 (the server reports a different size)", line)
        self.assertIn("c.mp4 (the server could not report its size)", line)

    def test_server_send_without_any_sizes_keeps_the_file(self) -> None:
        clip = self._file("clip.mp4")
        job = _job(self.sender, [clip], "site")
        self.sender._finish_job(job, 1, True, [clip], None)
        self.assertTrue(clip.exists())

    def test_nearby_send_relies_on_the_receivers_confirmation(self) -> None:
        clip = self._file("clip.mp4")
        job = _job(self.sender, [clip], "device")
        self.sender._finish_job(job, 1, True, [clip])
        self.assertFalse(clip.exists())
        self.assertIn("(local copy removed).", self.sender.log[-1])

    def test_a_failed_job_never_removes_anything(self) -> None:
        clip = self._file("clip.mp4")
        job = _job(self.sender, [clip], "device")
        self.sender._finish_job(job, 1, False, [clip])
        self.assertTrue(clip.exists())
        self.assertIn("not completed.", self.sender.log[-1])

    def test_a_file_changed_after_the_send_started_is_kept(self) -> None:
        # V7A-007: the path may name a newer file by the time the callback runs.
        clip = self._file("clip.mp4")
        job = _job(self.sender, [clip], "site")
        clip.write_bytes(b"a newer, different version")
        self.sender._finish_job(job, 1, True, [clip], {str(clip): 5})
        self.assertEqual(clip.read_bytes(), b"a newer, different version")
        self.assertIn("it changed after sending", self.sender.log[-1])

    def test_a_file_replaced_with_the_same_size_is_kept(self) -> None:
        clip = self._file("clip.mp4", b"12345")
        job = _job(self.sender, [clip], "device")
        clip.unlink()
        clip.write_bytes(b"54321")
        later = time.time() + 5
        os.utime(clip, (later, later))
        self.sender._finish_job(job, 1, True, [clip])
        self.assertEqual(clip.read_bytes(), b"54321")

    def test_a_folder_is_never_removed(self) -> None:
        # V7A-008: _remove_local used to rmtree folders.
        folder = self.root / "album"
        folder.mkdir()
        (folder / "late.jpg").write_bytes(b"new file")
        job = _job(self.sender, [folder], "device")
        self.sender._finish_job(job, 1, True, [folder])
        self.assertTrue((folder / "late.jpg").exists())
        results = SendAfterDownloadMixin._remove_local([folder], {str(folder): (0, 0, 0)}, None)
        self.assertEqual(results, [(folder, "not a file")])
        self.assertTrue((folder / "late.jpg").exists())

    def test_a_file_the_job_never_captured_is_kept(self) -> None:
        clip = self._file("clip.mp4")
        stranger = self._file("inside-folder.mp4")
        job = _job(self.sender, [clip], "device")
        self.sender._finish_job(job, 1, True, [clip, stranger])
        self.assertFalse(clip.exists())
        self.assertTrue(stranger.exists())

    def test_a_removal_failure_is_reported_honestly(self) -> None:
        # V7A-009: the error used to be swallowed and "local copy removed" shown.
        clip = self._file("clip.mp4")
        job = _job(self.sender, [clip], "device")
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("in use")):
            self.sender._finish_job(job, 1, True, [clip])
        self.assertTrue(clip.exists())
        line = self.sender.log[-1]
        self.assertIn("done", line)  # the send itself still succeeded
        self.assertIn("clip.mp4 (it could not be removed)", line)
        self.assertNotIn("(local copy removed)", line)

    def test_an_already_removed_file_is_reported(self) -> None:
        clip = self._file("clip.mp4")
        job = _job(self.sender, [clip], "device")
        clip.unlink()
        self.sender._finish_job(job, 1, True, [clip])
        self.assertIn("it was no longer there", self.sender.log[-1])

    def test_a_late_report_from_a_stopped_attempt_changes_nothing(self) -> None:
        clip = self._file("clip.mp4")
        job = _job(self.sender, [clip], "device")
        self.sender._finish_job(job, 0, True, [clip])  # an older attempt
        self.assertTrue(clip.exists())
        self.assertIn(job, self.sender._outbox())

    def test_only_single_finished_files_are_remembered_or_sent(self) -> None:
        folder = self.root / "Downloads"
        folder.mkdir()
        clip = self._file("clip.mp4")
        self.sender._remember_completion([str(folder), str(clip), ""])
        self.assertEqual(self.sender._completion_paths, [str(clip)])
        sent: list = []
        self.sender.pages = {"home": mock.MagicMock()}
        self.sender.after_download_rule = lambda: {"kind": "site", "id": "x", "name": "Box"}
        self.sender._transfer_available = lambda: True
        self.sender.remove_after_send = lambda: True
        self.sender._send_outputs = lambda paths, rule, remove: sent.append(paths)
        self.sender._note_download_success(str(folder))
        self.assertEqual(sent, [])
        self.sender._note_download_success(str(clip))
        self.assertEqual(sent, [[clip]])


class BackgroundSendEvidenceTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            from tests.test_servers import FtpFixture, PASSWORD, USER
        except unittest.SkipTest as exc:  # pragma: no cover - dependencies missing
            self.skipTest(str(exc))
        from PySide6.QtWidgets import QApplication

        from ghostblood.server_controller import ServerController
        from ghostblood.servers.sites import SavedSite

        self.app = QApplication.instance() or QApplication([])
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.remote = self.root / "remote"
        self.remote.mkdir()
        self.fixture = FtpFixture(self.remote)
        self.addCleanup(self.fixture.close)
        self.controller = ServerController(self.root / "servers")
        self.addCleanup(self.controller.shutdown) if hasattr(self.controller, "shutdown") else None
        self.site = SavedSite("Box", "ftp", "127.0.0.1", self.fixture.port, USER)
        self.password = PASSWORD

    def _wait(self, results: list, seconds: float = 10.0) -> None:
        end = time.monotonic() + seconds
        while not results and time.monotonic() < end:
            self.app.processEvents()
            time.sleep(0.02)

    def test_the_callback_lists_each_sent_file_with_the_servers_size(self) -> None:
        a = self.root / "a.txt"
        a.write_bytes(b"line one\nline two\n")  # LF endings: a text-mode SIZE would differ
        results: list = []
        self.controller.upload_background(self.site, self.password, [a], "/",
                                          lambda ok, sent, sizes: results.append((ok, sent, sizes)))
        self._wait(results)
        self.assertEqual(results, [(True, [a], {str(a): a.stat().st_size})])

    def test_a_local_file_error_still_reports_back(self) -> None:
        a = self.root / "a.txt"
        a.write_bytes(b"x")
        results: list = []
        with mock.patch("ghostblood.server_controller.upload_paths", side_effect=OSError("gone")):
            self.controller.upload_background(self.site, self.password, [a], "/",
                                              lambda ok, sent, sizes: results.append((ok, sent, sizes)))
            self._wait(results)
        self.assertEqual(results, [(False, [], {})])


class NearbySendReportsBackTests(unittest.TestCase):
    def test_a_send_that_cannot_start_still_calls_back(self) -> None:
        from ghostblood.transfer_controller import TransferController

        fake = mock.MagicMock()
        fake._report_not_sent = lambda cb: TransferController._report_not_sent(fake, cb)
        calls: list = []
        with mock.patch("ghostblood.transfer_controller.collect_files", side_effect=OSError("unreadable")):
            started = TransferController._start_send(fake, mock.MagicMock(), [Path("x")],
                                                      lambda ok, arrived: calls.append((ok, arrived)))
        self.assertFalse(started)
        self.assertEqual(calls, [(False, [])])
        with mock.patch("ghostblood.transfer_controller.collect_files", return_value=[]):
            TransferController._start_send(fake, mock.MagicMock(), [Path("x")],
                                           lambda ok, arrived: calls.append((ok, arrived)))
        self.assertEqual(calls, [(False, []), (False, [])])


# ---------------------------------------------------------------- P-1
class _TolerantFtp:
    """An FTP server that accepts REST past the end and then sends nothing."""

    def __init__(self, data: bytes, size: int | None) -> None:
        self.data, self._size = data, size
        self.commands: list[str] = []

    def voidcmd(self, cmd: str) -> str:
        self.commands.append(cmd)
        return "200 ok"

    def size(self, _path: str):
        self.commands.append("SIZE")
        if self._size is None:
            raise ftplib.error_perm("550 not available")
        return self._size

    def retrbinary(self, cmd, callback, blocksize=8192, rest=None):
        start = int(rest or 0)
        chunk = self.data[start:]
        if chunk:
            callback(chunk)
        return "226 done"


def _ftp_session(server: _TolerantFtp) -> FtpSession:
    session = FtpSession.__new__(FtpSession)
    session._ftp = server
    session._conn = lambda: server
    session._drop = lambda: None
    return session


class _SftpFile:
    def __init__(self, data: bytes) -> None:
        self.data, self.pos = data, 0

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        pass

    def seek(self, offset: int) -> None:
        self.pos = offset

    def prefetch(self) -> None:
        pass

    def read(self, n: int) -> bytes:
        chunk = self.data[self.pos:self.pos + n]
        self.pos += len(chunk)
        return chunk


class _SftpClient:
    def __init__(self, data: bytes, size: int | None) -> None:
        self.data, self._size = data, size

    def stat(self, _path):
        return mock.Mock(st_size=self._size)

    def open(self, _path, _mode):
        return _SftpFile(self.data)


def _sftp_session(data: bytes, size: int | None) -> SftpSession:
    session = SftpSession.__new__(SftpSession)
    client = _SftpClient(data, size)
    session._sftp = client
    session._client = lambda: client
    return session


class EmptyServerFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.local = Path(self._tmp.name) / "file.ghostblood-part"

    def _both(self, data: bytes, size: int | None):
        yield "ftp", lambda: _ftp_session(_TolerantFtp(data, size)).download("/f", self.local)
        yield "sftp", lambda: _sftp_session(data, size).download("/f", self.local)

    def test_empty_server_file_with_a_nonempty_partial_gives_an_empty_file(self) -> None:
        for name, run in self._both(b"", 0):
            with self.subTest(name):
                self.local.write_bytes(b"ABC")
                run()
                self.assertEqual(self.local.read_bytes(), b"")

    def test_empty_server_file_without_a_partial_creates_an_empty_file(self) -> None:
        for name, run in self._both(b"", 0):
            with self.subTest(name):
                self.local.unlink(missing_ok=True)
                run()
                self.assertTrue(self.local.exists())
                self.assertEqual(self.local.read_bytes(), b"")

    def test_empty_server_file_with_an_empty_partial_stays_empty(self) -> None:
        for name, run in self._both(b"", 0):
            with self.subTest(name):
                self.local.write_bytes(b"")
                run()
                self.assertEqual(self.local.read_bytes(), b"")

    def test_unknown_size_resumes_from_the_partial(self) -> None:
        for name, run in self._both(b"uvwxyz", None):
            with self.subTest(name):
                self.local.write_bytes(b"uvw")
                run()
                self.assertEqual(self.local.read_bytes(), b"uvwxyz")

    def test_a_partial_larger_than_a_known_size_restarts(self) -> None:
        for name, run in self._both(b"abc", 3):
            with self.subTest(name):
                self.local.write_bytes(b"ABCDEF")
                run()
                self.assertEqual(self.local.read_bytes(), b"abc")

    def test_sftp_size_keeps_unknown_apart_from_zero(self) -> None:
        self.assertIsNone(_sftp_session(b"", None).size("/f"))
        self.assertEqual(_sftp_session(b"", 0).size("/f"), 0)


# ---------------------------------------------------------------- P-3
class FtpBinarySizeTests(unittest.TestCase):
    def setUp(self) -> None:
        try:
            from tests.test_servers import FtpFixture, PASSWORD, USER
        except unittest.SkipTest as exc:  # pragma: no cover
            self.skipTest(str(exc))
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        (root / "notes.txt").write_bytes(b"one\ntwo\nthree\n")
        (root / "sub").mkdir()
        self.fixture = FtpFixture(root)
        self.addCleanup(self.fixture.close)
        self.session = FtpSession("127.0.0.1", self.fixture.port, USER, PASSWORD, secure=False)
        self.addCleanup(self.session.close)

    def test_size_after_a_listing_is_the_binary_size(self) -> None:
        self.session.listdir("/")
        self.assertEqual(self.session.size("/notes.txt"), 14)
        self.session._conn().retrlines("LIST /", lambda _line: None)  # plain LIST too
        self.assertEqual(self.session.size("/notes.txt"), 14)

    def test_size_of_a_missing_file_is_unknown(self) -> None:
        self.assertIsNone(self.session.size("/missing.bin"))

    def test_size_always_switches_to_binary_first(self) -> None:
        server = _TolerantFtp(b"", 4)
        self.assertEqual(_ftp_session(server).size("/f"), 4)
        self.assertEqual(server.commands, ["TYPE I", "SIZE"])


# ---------------------------------------------------------------- GB-007
class _Worker:
    def __init__(self, running: bool) -> None:
        self._running = running

    def isRunning(self) -> bool:
        return self._running


class _Busy(DownloadWorkflowMixin):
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
            method = getattr(DownloadWorkflowMixin, name, None)
            if method is None:
                continue
            self.assertIn("_tools_update_blocks_start", inspect.getsource(method), name)


if __name__ == "__main__":
    unittest.main()
