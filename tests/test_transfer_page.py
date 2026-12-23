from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QSettings
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("PySide6 is required for transfer page tests") from exc

from ghostblood.nearby.protocol import DeviceInfo
from ghostblood.paths import AppPaths
from ghostblood.transfer_controller import TransferController
from ghostblood.unlocks import ALL_UNLOCK_BITS
from ghostblood.window import GhostbloodWindow

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def wait_for(predicate, ms: int = 8000) -> bool:
    waited = 0
    while waited < ms:
        if predicate():
            return True
        QTest.qWait(50)
        waited += 50
    return predicate()


class TransferPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        import gc

        gc.collect()
        cls.app.sendPostedEvents(None, 16)  # QEvent.DeferredDelete: let earlier windows finish dying
        cls.app.processEvents()

    def setUp(self) -> None:
        self._settle()
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        for name in ("settings", "history", "profiles", "temporary", "logs", "site-sessions"):
            (root / name).mkdir(parents=True, exist_ok=True)
        (root / "history" / "download-history.json").write_text(
            json.dumps({"completed": [], "cancelled": [], "failed": []}), encoding="utf-8"
        )
        paths = AppPaths(
            app_data=root, settings=root / "settings", history=root / "history",
            profiles=root / "profiles", temporary=root / "temporary", logs=root / "logs",
            site_sessions=root / "site-sessions", runtime=root / "runtime",
            runtime_profiles=root / "runtime" / "profiles", runtime_tools=root / "runtime" / "tools",
            packaged_data=PROJECT_ROOT / "data", packaged_ost=PROJECT_ROOT / "data" / "ost",
        )
        self.root = root
        self.settings = QSettings(str(root / "settings" / "ghostblood.ini"), QSettings.Format.IniFormat)
        self.window = GhostbloodWindow(paths, self.settings)
        self.window._unlock_mask = ALL_UNLOCK_BITS
        self.home = self.window.pages["home"]
        self.home.set_unlock_mask(ALL_UNLOCK_BITS)
        self.window.show()
        self.inbox = root / "inbox"
        self.window.transfer.set_receive_folder(self.inbox)
        self.home.transfer_panel.set_folder(self.inbox)

    @classmethod
    def _settle(cls) -> None:
        # Earlier test modules leave windows waiting to be destroyed; Qt crashes
        # when the next window restyles the application around them.
        import gc

        for _ in range(3):
            gc.collect()
            cls.app.sendPostedEvents(None, 16)  # QEvent.DeferredDelete
            cls.app.processEvents()

    def tearDown(self) -> None:
        self.window.transfer.shutdown()
        self.window.close()
        self.window.deleteLater()
        self._settle()

    def test_page_shows_and_receiving_starts_off(self) -> None:
        self.home.set_mode("transfer")
        panel = self.home.transfer_panel
        self.assertTrue(panel.isVisible())
        self.assertFalse(panel.receive_badge.isVisible())
        self.assertFalse(self.window.transfer.receiving())
        self.assertFalse(panel.send_button.isEnabled())
        self.assertTrue(panel.empty_note.isVisible())
        panel.receive_toggle.setChecked(True)
        self.assertTrue(self.window.transfer.receiving())
        self.assertTrue(panel.receive_badge.isVisible())
        panel.receive_toggle.setChecked(False)
        self.assertFalse(self.window.transfer.receiving())
        self.assertTrue(panel.receive_badge.isHidden())
        self.home.set_mode("download")
        self.assertFalse(panel.isVisible())

    def test_send_to_this_window_after_accept(self) -> None:
        self.home.set_mode("transfer")
        panel = self.home.transfer_panel
        panel.receive_toggle.setChecked(True)
        sender = TransferController(
            QSettings(str(self.root / "sender.ini"), QSettings.Format.IniFormat),
            self.root / "sender-id", self.root / "sender-inbox",
        )
        self.addCleanup(sender.shutdown)
        source = self.root / "hello.txt"
        source.write_text("hello nearby", encoding="utf-8")
        peer = DeviceInfo("This PC", self.window.transfer._me().fingerprint, 53317, address="127.0.0.1")
        results: list[tuple[bool, str]] = []
        sender.transfer_finished.connect(lambda _l, ok, msg: results.append((ok, msg)))
        self.assertTrue(sender.send(peer, [source]))
        self.assertTrue(wait_for(panel.approval_visible))
        self.assertIn("hello.txt", panel.approval_label.text())
        panel.accept_button.click()
        self.assertTrue(wait_for(lambda: bool(results)))
        self.assertTrue(results[0][0], results[0][1])
        self.assertEqual((self.inbox / "hello.txt").read_text(encoding="utf-8"), "hello nearby")

    def test_declining_sends_nothing(self) -> None:
        self.home.set_mode("transfer")
        panel = self.home.transfer_panel
        panel.receive_toggle.setChecked(True)
        sender = TransferController(
            QSettings(str(self.root / "sender.ini"), QSettings.Format.IniFormat),
            self.root / "sender-id", self.root / "sender-inbox",
        )
        self.addCleanup(sender.shutdown)
        source = self.root / "no.txt"
        source.write_text("x", encoding="utf-8")
        peer = DeviceInfo("This PC", self.window.transfer._me().fingerprint, 53317, address="127.0.0.1")
        results: list[tuple[bool, str]] = []
        sender.transfer_finished.connect(lambda _l, ok, msg: results.append((ok, msg)))
        sender.send(peer, [source])
        self.assertTrue(wait_for(panel.approval_visible))
        panel.decline_button.click()
        self.assertTrue(wait_for(lambda: bool(results)))
        self.assertFalse(results[0][0])
        self.assertFalse((self.inbox / "no.txt").exists())

    def test_drop_needs_a_selected_device(self) -> None:
        self.home.set_mode("transfer")
        panel = self.home.transfer_panel
        self.assertFalse(panel.request_send([self.root / "x"]))
        self.assertIn("Choose a device", panel.status.text())

    def test_server_view_lists_downloads_and_uploads(self) -> None:
        try:
            from tests.test_servers import FtpFixture, PASSWORD, USER
        except unittest.SkipTest:
            self.skipTest("server test dependencies missing")
        from ghostblood.servers.sites import SavedSite

        remote = self.root / "remote"
        (remote / "pics").mkdir(parents=True)
        (remote / "pics" / "a.txt").write_text("alpha", encoding="utf-8")
        (remote / "top.txt").write_text("top", encoding="utf-8")
        fixture = FtpFixture(remote)
        self.addCleanup(fixture.close)
        self.home.set_mode("transfer")
        panel = self.home.transfer_panel
        servers = self.window.servers
        saved = servers.save_site(SavedSite("Test box", "ftp", "127.0.0.1", fixture.port, USER))
        self.assertEqual(panel.place.count(), 3)  # nearby, the server, add
        panel.receive_toggle.setChecked(True)
        panel.select_place(saved.id)
        self.assertTrue(panel.receive_badge.isVisible())  # receiving stays visible while browsing
        servers.open_site(saved, PASSWORD)
        self.assertTrue(wait_for(lambda: panel.remote_list.count() == 2))
        self.assertTrue(panel.remote_list.isVisible())
        self.assertFalse(panel.devices.isVisible())
        # open the folder with a double click, then go back up
        panel.remote_list.row_opened.emit(panel.remote_list.item(0))
        self.assertTrue(wait_for(lambda: panel.remote_list.count() == 2 and panel.remote_list.item(0).text().startswith("..")))
        panel.remote_list.setCurrentRow(1)
        panel.remote_list.item(1).setSelected(True)
        self.assertTrue(panel.get_button.isEnabled())
        folder = self.root / "downloads"
        folder.mkdir()
        panel.set_local_dir(folder)  # downloads land in the folder shown on the left
        done: list[tuple[bool, str]] = []
        servers.finished.connect(lambda ok, msg: done.append((ok, msg)))
        panel.get_button.click()
        self.assertTrue(wait_for(lambda: bool(done)))
        self.assertTrue(done[0][0], done[0][1])
        self.assertEqual((folder / "a.txt").read_text(encoding="utf-8"), "alpha")
        mine = self.root / "mine.txt"
        mine.write_text("uploaded", encoding="utf-8")
        done.clear()
        panel.upload_requested.emit([mine], "rename")
        self.assertTrue(wait_for(lambda: bool(done)))
        self.assertEqual((remote / "pics" / "mine.txt").read_text(encoding="utf-8"), "uploaded")
        panel.select_place("nearby")
        self.assertTrue(panel.devices.isVisible())

    def make_receiver(self):
        receiver = TransferController(
            QSettings(str(self.root / "receiver.ini"), QSettings.Format.IniFormat),
            self.root / "receiver-id", self.root / "receiver-inbox",
        )
        self.addCleanup(receiver.shutdown)
        receiver.set_receive_folder(self.root / "receiver-inbox")
        self.assertTrue(receiver.set_receiving(True))
        return receiver

    def test_nearby_unverified_sender_is_asked_for_every_send(self) -> None:
        """GB-009: a grant keyed on the sender's claimed fingerprint no longer skips the prompt."""
        receiver = self.make_receiver()
        asked: list[str] = []

        def ask(who, what, fingerprint):
            asked.append(what)
            receiver.answer_approval(True, "session")

        receiver.approval_requested.connect(ask)
        sender = self.window.transfer
        peer = DeviceInfo("Receiver", receiver._me().fingerprint, 53317, address="127.0.0.1")
        files = []
        for n in range(3):
            f = self.root / f"clip{n}.txt"
            f.write_text(f"clip {n}", encoding="utf-8")
            files.append(f)
        results: list[tuple[bool, list]] = []
        for f in files:  # a queue: the later sends wait for the earlier ones
            self.assertTrue(sender.send(peer, [f], lambda ok, arrived: results.append((ok, arrived))))
        self.assertTrue(wait_for(lambda: len(results) == 3, 20000))
        self.assertTrue(all(ok for ok, _ in results))
        self.assertEqual(len(asked), 3)  # the identity is not proven, so each send is asked
        self.assertEqual(sorted(p.name for p in (self.root / "receiver-inbox").iterdir()),
                         ["clip0.txt", "clip1.txt", "clip2.txt"])
        # turning receiving off ends the grant
        receiver.set_receiving(False)
        receiver.set_receiving(True)
        self.assertEqual(receiver._grants, set())

    def test_always_trust_is_saved_as_name_and_fingerprint_only(self) -> None:
        receiver = self.make_receiver()
        receiver.approval_requested.connect(lambda *a: receiver.answer_approval(True, "always"))
        sender = self.window.transfer
        peer = DeviceInfo("Receiver", receiver._me().fingerprint, 53317, address="127.0.0.1")
        f = self.root / "t.txt"
        f.write_text("t", encoding="utf-8")
        results: list = []
        sender.send(peer, [f], lambda ok, arrived: results.append(ok))
        self.assertTrue(wait_for(lambda: bool(results)))
        trusted = receiver.trusted()
        self.assertEqual(list(trusted.values()), [sender.alias()])
        raw = str(receiver.settings.value("transfer/trusted_devices"))
        self.assertNotIn("address", raw.lower())
        receiver.forget_device(next(iter(trusted)))
        self.assertEqual(receiver.trusted(), {})

    def test_send_after_download_to_server_removes_local_copy_only_when_asked(self) -> None:
        try:
            from tests.test_servers import FtpFixture, PASSWORD, USER
        except unittest.SkipTest:
            self.skipTest("server test dependencies missing")
        from ghostblood.servers.sites import SavedSite

        remote = self.root / "remote"
        remote.mkdir()
        fixture = FtpFixture(remote)
        self.addCleanup(fixture.close)
        window = self.window
        saved = window.servers.save_site(SavedSite("Box", "ftp", "127.0.0.1", fixture.port, USER))
        window.servers.remember_for_run(saved.id, PASSWORD)
        rule = {"kind": "site", "id": saved.id, "name": "Box"}
        # no rule: nothing is sent
        keep = self.root / "keep.txt"
        keep.write_text("keep", encoding="utf-8")
        window._note_download_success(str(keep))
        QTest.qWait(300)
        self.assertEqual(list(remote.iterdir()), [])
        # rule on, removal off: the copy stays
        window.set_after_download_rule(rule)
        window._note_download_success(str(keep))
        self.assertTrue(wait_for(lambda: (remote / "keep.txt").exists()))
        self.assertTrue(keep.exists())
        # removal on: the local file goes only after it arrived
        window.settings.setValue("transfer/remove_after_send", True)
        gone = self.root / "gone.txt"
        gone.write_text("gone", encoding="utf-8")
        window._note_download_success(str(gone))
        self.assertTrue(wait_for(lambda: not gone.exists()))
        self.assertEqual((remote / "gone.txt").read_text(encoding="utf-8"), "gone")
        # a failing send never deletes anything
        window.servers.remember_for_run(saved.id, "wrong-password")
        window.servers._bg_thread = None
        stay = self.root / "stay.txt"
        stay.write_text("stay", encoding="utf-8")
        window._note_download_success(str(stay))
        QTest.qWait(1500)
        self.assertTrue(stay.exists())

    def test_sends_share_the_queue_rows_and_can_be_returned_or_removed(self) -> None:
        window = self.window
        started: list[int] = []
        stopped: list[int] = []
        window._start_job = lambda job: started.append(job.key)  # no real network here
        window._stop_backends = lambda: stopped.append(1)
        a, b = self.root / "a.mp4", self.root / "b.mp4"
        for f in (a, b):
            f.write_bytes(b"x" * 10)
        target = {"kind": "device", "id": "abc", "name": "Phone"}
        window._send_outputs([a], target, False)
        window._send_outputs([b], target, False)
        self.assertEqual(len(started), 1)  # one at a time, in order
        first = window._sending_job()
        self.assertTrue(first.key < 0)
        window._send_progress(5, 10)
        rows = window._send_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["percent"], 50.0)
        self.assertEqual(rows[0]["kind"], "send")
        self.assertTrue(rows[0]["can_return"])  # another file is waiting
        self.assertIn("a.mp4", rows[0]["title"])
        self.assertIn("2 sending", window._outbox_summary())
        # the same card the downloads use shows the row and offers its choices
        card = self.home.parallel_card
        card.set_rows(rows)
        self.assertEqual(card.row_count(), 1)
        # Return to queue: stops it, it goes to the back, the next file starts
        window._parallel_row_action(first.key, "return")
        self.assertEqual(stopped, [1])
        wait_for(lambda: len(started) == 2, 2000)
        self.assertEqual(len(started), 2)
        second = window._sending_job()
        self.assertNotEqual(second.key, first.key)
        self.assertEqual(sorted(j.state for j in window._outbox()), ["sending", "waiting"])
        self.assertIs(window._outbox()[-1], first)  # the returned file went to the back
        # nothing is waiting behind the running one now except the returned file
        window._parallel_row_action(second.key, "remove")
        wait_for(lambda: len(started) == 3, 2000)
        self.assertEqual(len(started), 3)  # the returned file starts again
        last = window._sending_job()
        self.assertIs(last, first)
        self.assertFalse(window._send_rows()[0]["can_return"])  # alone: only Remove makes sense
        window._parallel_row_action(last.key, "remove")
        self.assertEqual(window._outbox(), [])

    def test_sent_files_are_marked_in_recently_downloaded(self) -> None:
        window = self.window
        clip = self.root / "clip.mp4"
        clip.write_bytes(b"12345")
        window._note_download_success(str(clip))
        window._start_job = lambda job: None
        window._send_outputs([clip], {"kind": "device", "id": "x", "name": "Phone"}, False)
        job = window._sending_job()
        window._finish_job(job, job.attempt, True, [clip])
        panel = self.home.transfer_panel
        panel.local_source.setCurrentIndex(1)
        panel.local_source.activated.emit(1)
        self.assertIn("sent to Phone", panel.local_list.item(0).text())
        self.assertTrue(clip.exists())

    def test_location_step_offers_the_after_download_choice(self) -> None:
        from ghostblood.download_location import DownloadLocationPlan

        window, home = self.window, self.home
        plan = DownloadLocationPlan(
            source_url="https://test.example/media", media_mode="video",
            destination_directory=self.root,
        )
        home.begin_download_location_step(plan)
        QTest.qWait(450)
        button = home.folder_picker.after_button
        self.assertTrue(button.isVisible())
        self.assertEqual(button.text(), "After: keep here")
        self.assertLess(button.geometry().right(), home.folder_picker.cancel_button.geometry().left())
        self.assertGreater(button.geometry().left(), home.folder_picker.browser_toggle.geometry().right())
        window.set_after_download_rule({"kind": "device", "id": "abc", "name": "Phone"})
        self.assertEqual(button.text(), "After: send to Phone")
        window.set_after_download_rule(None)
        self.assertEqual(button.text(), "After: keep here")
        # without Transfer unlocked the choice does not exist
        window._unlock_mask = 0
        home.set_unlock_mask(0)
        self.assertTrue(button.isHidden())

    def test_completion_card_offers_send_only_when_transfer_is_unlocked(self) -> None:
        card = self.home.download_complete
        done = self.root / "video.mp4"
        done.write_bytes(b"x")
        self.home.show_download_complete(done)
        self.assertTrue(card.send_button.isVisible())
        self.home.hide_download_complete()
        QTest.qWait(600)
        self.home.set_unlock_mask(0)
        self.home.show_download_complete(done)
        self.assertFalse(card.send_button.isVisible())

    def test_left_pane_browses_folders_and_sends_the_selection(self) -> None:
        self.home.set_mode("transfer")
        panel = self.home.transfer_panel
        top = self.root / "stuff"
        (top / "inner").mkdir(parents=True)
        (top / "a.txt").write_text("a", encoding="utf-8")
        (top / "inner" / "b.txt").write_text("b", encoding="utf-8")
        (top / ".hidden").write_text("h", encoding="utf-8")
        panel.set_local_dir(top)
        names = [panel.local_list.item(i).text() for i in range(panel.local_list.count())]
        self.assertTrue(names[0].startswith(".."))
        self.assertEqual(names[1], "inner")  # folders first
        self.assertTrue(names[2].startswith("a.txt"))
        self.assertEqual(len(names), 3)  # hidden files are not listed
        moved: list[str] = []
        panel.local_dir_changed.connect(moved.append)
        panel.local_list.row_opened.emit(panel.local_list.item(1))
        self.assertEqual(panel.local_dir(), top / "inner")
        self.assertEqual(moved, [str(top / "inner")])
        panel.local_list.row_opened.emit(panel.local_list.item(0))  # up
        self.assertEqual(panel.local_dir(), top)
        # nothing to send until something is selected and a device chosen
        self.assertFalse(panel.send_button.isEnabled())
        panel.local_list.item(2).setSelected(True)
        self.assertEqual([p.name for p in panel.selected_local()], ["a.txt"])
        self.assertFalse(panel.send_button.isEnabled())  # still no device
        from ghostblood.nearby.protocol import DeviceInfo

        panel.set_devices([DeviceInfo("Phone", "aa" * 32, 53317, address="10.0.0.2")])
        panel.select_first()
        self.assertTrue(panel.send_button.isEnabled())
        sent = []
        panel.send_requested.connect(lambda peer, paths: sent.append((peer.alias, [p.name for p in paths])))
        panel.send_button.click()
        self.assertEqual(sent, [("Phone", ["a.txt"])])

    def test_queue_lists_transfers_and_clears_the_finished_ones(self) -> None:
        self.home.set_mode("transfer")
        panel = self.home.transfer_panel
        panel.queue_progress("to", "Phone", "a.pdf", 50, 100)
        panel.queue_progress("from", "Box", "b.csv", 100, 100, "ftp://box")
        self.assertEqual(panel.queue_count(), 2)
        self.assertIn("(2)", panel.queue_title.text())
        rows = {r["name"]: r for r in panel.queue_rows()}
        self.assertEqual((rows["a.pdf"]["state"], rows["a.pdf"]["percent"]), ("active", 50))
        self.assertEqual(rows["b.csv"]["state"], "done")
        panel.queue_finish("Phone", False, "Sending was cancelled.")
        self.assertEqual({r["name"]: r["status"] for r in panel.queue_rows()}["a.pdf"], "Cancelled")
        panel.clear_completed()
        self.assertEqual(panel.queue_count(), 0)

    def test_nearby_lists_devices_only_and_server_mode_has_download(self) -> None:
        self.home.set_mode("transfer")
        panel = self.home.transfer_panel
        self.assertTrue(panel.nearby_button.isChecked())
        self.assertEqual(panel.get_button.text(), "← Receive")
        self.assertTrue(panel.get_button.isEnabled())
        panel.get_button.click()  # the button turns receiving on
        self.assertTrue(self.window.transfer.receiving())
        self.assertEqual(panel.get_button.text(), "Stop receiving")
        panel.get_button.click()
        self.assertFalse(self.window.transfer.receiving())
        # with no saved server the FTP button opens the add-server step instead
        from unittest import mock

        from ghostblood import server_dialogs

        asked = []
        panel.add_server_requested.connect(lambda: asked.append(True))
        with mock.patch.object(server_dialogs.AddServerDialog, "exec", return_value=0):
            panel.server_button.click()
        self.assertEqual(asked, [True])
        self.assertTrue(panel.nearby_button.isChecked())

    def test_recent_downloads_appear_in_the_left_pane(self) -> None:
        self.home.set_mode("transfer")
        panel = self.home.transfer_panel
        clip = self.root / "clip.mp4"
        clip.write_bytes(b"12345")
        self.window._note_download_success(str(clip))
        panel.local_source.setCurrentIndex(1)
        panel.local_source.activated.emit(1)
        self.assertEqual(panel.local_list.count(), 1)
        self.assertTrue(panel.local_list.item(0).text().startswith("clip.mp4"))
        panel.local_list.item(0).setSelected(True)
        self.assertEqual(panel.selected_local(), [clip])

    def test_add_server_dialog_handles_key_files(self) -> None:
        from ghostblood import server_dialogs

        dialog = server_dialogs.AddServerDialog(vault_available=True)
        dialog.show()
        self.assertTrue(dialog.key_file.isVisible())  # SFTP is the first choice
        dialog.host.setText("box.local")
        dialog.user.setText("me")
        dialog.key_file.setText("/home/me/.ssh/id_ed25519")
        self.assertIn("passphrase", dialog.password_label.text().lower())
        site, password = dialog.result_site()
        self.assertEqual((site.protocol, site.port, site.key_file), ("sftp", 22, "/home/me/.ssh/id_ed25519"))
        self.assertIsNone(password)  # nothing is kept unless the box is ticked
        dialog.protocol.setCurrentIndex(dialog.protocol.findData("ftp"))
        self.assertFalse(dialog.key_file.isVisible())
        site, _ = dialog.result_site()
        self.assertEqual((site.protocol, site.port, site.key_file), ("ftp", 21, ""))
        dialog.deleteLater()

    def test_key_file_dialog_and_menu_entry(self) -> None:
        from ghostblood import server_dialogs
        from ghostblood.servers.sites import SavedSite

        site = SavedSite("Box", "sftp", "box.local", 22, "me", key_file="/k", id="s1")
        dialog = server_dialogs.KeyFileDialog(site)
        self.assertEqual(dialog.key_file(), "/k")
        dialog.path.setText("")
        self.assertEqual(dialog.key_file(), "")  # empty means back to the password
        dialog.deleteLater()
        saved = self.window.servers.save_site(SavedSite("Box", "ftp", "127.0.0.1", 21, "me"))
        self.home.set_mode("transfer")
        self.window._choose_ssh_key(saved.id)  # not SFTP: explained, nothing opens
        self.assertIn("SFTP", self.home.transfer_panel.status.text())


if __name__ == "__main__":
    unittest.main()
