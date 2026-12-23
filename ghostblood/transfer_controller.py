from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from .nearby.client import (
    Busy,
    Cancelled,
    Declined,
    TransferError,
    collect_files,
    fetch_info,
    send_files,
)
from .nearby.discovery import Discovery
from .nearby.identity import default_alias, load_or_create_identity
from .nearby.protocol import PORT, DeviceInfo, FileMeta
from .nearby.server import ReceiveServer, Session

APPROVAL_SECONDS = 120.0


def _size_text(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


class TransferController(QObject):
    """Owns nearby discovery, the receiving server and outgoing sends.

    Network threads never touch widgets: every change reaches the page through
    a signal, which Qt delivers on the GUI thread.
    """

    devices_changed = Signal()
    status_changed = Signal(str)
    approval_requested = Signal(str, str, str)  # who, what, fingerprint
    progress_changed = Signal(str, int, int)  # label, done, total
    transfer_finished = Signal(str, bool, str)  # label, ok, message
    receiving_changed = Signal(bool)
    item_progress = Signal(str, str, str, int, int)  # "to"/"from", device, file name, done, total
    event_logged = Signal(str)  # a line for the message log
    _announced = Signal()
    _event = Signal(str)
    _incoming_progress = Signal(str, int, int)
    _incoming_end = Signal(str, str)
    _send_done = Signal(str, bool, str, list, bool, object)

    def __init__(self, settings, identity_folder: Path, default_receive_folder: Path, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._identity_folder = Path(identity_folder)
        self._default_folder = Path(default_receive_folder)
        self._identity = None
        self._server: ReceiveServer | None = None
        self._discovery: Discovery | None = None
        self._approval_event = threading.Event()
        self._approval_answer = False
        self._cancel = threading.Event()
        self._sending = False
        self._outbox: list[tuple[DeviceInfo, list[Path], Callable[[bool, list[Path]], None] | None]] = []
        self._grants: set[str] = set()  # devices allowed until receiving is turned off
        self._incoming_total = 0
        self.error = ""
        self._announced.connect(self.devices_changed)
        self._event.connect(self._log_event)
        self._incoming_progress.connect(self.progress_changed)
        self._incoming_end.connect(self._on_incoming_end)
        self._send_done.connect(self._after_send)
        self._tick = QTimer(self)
        self._tick.setInterval(5000)
        self._tick.timeout.connect(self.devices_changed)

    # -- settings --------------------------------------------------------
    def alias(self) -> str:
        return str(self.settings.value("transfer/alias", "") or default_alias())

    def receive_folder(self) -> Path:
        value = str(self.settings.value("transfer/receive_folder", "") or "")
        return Path(value) if value else self._default_folder

    def set_receive_folder(self, folder: Path) -> None:
        self.settings.setValue("transfer/receive_folder", str(folder))

    def receiving(self) -> bool:
        return self._server is not None and self._server.accepting

    def _note(self, text: str) -> None:
        """Safe to call from any thread, even while the window is closing."""
        try:
            self._event.emit(text)
        except RuntimeError:
            pass

    def _log_event(self, text: str) -> None:
        self.event_logged.emit(f"Transfer: {text}")

    def _make_server(self, accepting: bool) -> ReceiveServer | None:
        server = ReceiveServer(
            self._ensure_identity(),
            self._me,
            self.receive_folder,
            self._approve,
            on_progress=self._server_progress,
            on_session_end=self._server_session_end,
            on_peer=lambda _peer: self._announced.emit(),
            on_event=self._note,
            accepting=accepting,
        )
        try:
            if accepting:
                self.receive_folder().mkdir(parents=True, exist_ok=True)
            server.start()
        except OSError as exc:
            self._note(f"The listener could not start on port {PORT}: {exc}")
            self.error = (
                "Receiving could not start. Another program may be using the port "
                f"({exc.strerror or exc})."
            )
            return None
        self._note(f"Listening on port {server.port} ({'receiving' if accepting else 'visible only'}).")
        return server

    def wants_receiving(self) -> bool:
        value = self.settings.value("transfer/receive_enabled", False)
        return str(value).lower() in {"1", "true", "yes"}

    # -- lifecycle -------------------------------------------------------
    def _ensure_identity(self):
        if self._identity is None:
            self._identity = load_or_create_identity(self._identity_folder, self.alias())
        return self._identity

    def _me(self) -> DeviceInfo:
        identity = self._ensure_identity()
        port = self._server.port if self._server else PORT
        return DeviceInfo(self.alias(), identity.fingerprint, port, download=False)

    def start_discovery(self) -> None:
        """Look for nearby devices. Nothing is received until receiving is on."""
        if self._discovery is not None:
            return
        self._ensure_identity()
        self._discovery = Discovery(
            self._me, on_announce=lambda _p: self._announced.emit(), on_event=self._note,
            identity=lambda: self._identity,
        )
        if not self._discovery.start():
            self.error = self._discovery.error or "Nearby search could not start."
            self._note(self.error)
            self.status_changed.emit(self.error)
        if self._server is None:
            # Stay reachable while this page is open so other devices can answer us
            # and list this one, even when receiving is off.
            self._server = self._make_server(accepting=False)
        self._tick.start()
        self.devices_changed.emit()
        self._discovery.scan()

    def stop_discovery(self) -> None:
        self._tick.stop()
        discovery, self._discovery = self._discovery, None
        if discovery is not None:
            discovery.stop()
        if self._server is not None and not self._server.accepting:
            server, self._server = self._server, None
            server.stop()

    def set_receiving(self, enabled: bool) -> bool:
        self.settings.setValue("transfer/receive_enabled", bool(enabled))
        if enabled:
            if self._server is None:
                self._server = self._make_server(accepting=True)
                if self._server is None:
                    self.status_changed.emit(self.error)
                    self.receiving_changed.emit(False)
                    return False
            else:
                try:
                    self.receive_folder().mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    self.error = f"Receiving could not start ({exc.strerror or exc})."
                    self.status_changed.emit(self.error)
                    self.receiving_changed.emit(False)
                    return False
                self._server.accepting = True
            self._note("Receiving is on; other devices can send here.")
            if self._discovery is not None:
                self._discovery.announce()
        elif self._server is not None:
            self._grants.clear()
            self.answer_approval(False)
            self._server.cancel_session()
            self._server.accepting = False
            if self._discovery is None:
                server, self._server = self._server, None
                server.stop()
            self._note("Receiving is off.")
        self.receiving_changed.emit(self.receiving())
        return True

    def shutdown(self) -> None:
        self.answer_approval(False)
        self._cancel.set()
        if self._server is not None:
            server, self._server = self._server, None
            server.stop()
        self.stop_discovery()

    # -- devices ---------------------------------------------------------
    def devices(self) -> list[DeviceInfo]:
        return self._discovery.peers() if self._discovery else []

    def refresh_devices(self) -> None:
        if self._discovery is not None:
            self._discovery.announce()
            self._discovery.scan()
        self.devices_changed.emit()

    def add_by_address(self, address: str) -> DeviceInfo | None:
        address = address.strip()
        if not address:
            return None
        host, _, port_text = address.partition(":")
        try:
            port = int(port_text) if port_text else PORT
        except ValueError:
            return None
        peer = fetch_info(host, port)
        if peer is None:
            return None
        if self._discovery is not None:
            self._discovery.add_peer(peer)
        self.devices_changed.emit()
        return peer

    # -- receiving -------------------------------------------------------
    def _approve(self, sender: DeviceInfo, files: list[FileMeta], verified: str | None = None) -> bool:
        # GB-009: a trusted or granted device skips the prompt only when the
        # connection itself proved that identity. A fingerprint the sender merely
        # claims is never enough, so unverified senders are always asked.
        if verified and verified == sender.fingerprint and (
            verified in self._grants or verified in self.trusted()
        ):
            return True
        total = sum(item.size for item in files)
        names = ", ".join(item.file_name for item in files[:3])
        if len(files) > 3:
            names += f" and {len(files) - 3} more"
        what = f"{len(files)} file{'s' if len(files) != 1 else ''} ({_size_text(total)}): {names}"
        self._approval_answer = False
        self._approval_event.clear()
        self._incoming_total = total
        self._pending_sender = sender
        self.approval_requested.emit(sender.alias, what, sender.fingerprint)
        self._approval_event.wait(APPROVAL_SECONDS)
        answer = self._approval_answer
        self._approval_event.set()
        return answer

    def answer_approval(self, accepted: bool, mode: str = "once") -> None:
        """mode: "once", "session" (until receiving is switched off) or "always" (trusted device)."""
        sender = getattr(self, "_pending_sender", None)
        if accepted and sender is not None:
            if mode == "session":
                self._grants.add(sender.fingerprint)
            elif mode == "always":
                self.trust_device(sender.fingerprint, sender.alias)
        self._approval_answer = bool(accepted)
        self._approval_event.set()

    # -- trusted devices (device name and certificate fingerprint only) ----
    def trusted(self) -> dict[str, str]:
        try:
            raw = json.loads(str(self.settings.value("transfer/trusted_devices", "[]") or "[]"))
            return {str(i["fingerprint"]): str(i.get("alias", "")) for i in raw if "fingerprint" in i}
        except (ValueError, TypeError, KeyError):
            return {}

    def trust_device(self, fingerprint: str, alias: str) -> None:
        devices = self.trusted()
        devices[fingerprint] = alias
        self._save_trusted(devices)

    def forget_device(self, fingerprint: str) -> None:
        devices = self.trusted()
        devices.pop(fingerprint, None)
        self._save_trusted(devices)
        self._grants.discard(fingerprint)

    def _save_trusted(self, devices: dict[str, str]) -> None:
        self.settings.setValue(
            "transfer/trusted_devices",
            json.dumps([{"fingerprint": f, "alias": a} for f, a in devices.items()]),
        )

    def _server_progress(self, session: Session, meta: FileMeta, received: int) -> None:
        try:
            self._incoming_progress.emit(f"From {session.sender.alias}: {meta.file_name}", received, meta.size)
            self.item_progress.emit("from", session.sender.alias, meta.file_name, received, meta.size)
        except RuntimeError:
            pass

    def _server_session_end(self, session: Session, outcome: str) -> None:
        self._incoming_end.emit(session.sender.alias, outcome)

    def _on_incoming_end(self, alias: str, outcome: str) -> None:
        label = f"From {alias}"
        if outcome in {"done", "finished", "complete", "completed"}:
            self.transfer_finished.emit(label, True, f"Received from {alias}.")
        elif outcome == "cancelled":
            self.transfer_finished.emit(label, False, f"Receiving from {alias} was cancelled.")
        else:
            self.transfer_finished.emit(label, False, f"Receiving from {alias} stopped ({outcome}).")

    # -- sending ---------------------------------------------------------
    def sending(self) -> bool:
        return self._sending

    def find_peer(self, fingerprint: str, found: Callable[[DeviceInfo | None], None], wait_ms: int = 6000) -> None:
        """Look for a device by identity, searching the network for a few seconds if needed."""
        self.start_discovery()
        waited = {"ms": 0}
        timer = QTimer(self)
        timer.setInterval(400)

        def poll() -> None:
            peer = next((p for p in self.devices() if p.fingerprint == fingerprint), None)
            waited["ms"] += timer.interval()
            if peer is not None or waited["ms"] >= wait_ms:
                timer.stop()
                timer.deleteLater()
                found(peer)
            elif waited["ms"] == timer.interval() and self._discovery is not None:
                self._discovery.announce()

        timer.timeout.connect(poll)
        timer.start()
        poll()

    def send(self, peer: DeviceInfo, paths: list[Path],
             on_done: Callable[[bool, list[Path]], None] | None = None) -> bool:
        """Send now, or after the current send when one is running (a queue sends in order).

        on_done(all_sent, paths_that_arrived) runs on the GUI thread.
        """
        if not paths:
            return False
        if self._sending:
            self._outbox.append((peer, [Path(p) for p in paths], on_done))
            self.status_changed.emit(f"Waiting to send to {peer.alias}...")
            return True
        return self._start_send(peer, [Path(p) for p in paths], on_done)

    def _start_send(self, peer: DeviceInfo, paths: list[Path], on_done) -> bool:
        try:
            files = collect_files(paths)
        except (OSError, TransferError) as exc:
            self.status_changed.emit(str(exc))
            self._next_in_outbox()
            self._report_not_sent(on_done)
            return False
        if not files:
            self.status_changed.emit("There is nothing to send.")
            self._next_in_outbox()
            self._report_not_sent(on_done)
            return False
        self._sending = True
        self._cancel.clear()
        label = f"To {peer.alias}"
        total = sum(item.meta.size for item in files)
        me = self._me()
        state = {"bytes": 0, "last": None, "size": 0}

        def progress(meta: FileMeta, sent: int, size: int) -> None:
            if state["last"] != meta.id:
                if state["last"] is not None:
                    state["bytes"] += state["size"]
                state["last"], state["size"] = meta.id, size
            try:
                self.progress_changed.emit(label, state["bytes"] + sent, total)
                self.item_progress.emit("to", peer.alias, meta.file_name, sent, size)
            except RuntimeError:
                pass  # the window closed while sending

        def work() -> None:
            ok, message, sent = True, f"Sent to {peer.alias}.", []
            self._note(
                f"Sending {len(files)} file(s) to {peer.alias} at {peer.address}:{peer.port}; "
                "waiting for the other device to accept."
            )
            try:
                sent = send_files(
                    peer, me, files, on_progress=progress, cancel=self._cancel, identity=self._identity,
                )
            except Declined:
                ok, message = False, f"{peer.alias} declined the files."
            except Busy:
                ok, message = False, f"{peer.alias} is busy. Try again in a moment."
            except Cancelled:
                ok, message = False, "Sending was cancelled."
            except TransferError as exc:
                ok, message = False, str(exc)
            except Exception as exc:  # noqa: BLE001 - never leave the page stuck
                ok, message = False, f"Sending failed: {exc}"
            self._note(f"Send to {peer.alias}: {'finished' if ok else 'failed'}. {message}")
            try:
                self._send_done.emit(label, ok, message, [str(i.path) for i in sent], len(sent) == len(files), on_done)
            except RuntimeError:
                pass  # the window closed while sending

        threading.Thread(target=work, name="nearby-send", daemon=True).start()
        return True

    def _report_not_sent(self, on_done) -> None:
        """A send that never started still reports back, so a waiting caller is not stuck."""
        if on_done is None:
            return
        try:
            on_done(False, [])
        except Exception as exc:  # noqa: BLE001
            self.status_changed.emit(f"Could not finish after sending: {exc}")

    def _after_send(self, label: str, ok: bool, message: str, sent: list, complete: bool, on_done) -> None:
        self._sending = False
        self.transfer_finished.emit(label, ok, message)
        if on_done is not None:
            try:
                on_done(bool(ok and complete), [Path(p) for p in sent])
            except Exception as exc:  # noqa: BLE001
                self.status_changed.emit(f"Could not finish after sending: {exc}")
        self._next_in_outbox()

    def _next_in_outbox(self) -> None:
        if self._sending or not self._outbox:
            return
        peer, paths, on_done = self._outbox.pop(0)
        self._start_send(peer, paths, on_done)

    def cancel_send(self) -> None:
        self._outbox.clear()
        self._cancel.set()
        if self._server is not None:
            self._server.cancel_session()
