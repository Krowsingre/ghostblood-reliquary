from __future__ import annotations

import hashlib
import json
import shutil
import ssl
import threading
import time
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

from ..servers.publish import publish_unique
from .identity import Identity
from .protocol import API, PORT, DeviceInfo, FileMeta, dumps, safe_relative_name

APPROVAL_TIMEOUT_SECONDS = 60.0
IDLE_SESSION_SECONDS = 180.0
MAX_FILES = 20000
CHUNK = 256 * 1024


@dataclass
class Session:
    id: str
    sender: DeviceInfo
    files: dict[str, FileMeta]
    tokens: dict[str, str]
    folder: Path
    done: set[str] = field(default_factory=set)
    saved: list[Path] = field(default_factory=list)
    cancelled: bool = False
    ended: bool = False
    space_budget: int = 0  # free space when the files were accepted (GB-009 storage limit)
    received_total: int = 0
    last_activity: float = field(default_factory=time.monotonic)


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    for number in range(1, 10000):
        candidate = path.with_name(f"{stem} ({number}){suffix}")
        if not candidate.exists():
            return candidate
    raise OSError("Too many files with the same name.")


def put_in_place(source: Path, target: Path) -> None:
    """Move a finished file into place. Antivirus software sometimes holds a new file for a
    moment on Windows, so it is tried again, then copied instead."""
    for _attempt in range(10):
        try:
            source.replace(target)
            return
        except OSError:
            time.sleep(0.2)
    shutil.copyfile(source, target)
    source.unlink(missing_ok=True)


def _body_chunks(stream, length: int | None, chunked: bool):
    """The request body as pieces: exactly `length` bytes, HTTP chunks, or until the sender closes."""
    if chunked:
        while True:
            line = stream.readline(1024)
            if not line:
                raise ConnectionError("The sender stopped.")
            try:
                size = int(line.split(b";", 1)[0].strip() or b"0", 16)
            except ValueError as exc:
                raise ConnectionError("Bad chunk.") from exc
            if size == 0:
                while True:  # trailers, up to the blank line
                    tail = stream.readline(1024)
                    if tail in (b"", b"\r\n", b"\n"):
                        return
            remaining = size
            while remaining:
                piece = stream.read(min(CHUNK, remaining))
                if not piece:
                    raise ConnectionError("The sender stopped.")
                remaining -= len(piece)
                yield piece
            stream.readline(8)  # the line break after each chunk
    elif length is not None:
        left = length
        while left:
            piece = stream.read(min(CHUNK, left))
            if not piece:
                raise ConnectionError("The sender stopped.")
            left -= len(piece)
            yield piece
    else:
        while True:
            piece = stream.read(CHUNK)
            if not piece:
                return
            yield piece


class OversizeError(Exception):
    """The sender sent more than the free space that was checked when the files were accepted."""


class ReceiveServer:
    """HTTPS endpoint that accepts files from nearby devices after the user approves."""

    def __init__(
        self,
        identity: Identity,
        info: Callable[[], DeviceInfo],
        receive_dir: Callable[[], Path],
        approve: Callable[..., bool],
        *,
        on_progress: Callable[[Session, FileMeta, int], None] | None = None,
        on_session_end: Callable[[Session, str], None] | None = None,
        on_peer: Callable[[DeviceInfo], None] | None = None,
        on_event: Callable[[str], None] | None = None,
        accepting: bool = True,
        port: int = PORT,
        host: str = "0.0.0.0",
    ) -> None:
        self.identity = identity
        self._info = info
        self._receive_dir = receive_dir
        self._approve = approve
        self._on_progress = on_progress or (lambda *_: None)
        self._on_session_end = on_session_end or (lambda *_: None)
        self._on_peer = on_peer or (lambda *_: None)
        self._event = on_event or (lambda _text: None)
        # Off while only listening: the device can be seen and answered, but no files are taken.
        self.accepting = accepting
        self._host, self._port = host, port
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.session: Session | None = None

    @property
    def port(self) -> int:
        return self._httpd.server_address[1] if self._httpd else self._port

    # -- lifecycle -----------------------------------------------------
    def start(self) -> None:
        if self._httpd is not None:
            return
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(self.identity.cert_path), str(self.identity.key_path))
        server = self
        handler = _make_handler(server)

        class Httpd(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = True

            def get_request(self):  # noqa: ANN201
                sock, address = super().get_request()
                sock.settimeout(30)
                return context.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), address

            def handle_error(self, request, client_address):  # noqa: ANN001
                pass  # a dropped connection is not worth a traceback

        self._httpd = Httpd((self._host, self._port), handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="nearby-server", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        httpd, self._httpd = self._httpd, None
        if httpd is not None:
            httpd.shutdown()
            httpd.server_close()
        self.cancel_session()

    def cancel_session(self) -> None:
        with self._lock:
            session = self.session
        if session is not None and not session.ended:
            session.cancelled = True
            self._end(session, "cancelled")

    # -- helpers used by the handler ------------------------------------
    def _end(self, session: Session, outcome: str) -> None:
        with self._lock:
            if session.ended:
                return
            session.ended = True
            if self.session is session:
                self.session = None
        shutil.rmtree(session.folder / f".ghostblood-incoming-{session.id}", ignore_errors=True)
        self._on_session_end(session, outcome)


def _make_handler(server: ReceiveServer):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "Ghostblood"

        def setup(self) -> None:
            super().setup()
            self.request.do_handshake()

        def log_message(self, *args) -> None:  # noqa: ANN002
            pass

        # -- plumbing ----------------------------------------------------
        def _send(self, status: int, body: bytes = b"", content_type: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _json_body(self, limit: int = 8 * 1024 * 1024):
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return None
            if not 0 < length <= limit:
                return None
            try:
                return json.loads(self.rfile.read(length))
            except ValueError:
                return None

        def _sender(self, data: object) -> DeviceInfo | None:
            return DeviceInfo.from_wire(data, self.client_address[0])

        def _verified_fingerprint(self) -> str | None:
            try:
                der = self.request.getpeercert(binary_form=True)
            except (AttributeError, ValueError, OSError):
                return None
            return hashlib.sha256(der).hexdigest() if der else None

        # -- routes ------------------------------------------------------
        def do_GET(self) -> None:  # noqa: N802
            if urlparse(self.path).path == f"{API}/info":
                self._send(200, dumps(server._info().to_wire()))
            else:
                self._send(404)

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            route = parsed.path
            if route == f"{API}/register":
                data = self._json_body()
                peer = self._sender(data)
                if peer is None:
                    self._send(400)
                    return
                server._event(f"{peer.alias} at {peer.address} said hello.")
                server._on_peer(peer)
                self._send(200, dumps(server._info().to_wire()))
            elif route == f"{API}/prepare-upload":
                self._prepare(self._json_body())
            elif route == f"{API}/upload":
                self._upload(parse_qs(parsed.query))
            elif route == f"{API}/cancel":
                self._cancel(parse_qs(parsed.query))
            else:
                self._send(404)

        def _prepare(self, data: object) -> None:
            if not isinstance(data, dict):
                self._send(400)
                return
            sender = self._sender(data.get("info"))
            if not server.accepting:
                who = sender.alias if sender else self.client_address[0]
                server._event(f"{who} tried to send files, but receiving is switched off.")
                self._send(403, dumps({"message": "This device is not receiving right now."}))
                return
            raw_files = data.get("files")
            if sender is None or not isinstance(raw_files, dict) or not raw_files or len(raw_files) > MAX_FILES:
                self._send(400)
                return
            files: dict[str, FileMeta] = {}
            for key, value in raw_files.items():
                meta = FileMeta.from_wire(str(key), value)
                if meta is None or safe_relative_name(meta.file_name) is None:
                    self._send(400, dumps({"message": "Invalid file list."}))
                    return
                files[meta.id] = meta
            with server._lock:
                current = server.session
                if current is not None and time.monotonic() - current.last_activity > IDLE_SESSION_SECONDS:
                    current = None
                busy = current is not None
            if busy:
                self._send(409, dumps({"message": "Blocked by another session."}))
                return
            folder = Path(server._receive_dir())
            try:
                folder.mkdir(parents=True, exist_ok=True)
                free = shutil.disk_usage(folder).free
            except OSError:
                self._send(500, dumps({"message": "The receive folder is not available."}))
                return
            if sum(f.size for f in files.values()) > free:
                self._send(507, dumps({"message": "Not enough free space."}))
                return
            session = Session(
                id=uuid.uuid4().hex, sender=sender, files=files,
                tokens={fid: uuid.uuid4().hex for fid in files}, folder=folder,
                space_budget=free,
            )
            # Reserve the slot while the user decides, so a second sender waits.
            with server._lock:
                if server.session is not None and not server.session.ended:
                    self._send(409, dumps({"message": "Blocked by another session."}))
                    return
                server.session = session
            try:
                # GB-009: only an identity proven on this connection may skip the
                # prompt. The receiver does not request client certificates (Python's
                # TLS cannot accept unknown self-signed ones), so this is None and
                # the person is always asked; the sender's claimed fingerprint is
                # never enough on its own.
                accepted = bool(server._approve(sender, list(files.values()), verified=self._verified_fingerprint()))
            except Exception:
                accepted = False
            if not accepted or session.cancelled:
                server._end(session, "declined")
                self._send(403, dumps({"message": "Rejected."}))
                return
            session.last_activity = time.monotonic()
            self._send(200, dumps({"sessionId": session.id, "files": session.tokens}))

        def _session_for(self, query: dict) -> tuple[Session, str, FileMeta] | None:
            def one(name: str) -> str:
                return (query.get(name) or [""])[0]

            session = server.session
            if session is None or session.ended or one("sessionId") != session.id:
                return None
            file_id = one("fileId")
            meta = session.files.get(file_id)
            if meta is None or one("token") != session.tokens.get(file_id):
                return None
            return session, file_id, meta

        def _upload(self, query: dict) -> None:
            found = self._session_for(query)
            if found is None:
                self._send(403, dumps({"message": "Invalid session."}))
                return
            session, file_id, meta = found
            if file_id in session.done:
                self._send(409, dumps({"message": "Already received."}))
                return
            # HTTP says how long the body is, or sends it in chunks that end with a marker;
            # a connection that drops part way is caught that way. The size announced
            # beforehand is only shown: some phones announce a slightly different one.
            declared = self.headers.get("Content-Length")
            chunked = "chunked" in (self.headers.get("Transfer-Encoding") or "").lower()
            try:
                length = int(declared) if declared is not None and not chunked else None
            except ValueError:
                length = None
            if length is None and not chunked and declared is not None:
                self._send(400, dumps({"message": "Bad length."}))
                return
            parts = safe_relative_name(meta.file_name) or ["file"]
            staging = session.folder / f".ghostblood-incoming-{session.id}"
            staging.mkdir(parents=True, exist_ok=True)
            temp = staging / f"{file_id[:40]}.part"
            digest = hashlib.sha256()
            received = 0
            try:
                with temp.open("wb") as handle:
                    for chunk in _body_chunks(self.rfile, length, chunked):
                        if session.cancelled:
                            raise ConnectionAbortedError("cancelled")
                        with server._lock:
                            session.received_total += len(chunk)
                            over = session.received_total > session.space_budget
                        if over:
                            raise OversizeError()  # more than the free space checked when it was accepted
                        handle.write(chunk)
                        digest.update(chunk)
                        received += len(chunk)
                        session.last_activity = time.monotonic()
                        server._on_progress(session, meta, received)
                if length is not None and received != length:
                    raise ConnectionError("The sender stopped.")
                if meta.sha256 and digest.hexdigest() != meta.sha256:
                    raise ValueError("The file arrived damaged.")
                wanted = session.folder.joinpath(*parts)
                wanted.parent.mkdir(parents=True, exist_ok=True)
                # Never replaces a file, also when two senders use the same name at once.
                target = publish_unique(temp, wanted)
            except OversizeError:
                temp.unlink(missing_ok=True)
                self.close_connection = True
                self._send(507, dumps({"message": "Not enough free space."}))
                if not session.cancelled:
                    server._end(session, "failed")
                return
            except ValueError:
                temp.unlink(missing_ok=True)
                self._send(422, dumps({"message": "Checksum mismatch."}))
                return
            except (OSError, ConnectionError):
                temp.unlink(missing_ok=True)
                self.close_connection = True
                if not session.cancelled:
                    server._end(session, "failed")
                return
            session.done.add(file_id)
            session.saved.append(target)
            self._send(200)
            if len(session.done) == len(session.files):
                server._end(session, "complete")

        def _cancel(self, query: dict) -> None:
            session = server.session
            if session is not None and (query.get("sessionId") or [""])[0] == session.id:
                session.cancelled = True
                server._end(session, "cancelled")
            self._send(200)

    return Handler
