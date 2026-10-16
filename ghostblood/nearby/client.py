from __future__ import annotations

import hashlib
import http.client
import json
import mimetypes
import ssl
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlencode

from .identity import Identity, fingerprint_of_der
from .protocol import API, DeviceInfo, FileMeta, dumps

CHUNK = 256 * 1024


class TransferError(RuntimeError):
    pass


class Declined(TransferError):
    """The other device refused the files."""


class Busy(TransferError):
    """The other device is already receiving from someone else."""


class Cancelled(TransferError):
    pass


class NotTrusted(TransferError):
    """The device did not present the identity it announced."""


@dataclass
class OutgoingFile:
    meta: FileMeta
    path: Path


def collect_files(paths: list[Path]) -> list[OutgoingFile]:
    """Files and the contents of folders, named relative to what was chosen."""
    out: list[OutgoingFile] = []

    def add(path: Path, name: str) -> None:
        try:
            size = path.stat().st_size
        except OSError:
            return
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        out.append(OutgoingFile(FileMeta(uuid.uuid4().hex, name, size, kind), path))

    for chosen in paths:
        chosen = Path(chosen)
        if chosen.is_dir():
            for child in sorted(chosen.rglob("*")):
                if child.is_file() and not child.is_symlink():
                    add(child, f"{chosen.name}/{child.relative_to(chosen).as_posix()}")
        elif chosen.is_file():
            add(chosen, chosen.name)
    return out


def _connect(peer: DeviceInfo, timeout: float) -> http.client.HTTPConnection:
    if peer.protocol == "http":
        return http.client.HTTPConnection(peer.address, peer.port, timeout=timeout)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE  # devices use self-signed certificates
    connection = http.client.HTTPSConnection(peer.address, peer.port, timeout=timeout, context=context)
    connection.connect()
    # LocalSend devices do not all announce the hash of their certificate, so a
    # difference here is not proof of a different device. The address was found
    # on this network and the person chose it, so the connection is used as is.
    return connection


def _request(peer: DeviceInfo, method: str, path: str, body: bytes | None = None, timeout: float = 15.0):
    connection = _connect(peer, timeout)
    try:
        headers = {"Content-Type": "application/json"} if body is not None else {}
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


def fetch_info(address: str, port: int, timeout: float = 4.0) -> DeviceInfo | None:
    """Ask a device by address who it is (used to add a device by hand)."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    try:
        connection = http.client.HTTPSConnection(address, port, timeout=timeout, context=context)
        connection.connect()
        der = connection.sock.getpeercert(binary_form=True) or b""
        connection.request("GET", f"{API}/info")
        response = connection.getresponse()
        data = json.loads(response.read())
        connection.close()
    except (OSError, ValueError, http.client.HTTPException):
        return None
    info = DeviceInfo.from_wire(data, address)
    if info is None:
        return None
    info.port, info.protocol = port, "https"
    info.fingerprint = fingerprint_of_der(der)  # trust what the connection proved
    return info


def register_with(peer: DeviceInfo, me: DeviceInfo) -> bool:
    """Tell a device that announced itself that we are here too. True if it heard us."""
    try:
        status, _body = _request(peer, "POST", f"{API}/register", dumps(me.to_wire(announce=False)), timeout=4.0)
    except (OSError, TransferError, http.client.HTTPException):
        return False
    return 200 <= status < 300


def probe_peer(peer: DeviceInfo, timeout: float = 3.0) -> bool:
    """Is the device still answering at the address it announced?"""
    try:
        status, _body = _request(peer, "GET", f"{API}/info", timeout=timeout)
    except (OSError, TransferError, http.client.HTTPException):
        return False
    return status == 200


def send_files(
    peer: DeviceInfo,
    me: DeviceInfo,
    files: list[OutgoingFile],
    *,
    on_progress: Callable[[FileMeta, int, int], None] | None = None,
    cancel: threading.Event | None = None,
    wait_seconds: float = 120.0,
) -> list[OutgoingFile]:
    """Offer files to a device, wait for it to accept, then send them.

    wait_seconds covers the time the person on the other device takes to decide.
    """
    if not files:
        raise TransferError("There is nothing to send.")
    cancel = cancel or threading.Event()
    offer = {
        "info": me.to_wire(),
        "files": {item.meta.id: item.meta.to_wire() for item in files},
    }
    try:
        status, body = _request(peer, "POST", f"{API}/prepare-upload", dumps(offer), timeout=wait_seconds)
    except NotTrusted:
        raise
    except (OSError, http.client.HTTPException) as exc:
        raise TransferError(f"Could not reach {peer.alias}: {exc}") from exc
    if status == 403:
        raise Declined(f"{peer.alias} declined the files.")
    if status == 409:
        raise Busy(f"{peer.alias} is busy with another transfer.")
    if status == 204:
        return []
    if status == 507:
        raise TransferError(f"{peer.alias} does not have enough free space.")
    if status == 401:
        raise TransferError(f"{peer.alias} asked for a PIN, which Ghostblood does not support yet.")
    if status == 429:
        raise Busy(f"{peer.alias} has had too many requests. Try again in a moment.")
    if status != 200:
        raise TransferError(f"{peer.alias} answered with an error ({status}).")
    try:
        reply = json.loads(body)
        session_id = str(reply["sessionId"])
        tokens = dict(reply["files"])
    except (ValueError, KeyError, TypeError) as exc:
        raise TransferError("The other device sent an answer Ghostblood does not understand.") from exc

    def cancel_remote() -> None:
        try:
            _request(peer, "POST", f"{API}/cancel?{urlencode({'sessionId': session_id})}", b"{}", timeout=4.0)
        except (OSError, TransferError, http.client.HTTPException):
            pass

    sent_files: list[OutgoingFile] = []
    for item in files:
        token = tokens.get(item.meta.id)
        if token is None:
            continue  # the receiver skipped this file
        if cancel.is_set():
            cancel_remote()
            raise Cancelled("Cancelled.")
        query = urlencode({"sessionId": session_id, "fileId": item.meta.id, "token": token})
        connection = _connect(peer, 60.0)
        try:
            connection.putrequest("POST", f"{API}/upload?{query}")
            connection.putheader("Content-Type", item.meta.file_type)
            connection.putheader("Content-Length", str(item.meta.size))
            connection.endheaders()
            sent = 0
            with item.path.open("rb") as handle:
                while sent < item.meta.size:
                    if cancel.is_set():
                        connection.close()
                        cancel_remote()
                        raise Cancelled("Cancelled.")
                    chunk = handle.read(min(CHUNK, item.meta.size - sent))
                    if not chunk:
                        raise TransferError(f"{item.path.name} changed while it was being sent.")
                    connection.send(chunk)
                    sent += len(chunk)
                    if on_progress:
                        on_progress(item.meta, sent, item.meta.size)
            response = connection.getresponse()
            response.read()
            if response.status != 200:
                raise TransferError(f"{peer.alias} could not accept {item.meta.file_name} ({response.status}).")
            sent_files.append(item)
        except (OSError, http.client.HTTPException) as exc:
            raise TransferError(f"The connection to {peer.alias} was lost: {exc}") from exc
        finally:
            connection.close()
    return sent_files
