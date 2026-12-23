from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from ghostblood.nearby.client import (
    Busy, Cancelled, Declined, TransferError, collect_files, fetch_info, send_files,
)
from ghostblood.nearby.discovery import Discovery
from ghostblood.nearby.identity import load_or_create_identity
from ghostblood.nearby.protocol import API, DeviceInfo, FileMeta, safe_relative_name
from ghostblood.nearby.server import ReceiveServer


class Rig:
    """A receiving server and a sender identity on loopback."""

    def __init__(self, root: Path, approve=lambda sender, files, **_: True, port: int = 0) -> None:
        self.root = root
        self.inbox = root / "inbox"
        self.receiver_id = load_or_create_identity(root / "receiver", "Receiver PC")
        self.sender_id = load_or_create_identity(root / "sender", "Sender PC")
        self.events: list[tuple[str, str]] = []
        self.progress: list[int] = []
        self.finished = threading.Event()
        self.server = ReceiveServer(
            self.receiver_id,
            lambda: DeviceInfo(self.receiver_id.alias, self.receiver_id.fingerprint, self.server.port),
            lambda: self.inbox,
            approve,
            on_progress=lambda session, meta, received: self.progress.append(received),
            on_session_end=self._ended,
            port=port,
            host="127.0.0.1",
        )
        self.server.start()
        self.peer = DeviceInfo(
            "Receiver PC", self.receiver_id.fingerprint, self.server.port, address="127.0.0.1"
        )
        self.me = DeviceInfo(self.sender_id.alias, self.sender_id.fingerprint, 53317)

    def _ended(self, session, outcome) -> None:
        self.events.append((session.id, outcome))
        self.finished.set()

    def close(self) -> None:
        self.server.stop()


class NearbyTransferTests(unittest.TestCase):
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

    def test_identity_is_stable_and_private_key_is_not_world_readable(self) -> None:
        first = load_or_create_identity(self.root / "id", "A")
        second = load_or_create_identity(self.root / "id", "A")
        self.assertEqual(first.fingerprint, second.fingerprint)
        self.assertEqual(len(first.fingerprint), 64)
        import os, sys
        if sys.platform != "win32":
            self.assertEqual(os.stat(first.key_path).st_mode & 0o077, 0)

    def test_files_and_folders_arrive_with_their_contents(self) -> None:
        rig = self.rig()
        a = self.make("a.txt", b"hello")
        b = self.make("album/one.bin", b"x" * 700_000)
        c = self.make("album/sub/two.txt", b"two")
        files = collect_files([a, self.root / "src" / "album"])
        send_files(rig.peer, rig.me, files, on_progress=lambda m, s, t: None)
        self.assertTrue(rig.finished.wait(5))
        self.assertEqual(rig.events[0][1], "complete")
        self.assertEqual((rig.inbox / "a.txt").read_bytes(), b"hello")
        self.assertEqual((rig.inbox / "album" / "one.bin").read_bytes(), b"x" * 700_000)
        self.assertEqual((rig.inbox / "album" / "sub" / "two.txt").read_bytes(), b"two")
        self.assertTrue(rig.progress)
        self.assertEqual([p.name for p in rig.inbox.glob(".ghostblood-incoming-*")], [])

    def test_the_receiver_can_decline(self) -> None:
        rig = self.rig(approve=lambda sender, files, **_: False)
        with self.assertRaises(Declined):
            send_files(rig.peer, rig.me, collect_files([self.make("a.txt", b"x")]))
        self.assertFalse((rig.inbox / "a.txt").exists())

    def test_the_receiver_sees_who_sends_what_before_anything_is_written(self) -> None:
        seen = []

        def approve(sender, files, **_):
            seen.append((sender.alias, [f.file_name for f in files], list((self.root / "inbox").glob("*"))))
            return True

        rig = self.rig(approve=approve)
        send_files(rig.peer, rig.me, collect_files([self.make("pic.jpg", b"jpg")]))
        self.assertTrue(rig.finished.wait(5))
        self.assertEqual(seen[0][0], "Sender PC")
        self.assertEqual(seen[0][1], ["pic.jpg"])
        self.assertEqual(seen[0][2], [])

    def test_a_device_whose_announced_fingerprint_differs_is_still_reachable(self) -> None:
        # Real LocalSend devices do not always announce their certificate hash.
        rig = self.rig()
        other = DeviceInfo("Receiver PC", "0" * 64, rig.server.port, address="127.0.0.1")
        sent = send_files(other, rig.me, collect_files([self.make("a.txt", b"x")]))
        self.assertEqual(len(sent), 1)
        self.assertTrue(rig.finished.wait(5))

    def _raw_upload(self, rig, body: bytes, headers: list[tuple[str, str]], announced_size: int):
        import http.client
        import json as _json
        import ssl

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        offer = {"info": rig.me.to_wire(),
                 "files": {"f1": {"id": "f1", "fileName": "raw.bin", "size": announced_size, "fileType": "x/y"}}}
        first = http.client.HTTPSConnection("127.0.0.1", rig.server.port, context=context)
        first.request("POST", f"{API}/prepare-upload", body=_json.dumps(offer), headers={"Content-Type": "application/json"})
        reply = _json.loads(first.getresponse().read())
        query = f"sessionId={reply['sessionId']}&fileId=f1&token={reply['files']['f1']}"
        second = http.client.HTTPSConnection("127.0.0.1", rig.server.port, context=context)
        second.putrequest("POST", f"{API}/upload?{query}")
        for name, value in headers:
            second.putheader(name, value)
        second.endheaders(body)
        return second.getresponse().status

    def test_chunked_uploads_and_a_different_announced_size_are_accepted(self) -> None:
        rig = self.rig()
        body = b"5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n"
        status = self._raw_upload(rig, body, [("Transfer-Encoding", "chunked")], announced_size=999)
        self.assertEqual(status, 200)
        self.assertEqual((rig.inbox / "raw.bin").read_bytes(), b"hello world")

    def test_a_length_that_does_not_match_what_was_announced_is_still_taken(self) -> None:
        rig = self.rig()
        status = self._raw_upload(rig, b"abc", [("Content-Length", "3")], announced_size=10)
        self.assertEqual(status, 200)
        self.assertEqual((rig.inbox / "raw.bin").read_bytes(), b"abc")

    def test_cancelling_while_the_other_person_is_deciding_returns_at_once(self) -> None:
        gate = threading.Event()
        rig = self.rig(approve=lambda sender, files, **_: gate.wait(10) or True)
        cancel = threading.Event()
        threading.Timer(0.4, cancel.set).start()
        started = time.time()
        with self.assertRaises(Cancelled):
            send_files(rig.peer, rig.me, collect_files([self.make("a.txt", b"x")]), cancel=cancel)
        self.assertLess(time.time() - started, 3)
        gate.set()

    def test_both_announcement_names_are_sent_and_understood(self) -> None:
        wire = DeviceInfo("Me", "aa" * 32).to_wire(announce=True)
        self.assertTrue(wire["announce"] and wire["announcement"])
        asked = []
        discovery = Discovery(lambda: DeviceInfo("Me", "aa" * 32), on_announce=asked.append)
        older = DeviceInfo("Old phone", "bb" * 32).to_wire()
        older["announcement"] = True  # the older name only
        discovery.handle_datagram(json.dumps(older).encode(), "192.168.1.30")
        self.assertEqual(len(asked), 1)

    def test_a_file_is_put_in_place_even_if_the_first_tries_fail(self) -> None:
        from unittest import mock

        from ghostblood.nearby import server as module

        source, target = self.make("held.bin", b"data"), self.root / "out.bin"
        real = Path.replace
        calls = {"n": 0}

        def flaky(self_path, destination):
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError("held by antivirus")
            return real(self_path, destination)

        with mock.patch.object(Path, "replace", flaky), mock.patch.object(module.time, "sleep"):
            module.put_in_place(source, target)
        self.assertEqual(target.read_bytes(), b"data")

    def test_a_second_sender_is_told_the_device_is_busy(self) -> None:
        gate = threading.Event()
        rig = self.rig(approve=lambda sender, files, **_: gate.wait(10) or True)
        first_error = []

        def first() -> None:
            try:
                send_files(rig.peer, rig.me, collect_files([self.make("a.txt", b"x")]))
            except TransferError as exc:
                first_error.append(exc)

        thread = threading.Thread(target=first)
        thread.start()
        time.sleep(0.5)
        with self.assertRaises(Busy):
            send_files(rig.peer, rig.me, collect_files([self.make("b.txt", b"y")]))
        gate.set()
        thread.join(10)
        self.assertEqual(first_error, [])
        self.assertTrue((rig.inbox / "a.txt").exists())

    def test_cancelling_midway_leaves_no_file_behind(self) -> None:
        rig = self.rig()
        big = self.make("big.bin", b"z" * 12_000_000)
        cancel = threading.Event()
        with self.assertRaises(Cancelled):
            send_files(
                rig.peer, rig.me, collect_files([big]),
                on_progress=lambda m, sent, total: cancel.set() if sent > 1_000_000 else None,
                cancel=cancel,
            )
        self.assertTrue(rig.finished.wait(5))
        self.assertFalse((rig.inbox / "big.bin").exists())
        time.sleep(0.2)
        self.assertEqual(list(rig.inbox.glob(".ghostblood-incoming-*")), [])

    def test_same_names_are_kept_not_overwritten(self) -> None:
        rig = self.rig()
        path = self.make("a.txt", b"first")
        send_files(rig.peer, rig.me, collect_files([path]))
        rig.finished.wait(5); rig.finished.clear()
        path.write_bytes(b"second")
        send_files(rig.peer, rig.me, collect_files([path]))
        rig.finished.wait(5)
        self.assertEqual((rig.inbox / "a.txt").read_bytes(), b"first")
        self.assertEqual((rig.inbox / "a (1).txt").read_bytes(), b"second")

    def test_a_damaged_file_is_refused_when_a_checksum_is_given(self) -> None:
        rig = self.rig()
        files = collect_files([self.make("a.txt", b"payload")])
        files[0].meta.sha256 = "0" * 64
        with self.assertRaises(TransferError):
            send_files(rig.peer, rig.me, files)
        self.assertFalse((rig.inbox / "a.txt").exists())

    def test_unsafe_names_never_leave_the_receive_folder(self) -> None:
        for bad in ("../evil.txt", "a/../../evil.txt", "/etc/passwd", "C:\\\\Windows\\\\x.dll", "..\\\\evil.txt"):
            self.assertIsNone(safe_relative_name(bad), bad)
        self.assertEqual(safe_relative_name("album/a:b.txt"), ["album", "a_b.txt"])
        self.assertEqual(safe_relative_name("con.txt"), ["_con.txt"])
        rig = self.rig()
        path = self.make("a.txt", b"x")
        files = collect_files([path])
        files[0].meta.file_name = "../evil.txt"
        with self.assertRaises(TransferError):
            send_files(rig.peer, rig.me, files)
        self.assertFalse((self.root / "evil.txt").exists())

    def test_uploads_need_the_session_and_token_from_the_approval(self) -> None:
        import http.client, ssl
        rig = self.rig(approve=lambda sender, files, **_: True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        connection = http.client.HTTPSConnection("127.0.0.1", rig.server.port, context=context)
        connection.request("POST", f"{API}/upload?sessionId=nope&fileId=x&token=y", body=b"abc")
        self.assertEqual(connection.getresponse().status, 403)
        self.assertFalse(rig.inbox.exists() and any(rig.inbox.iterdir()))

    def test_a_device_can_be_added_by_address(self) -> None:
        rig = self.rig()
        info = fetch_info("127.0.0.1", rig.server.port)
        self.assertIsNotNone(info)
        self.assertEqual(info.alias, "Receiver PC")
        self.assertEqual(info.fingerprint, rig.receiver_id.fingerprint)
        self.assertIsNone(fetch_info("127.0.0.1", 9))


class DiscoveryTests(unittest.TestCase):
    def test_announcements_add_peers_and_ignore_ourselves(self) -> None:
        me = DeviceInfo("Me", "aa" * 32)
        asked = []
        discovery = Discovery(lambda: me, on_announce=asked.append)
        other = DeviceInfo("Phone", "bb" * 32).to_wire(announce=True)
        discovery.handle_datagram(json.dumps(other).encode(), "192.168.1.20")
        discovery.handle_datagram(json.dumps(me.to_wire(announce=True)).encode(), "192.168.1.5")
        discovery.handle_datagram(b"not json", "192.168.1.9")
        discovery.handle_datagram(json.dumps({"alias": "x"}).encode(), "192.168.1.9")
        peers = discovery.peers()
        self.assertEqual([(p.alias, p.address) for p in peers], [("Phone", "192.168.1.20")])
        self.assertEqual(len(asked), 1)

    def test_two_devices_find_each_other_over_multicast(self) -> None:
        port = 53999
        a = Discovery(lambda: DeviceInfo("A", "aa" * 32), port=port, loopback=True)
        b = Discovery(lambda: DeviceInfo("B", "bb" * 32), port=port, loopback=True)
        try:
            if not (a.start() and b.start()):
                self.skipTest("multicast is not available here")
            a.announce()
            deadline = time.time() + 4
            while time.time() < deadline and not (a.peers() and b.peers()):
                time.sleep(0.1)
            if not (a.peers() and b.peers()):
                self.skipTest("multicast loopback is not delivered in this environment")
            self.assertEqual(a.peers()[0].alias, "B")
        finally:
            a.stop(); b.stop()

    def test_a_device_stays_listed_while_it_answers_and_goes_after_three_misses(self) -> None:
        from unittest import mock

        from ghostblood.nearby import discovery as module

        events: list[str] = []
        discovery = Discovery(lambda: DeviceInfo("Me", "aa" * 32), on_event=events.append)
        phone = DeviceInfo("Phone", "bb" * 32, address="192.168.1.20")
        discovery.add_peer(phone)
        phone.last_seen -= 3600  # not heard from for an hour
        with mock.patch.object(module, "probe_peer", return_value=True):
            discovery._maintain()
        self.assertEqual(len(discovery.peers()), 1)  # it still answers
        phone.last_seen -= 3600
        with mock.patch.object(module, "probe_peer", return_value=False):
            discovery._maintain()
            discovery._maintain()
            self.assertEqual(len(discovery.peers()), 1)
            discovery._maintain()
        self.assertEqual(discovery.peers(), [])
        self.assertTrue(any("stopped answering" in text for text in events))

    def test_an_announcement_is_answered_with_a_register_call(self) -> None:
        from unittest import mock

        from ghostblood.nearby import discovery as module

        me = DeviceInfo("Me", "aa" * 32)
        discovery = Discovery(lambda: me)
        phone = DeviceInfo("Phone", "bb" * 32, address="192.168.1.20")
        with mock.patch.object(module, "register_with", return_value=True) as register:
            discovery._reply(phone)
        register.assert_called_once_with(phone, me, None)


class ListenOnlyTests(unittest.TestCase):
    def test_a_listener_that_is_not_receiving_is_visible_but_refuses_files(self) -> None:
        import http.client
        import ssl
        import tempfile

        from ghostblood.nearby.identity import load_or_create_identity
        from ghostblood.nearby.protocol import API
        from ghostblood.nearby.server import ReceiveServer

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            identity = load_or_create_identity(root / "id", "Quiet PC")
            events: list[str] = []
            server = ReceiveServer(
                identity, lambda: DeviceInfo("Quiet PC", identity.fingerprint, 0), lambda: root / "in",
                lambda *_: True, on_event=events.append, accepting=False, port=0, host="127.0.0.1",
            )
            server.start()
            try:
                context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
                connection = http.client.HTTPSConnection("127.0.0.1", server.port, context=context)
                connection.request("GET", f"{API}/info")
                self.assertEqual(connection.getresponse().status, 200)
                offer = {"info": DeviceInfo("Phone", "cc" * 32).to_wire(),
                         "files": {"1": {"id": "1", "fileName": "a.txt", "size": 1, "fileType": "text/plain"}}}
                connection = http.client.HTTPSConnection("127.0.0.1", server.port, context=context)
                connection.request("POST", f"{API}/prepare-upload", body=json.dumps(offer),
                                   headers={"Content-Type": "application/json"})
                self.assertEqual(connection.getresponse().status, 403)
                self.assertTrue(any("switched off" in text for text in events))
                server.accepting = True
            finally:
                server.stop()


if __name__ == "__main__":
    unittest.main()
