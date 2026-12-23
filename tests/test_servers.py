from __future__ import annotations

import errno
import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

try:
    import paramiko
    from pyftpdlib.authorizers import DummyAuthorizer
    from pyftpdlib.handlers import FTPHandler
    from pyftpdlib.servers import FTPServer as ThreadedFTPServer
except ModuleNotFoundError as exc:  # test-only servers
    raise unittest.SkipTest(f"server test dependencies missing: {exc}") from exc

from ghostblood.nearby.identity import load_or_create_identity
from ghostblood.servers.base import AuthFailed, Cancelled, ChangedIdentity, UnknownIdentity
from ghostblood.servers.ftp import FtpSession
from ghostblood.servers.sftp import SftpSession
from ghostblood.servers.sites import SavedSite, SiteStore
from ghostblood.servers.tree import NEWER, OVERWRITE, RENAME, SKIP, download_paths, upload_paths
from ghostblood.servers.trust import TrustStore

USER, PASSWORD = "reliquary", "s3cret!"


class FtpFixture:
    def __init__(self, root: Path, tls_identity=None) -> None:
        root.mkdir(parents=True, exist_ok=True)
        authorizer = DummyAuthorizer()
        authorizer.add_user(USER, PASSWORD, str(root), perm="elradfmwMT")
        if tls_identity is not None:
            from pyftpdlib.handlers import TLS_FTPHandler

            handler = type("H", (TLS_FTPHandler,), {})
            handler.certfile = str(tls_identity.cert_path)
            handler.keyfile = str(tls_identity.key_path)
            handler.tls_control_required = True
            handler.tls_data_required = True
        else:
            handler = type("H", (FTPHandler,), {})
        handler.authorizer = authorizer
        handler.passive_ports = None
        handler.auth_failed_timeout = 0
        from pyftpdlib.ioloop import IOLoop

        self.server = ThreadedFTPServer(("127.0.0.1", 0), handler, ioloop=IOLoop())
        self.port = self.server.address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"timeout": 0.2}, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.server.close_all()


class _SftpHandle(paramiko.SFTPHandle):
    def stat(self):
        return paramiko.SFTPAttributes.from_stat(os.fstat(self.readfile.fileno()))


class _SftpFiles(paramiko.SFTPServerInterface):
    root = ""

    def _real(self, path: str) -> str:
        return os.path.join(self.root, path.lstrip("/"))

    def list_folder(self, path):
        out = []
        for name in os.listdir(self._real(path)):
            attr = paramiko.SFTPAttributes.from_stat(os.stat(os.path.join(self._real(path), name)))
            attr.filename = name
            out.append(attr)
        return out

    def stat(self, path):
        try:
            return paramiko.SFTPAttributes.from_stat(os.stat(self._real(path)))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)

    lstat = stat

    def open(self, path, flags, attr):
        real = self._real(path)
        mode = "rb" if not flags & (os.O_WRONLY | os.O_RDWR) else "wb"
        try:
            f = open(real, mode)
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
        handle = _SftpHandle(flags)
        handle.filename = real
        handle.readfile = f if mode == "rb" else None
        handle.writefile = f if mode == "wb" else None
        if mode == "wb":
            handle.readfile = open(real, "rb")
        return handle

    def remove(self, path):
        try:
            os.remove(self._real(path))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
        return paramiko.SFTP_OK

    # Rename refuses an existing target, like SSH_FXP_RENAME; posix_rename
    # (posix-rename@openssh.com) replaces it in one step and can be switched off.
    posix_rename_enabled = True

    def rename(self, oldpath, newpath):
        if os.path.exists(self._real(newpath)):
            return paramiko.SFTP_FAILURE
        try:
            os.rename(self._real(oldpath), self._real(newpath))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
        return paramiko.SFTP_OK

    def posix_rename(self, oldpath, newpath):
        if not type(self).posix_rename_enabled:
            return paramiko.SFTP_OP_UNSUPPORTED
        try:
            os.replace(self._real(oldpath), self._real(newpath))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
        return paramiko.SFTP_OK

    def mkdir(self, path, attr):
        try:
            os.mkdir(self._real(path))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
        return paramiko.SFTP_OK

    def chattr(self, path, attr):
        try:
            if attr.st_mtime is not None:
                os.utime(self._real(path), (attr.st_atime or attr.st_mtime, attr.st_mtime))
        except OSError as exc:
            return paramiko.SFTPServer.convert_errno(exc.errno)
        return paramiko.SFTP_OK

    def canonicalize(self, path):
        return "/" + path.lstrip("/") if path not in {".", ""} else "/"


class _SshServer(paramiko.ServerInterface):
    authorized_key: paramiko.PKey | None = None

    def check_auth_password(self, username, password):
        ok = username == USER and password == PASSWORD
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def check_auth_publickey(self, username, key):
        ok = username == USER and self.authorized_key is not None and key == self.authorized_key
        return paramiko.AUTH_SUCCESSFUL if ok else paramiko.AUTH_FAILED

    def get_allowed_auths(self, username):
        return "password,publickey"

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED


class SftpFixture:
    def __init__(self, root: Path, authorized_key: paramiko.PKey | None = None) -> None:
        root.mkdir(parents=True, exist_ok=True)
        self.authorized_key = authorized_key
        self.host_key = paramiko.RSAKey.generate(2048)
        self.listener = socket.socket()
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(5)
        self.port = self.listener.getsockname()[1]
        _SftpFiles.root = str(root)
        self._stop = False
        self._transports: list[paramiko.Transport] = []
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while not self._stop:
            try:
                client, _ = self.listener.accept()
            except OSError:
                return
            transport = paramiko.Transport(client)
            transport.add_server_key(self.host_key)
            transport.set_subsystem_handler("sftp", paramiko.SFTPServer, _SftpFiles)
            self._transports.append(transport)
            try:
                ssh = _SshServer()
                ssh.authorized_key = self.authorized_key
                transport.start_server(server=ssh)
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        self._stop = True
        self.listener.close()
        for t in self._transports:
            t.close()


class ServerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.remote = self.root / "remote"
        self.local = self.root / "local"
        self.local.mkdir()
        self.trust = TrustStore(self.root / "trust.json")

    def populate(self) -> None:
        (self.remote / "albums" / "one").mkdir(parents=True, exist_ok=True)
        (self.remote / "readme.txt").write_text("hello server", encoding="utf-8")
        (self.remote / "albums" / "one" / "a.bin").write_bytes(os.urandom(300_000))
        (self.remote / "albums" / "b.bin").write_bytes(os.urandom(1000))

    def ftp(self, **kw) -> FtpSession:
        fixture = FtpFixture(self.remote)
        self.addCleanup(fixture.close)
        return FtpSession("127.0.0.1", fixture.port, USER, PASSWORD, secure=False, **kw)

    # -- FTP -------------------------------------------------------------
    def test_ftp_browse_download_upload(self) -> None:
        self.populate()
        session = self.ftp()
        self.addCleanup(session.close)
        names = [(e.name, e.is_dir) for e in session.listdir("/")]
        self.assertEqual(names, [("albums", True), ("readme.txt", False)])
        summary = download_paths(session, [("/albums", True), ("/readme.txt", False)], self.local)
        self.assertEqual(sorted(summary.failed), [])
        self.assertEqual((self.local / "albums" / "one" / "a.bin").read_bytes(),
                         (self.remote / "albums" / "one" / "a.bin").read_bytes())
        self.assertEqual((self.local / "readme.txt").read_text(encoding="utf-8"), "hello server")
        self.assertFalse(list(self.local.rglob("*.ghostblood-part")))
        up = self.root / "up"
        (up / "set").mkdir(parents=True)
        (up / "set" / "x.txt").write_text("x", encoding="utf-8")
        (up / "top.txt").write_text("top", encoding="utf-8")
        summary = upload_paths(session, [up / "set", up / "top.txt"], "/")
        self.assertEqual(summary.failed, [])
        self.assertEqual((self.remote / "set" / "x.txt").read_text(encoding="utf-8"), "x")
        self.assertEqual((self.remote / "top.txt").read_text(encoding="utf-8"), "top")

    def test_ftp_wrong_password(self) -> None:
        fixture = FtpFixture(self.remote)
        self.addCleanup(fixture.close)
        with self.assertRaises(AuthFailed):
            FtpSession("127.0.0.1", fixture.port, USER, "nope", secure=False)

    def test_conflict_rules(self) -> None:
        self.populate()
        session = self.ftp()
        self.addCleanup(session.close)
        target = self.local / "readme.txt"
        target.write_text("mine", encoding="utf-8")
        past = time.time() - 10_000
        os.utime(target, (past, past))
        item = [("/readme.txt", False)]
        self.assertEqual(download_paths(session, item, self.local, conflict=SKIP).skipped, ["readme.txt"])
        self.assertEqual(target.read_text(encoding="utf-8"), "mine")
        download_paths(session, item, self.local, conflict=RENAME)
        self.assertEqual((self.local / "readme (1).txt").read_text(encoding="utf-8"), "hello server")
        self.assertEqual(target.read_text(encoding="utf-8"), "mine")
        os.utime(target, (time.time() + 5000, time.time() + 5000))
        self.assertEqual(download_paths(session, item, self.local, conflict=NEWER).skipped, ["readme.txt"])
        os.utime(target, (past, past))
        download_paths(session, item, self.local, conflict=NEWER)
        self.assertEqual(target.read_text(encoding="utf-8"), "hello server")
        target.write_text("mine again", encoding="utf-8")
        download_paths(session, item, self.local, conflict=OVERWRITE)
        self.assertEqual(target.read_text(encoding="utf-8"), "hello server")
        # uploads honour the same rules
        source = self.root / "readme.txt"
        source.write_text("from here", encoding="utf-8")
        upload_paths(session, [source], "/", conflict=RENAME)
        self.assertEqual((self.remote / "readme (1).txt").read_text(encoding="utf-8"), "from here")
        self.assertEqual((self.remote / "readme.txt").read_text(encoding="utf-8"), "hello server")
        upload_paths(session, [source], "/", conflict=OVERWRITE)
        self.assertEqual((self.remote / "readme.txt").read_text(encoding="utf-8"), "from here")

    def test_ftp_resume_after_cancel(self) -> None:
        self.remote.mkdir()
        data = os.urandom(3_000_000)
        (self.remote / "big.bin").write_bytes(data)
        session = self.ftp()
        self.addCleanup(session.close)
        cancel = threading.Event()
        seen = []

        def report(name: str, done: int, total: int) -> None:
            seen.append(done)
            if done > 600_000:
                cancel.set()

        with self.assertRaises(Cancelled):
            download_paths(session, [("/big.bin", False)], self.local, report=report, cancel=cancel)
        partial = self.local / "big.bin.ghostblood-part"
        self.assertTrue(partial.exists())
        self.assertFalse((self.local / "big.bin").exists())
        self.assertLess(partial.stat().st_size, len(data))
        summary = download_paths(session, [("/big.bin", False)], self.local)
        self.assertEqual(summary.failed, [])
        self.assertEqual((self.local / "big.bin").read_bytes(), data)

    def test_ftp_upload_cancel_leaves_no_half_file(self) -> None:
        self.remote.mkdir()
        big = self.root / "big.bin"
        big.write_bytes(os.urandom(3_000_000))
        session = self.ftp()
        self.addCleanup(session.close)
        cancel = threading.Event()
        with self.assertRaises(Cancelled):
            upload_paths(session, [big], "/", report=lambda n, d, t: cancel.set() if d > 300_000 else None, cancel=cancel)
        self.assertFalse((self.remote / "big.bin").exists())

    # -- FTPS ------------------------------------------------------------
    def test_ftps_needs_trust_then_detects_change(self) -> None:
        try:
            import OpenSSL  # noqa: F401
        except ModuleNotFoundError:
            self.skipTest("pyOpenSSL is needed for the test FTPS server")
        self.populate()
        identity = load_or_create_identity(self.root / "ftps-id", "Server")
        fixture = FtpFixture(self.remote, identity)
        self.addCleanup(fixture.close)
        with self.assertRaises(UnknownIdentity) as caught:
            FtpSession("127.0.0.1", fixture.port, USER, PASSWORD, secure=True, trust=self.trust)
        err = caught.exception
        self.trust.trust(err.host, err.port, err.kind, err.fingerprint)
        session = FtpSession("127.0.0.1", fixture.port, USER, PASSWORD, secure=True, trust=self.trust)
        self.addCleanup(session.close)
        self.assertEqual([e.name for e in session.listdir("/")], ["albums", "readme.txt"])
        self.assertEqual(download_paths(session, [("/readme.txt", False)], self.local).failed, [])
        self.assertEqual((self.local / "readme.txt").read_text(encoding="utf-8"), "hello server")
        # the same address now presents another certificate
        self.trust.trust("127.0.0.1", fixture.port, "certificate", "0" * 64)
        with self.assertRaises(ChangedIdentity):
            FtpSession("127.0.0.1", fixture.port, USER, PASSWORD, secure=True, trust=self.trust)

    # -- SFTP ------------------------------------------------------------
    def test_sftp_browse_and_transfer(self) -> None:
        self.populate()
        fixture = SftpFixture(self.remote)
        self.addCleanup(fixture.close)
        with self.assertRaises(UnknownIdentity) as caught:
            SftpSession("127.0.0.1", fixture.port, USER, PASSWORD, trust=self.trust)
        err = caught.exception
        self.assertTrue(err.fingerprint.startswith("SHA256:"))
        self.trust.trust(err.host, err.port, err.kind, err.fingerprint)
        with self.assertRaises(AuthFailed):
            SftpSession("127.0.0.1", fixture.port, USER, "wrong", trust=self.trust)
        session = SftpSession("127.0.0.1", fixture.port, USER, PASSWORD, trust=self.trust)
        self.addCleanup(session.close)
        self.assertEqual([(e.name, e.is_dir) for e in session.listdir("/")], [("albums", True), ("readme.txt", False)])
        summary = download_paths(session, [("/albums", True)], self.local)
        self.assertEqual(summary.failed, [])
        self.assertEqual((self.local / "albums" / "one" / "a.bin").read_bytes(),
                         (self.remote / "albums" / "one" / "a.bin").read_bytes())
        source = self.root / "note.txt"
        source.write_text("to sftp", encoding="utf-8")
        self.assertEqual(upload_paths(session, [source], "/albums").failed, [])
        self.assertEqual((self.remote / "albums" / "note.txt").read_text(encoding="utf-8"), "to sftp")

    def test_sftp_key_file_sign_in(self) -> None:
        self.populate()
        user_key = paramiko.RSAKey.generate(2048)
        plain = self.root / "id_plain"
        user_key.write_private_key_file(str(plain))
        locked = self.root / "id_locked"
        user_key.write_private_key_file(str(locked), password="open sesame")
        other = self.root / "id_other"
        paramiko.RSAKey.generate(2048).write_private_key_file(str(other))
        fixture = SftpFixture(self.remote, authorized_key=user_key)
        self.addCleanup(fixture.close)
        with self.assertRaises(UnknownIdentity) as caught:
            SftpSession("127.0.0.1", fixture.port, USER, "", key_file=str(plain), trust=self.trust)
        err = caught.exception
        self.trust.trust(err.host, err.port, err.kind, err.fingerprint)
        session = SftpSession("127.0.0.1", fixture.port, USER, "", key_file=str(plain), trust=self.trust)
        self.addCleanup(session.close)
        self.assertEqual([e.name for e in session.listdir("/")], ["albums", "readme.txt"])
        # a protected key asks for its passphrase, and a wrong one is reported clearly
        with self.assertRaises(AuthFailed) as needs:
            SftpSession("127.0.0.1", fixture.port, USER, "", key_file=str(locked), trust=self.trust)
        self.assertIn("passphrase", str(needs.exception))
        with self.assertRaises(AuthFailed):
            SftpSession("127.0.0.1", fixture.port, USER, "nope", key_file=str(locked), trust=self.trust)
        unlocked = SftpSession("127.0.0.1", fixture.port, USER, "open sesame", key_file=str(locked), trust=self.trust)
        unlocked.close()
        # a key the server does not know is refused, and a missing file is explained
        with self.assertRaises(AuthFailed):
            SftpSession("127.0.0.1", fixture.port, USER, "", key_file=str(other), trust=self.trust)
        from ghostblood.servers.base import RemoteError

        with self.assertRaises(RemoteError) as missing:
            SftpSession("127.0.0.1", fixture.port, USER, "", key_file=str(self.root / "nope"), trust=self.trust)
        self.assertIn("not found", str(missing.exception))

    def test_saved_site_remembers_the_key_file_path_only(self) -> None:
        store = SiteStore(self.root / "sites2.json")
        saved = store.save(SavedSite("Key box", "sftp", "box.local", 22, "me", key_file="/home/me/.ssh/id_ed25519"))
        text = (self.root / "sites2.json").read_text(encoding="utf-8")
        self.assertIn("id_ed25519", text)
        self.assertNotIn("BEGIN", text)  # never the key itself
        self.assertEqual(store.list()[0].key_file, "/home/me/.ssh/id_ed25519")
        store.remove(saved.id)

    def test_sftp_changed_host_key_is_refused(self) -> None:
        self.populate()
        fixture = SftpFixture(self.remote)
        self.addCleanup(fixture.close)
        self.trust.trust("127.0.0.1", fixture.port, "ssh-rsa", "SHA256:" + "A" * 43)
        with self.assertRaises(ChangedIdentity):
            SftpSession("127.0.0.1", fixture.port, USER, PASSWORD, trust=self.trust)

    # -- saved sites -----------------------------------------------------
    def test_saved_sites_keep_no_password(self) -> None:
        store = SiteStore(self.root / "sites.json")
        saved = store.save(SavedSite("Home NAS", "sftp", "nas.local", 0, "embre"))
        self.assertEqual(saved.port, 22)
        text = (self.root / "sites.json").read_text(encoding="utf-8")
        self.assertIn("nas.local", text)
        self.assertNotIn("password", text.lower())
        self.assertEqual([s.name for s in store.list()], ["Home NAS"])
        store.remove(saved.id)
        self.assertEqual(store.list(), [])


if __name__ == "__main__":
    unittest.main()
