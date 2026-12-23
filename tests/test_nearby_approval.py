"""Nearby receiving safeguards (plan v9 Phase 3, GB-009).

- A sender that only claims a trusted fingerprint is asked; a proven one is not.
- The receiver never sees a proven identity today (no client certificates), so
  every real send is asked.
- Writing stops when the free space checked at accept time runs out.
- An existing file is never replaced; cancelled sends leave no staging behind;
  a user file named like the staging folder is untouched.
- Device names render as plain text.
"""
from __future__ import annotations

import tempfile
import threading
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

from ghostblood.nearby.client import collect_files, send_files
from ghostblood.nearby.protocol import DeviceInfo, FileMeta
from tests.test_nearby_transfer import Rig


class _Ctl:
    """Just the approval logic of TransferController, without Qt."""

    from ghostblood.transfer_controller import TransferController as _T

    _approve = _T._approve

    def __init__(self, trusted: dict[str, str], grants: set[str]) -> None:
        self._trusted, self._grants = trusted, grants
        self.asked = 0
        self._approval_event = threading.Event()
        self._approval_answer = False

    def trusted(self):
        return self._trusted

    def _emit(self, *_a):
        self.asked += 1
        self._approval_answer = False
        self._approval_event.set()

    @property
    def approval_requested(self):
        return namedtuple("S", "emit")(self._emit)


class ApprovalTests(unittest.TestCase):
    FP = "ab" * 32

    def ctl(self) -> _Ctl:
        return _Ctl({self.FP: "Phone"}, {self.FP})

    def sender(self) -> DeviceInfo:
        return DeviceInfo("Phone", self.FP, 53317, address="10.0.0.5")

    def test_claimed_trusted_fingerprint_is_asked(self) -> None:
        ctl = self.ctl()
        files = [FileMeta("1", "a.txt", 1)]
        self.assertFalse(ctl._approve(self.sender(), files, verified=None))
        self.assertEqual(ctl.asked, 1)

    def test_a_different_proven_identity_is_asked(self) -> None:
        ctl = self.ctl()
        files = [FileMeta("1", "a.txt", 1)]
        self.assertFalse(ctl._approve(self.sender(), files, verified="cd" * 32))
        self.assertEqual(ctl.asked, 1)

    def test_a_proven_trusted_identity_is_accepted(self) -> None:
        ctl = self.ctl()
        files = [FileMeta("1", "a.txt", 1)]
        self.assertTrue(ctl._approve(self.sender(), files, verified=self.FP))
        self.assertEqual(ctl.asked, 0)


class ReceiveTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.addCleanup(self.temporary.cleanup)

    def rig(self, **kw) -> Rig:
        rig = Rig(self.root, **kw)
        self.addCleanup(rig.close)
        return rig

    def make(self, name: str, data: bytes) -> Path:
        path = self.root / "src" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_server_passes_no_proven_identity(self) -> None:
        seen = []
        rig = self.rig(approve=lambda sender, files, verified=None: seen.append(verified) or True)
        send_files(rig.peer, rig.me, collect_files([self.make("a.txt", b"a")]), on_progress=lambda *a: None)
        self.assertEqual(seen, [None])

    def test_writing_stops_when_the_checked_space_runs_out(self) -> None:
        """A sender that announces a small file and then sends far more is stopped."""
        import http.client
        import json
        import ssl

        from ghostblood.nearby.protocol import API

        rig = self.rig()
        usage = namedtuple("U", "total used free")(10**9, 0, 100_000)
        context = ssl.create_default_context()
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with mock.patch("ghostblood.nearby.server.shutil.disk_usage", return_value=usage):
            conn = http.client.HTTPSConnection("127.0.0.1", rig.server.port, context=context, timeout=10)
            body = json.dumps({"info": rig.me.to_wire(), "files": {"f1": FileMeta("f1", "big.bin", 10).to_wire()}})
            conn.request("POST", f"{API}/prepare-upload", body=body, headers={"Content-Type": "application/json"})
            reply = json.loads(conn.getresponse().read())
            conn.close()
            conn = http.client.HTTPSConnection("127.0.0.1", rig.server.port, context=context, timeout=10)
            query = f"sessionId={reply['sessionId']}&fileId=f1&token={reply['files']['f1']}"
            try:
                conn.request("POST", f"{API}/upload?{query}", body=b"x" * 300_000,
                             headers={"Content-Length": "300000"})
                status = conn.getresponse().status
            except (ConnectionError, OSError):
                status = None  # the receiver may close before the whole body is sent
            conn.close()
        self.assertIn(status, (507, None))
        self.assertTrue(rig.finished.wait(5))
        self.assertFalse((rig.inbox / "big.bin").exists())
        self.assertFalse(list(rig.inbox.glob(".ghostblood-incoming-*")))

    def test_existing_file_and_lookalike_folder_are_untouched(self) -> None:
        rig = self.rig()
        rig.inbox.mkdir(parents=True)
        (rig.inbox / "a.txt").write_bytes(b"mine")
        lookalike = rig.inbox / ".ghostblood-incoming-mine"
        lookalike.mkdir()
        (lookalike / "keep.txt").write_bytes(b"keep")
        send_files(rig.peer, rig.me, collect_files([self.make("a.txt", b"theirs")]), on_progress=lambda *a: None)
        self.assertEqual((rig.inbox / "a.txt").read_bytes(), b"mine")
        self.assertEqual((rig.inbox / "a (1).txt").read_bytes(), b"theirs")
        self.assertEqual((lookalike / "keep.txt").read_bytes(), b"keep")


class PlainTextTests(unittest.TestCase):
    def test_device_names_render_as_plain_text(self) -> None:
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from ghostblood import transfer_page

        QApplication.instance() or QApplication([])
        src = Path(transfer_page.__file__).read_text(encoding="utf-8")
        self.assertIn("self.approval_label.setTextFormat(Qt.TextFormat.PlainText)", src)
        self.assertIn("self.status.setTextFormat(Qt.TextFormat.PlainText)", src)


if __name__ == "__main__":
    unittest.main()
