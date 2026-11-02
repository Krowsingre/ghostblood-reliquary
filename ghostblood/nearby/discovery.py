from __future__ import annotations

import json
import socket
import struct
import threading
import time
from typing import Callable

from .client import fetch_info, is_listening, probe_peer, register_with
from .identity import Identity
from .protocol import MULTICAST_GROUP, PORT, DeviceInfo, dumps

ANNOUNCE_EVERY_SECONDS = 6.0
CHECK_AFTER_SECONDS = 20.0  # a device not heard from this long is asked if it is still there
MAINTAIN_EVERY_SECONDS = 8.0
MISSES_BEFORE_REMOVAL = 3
SCAN_WORKERS = 48
SCAN_TIMEOUT = 0.6


def local_addresses() -> list[str]:
    """This computer's IPv4 addresses on real networks (not loopback or link-local)."""
    found: list[str] = []

    def keep(address: str) -> None:
        if address and not address.startswith(("127.", "169.254.", "0.")) and address not in found:
            found.append(address)

    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            keep(item[4][0])
    except OSError:
        pass
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.connect(("192.0.2.1", 9))  # no packet is sent; this only picks the default route
        keep(probe.getsockname()[0])
        probe.close()
    except OSError:
        pass
    return found


class Discovery:
    """Finds nearby devices by multicast announcements and answers them."""

    def __init__(
        self,
        me: Callable[[], DeviceInfo],
        *,
        on_announce: Callable[[DeviceInfo], None] | None = None,
        port: int = PORT,
        group: str = MULTICAST_GROUP,
        loopback: bool = False,
        on_event: Callable[[str], None] | None = None,
        identity: Callable[[], Identity | None] | None = None,
    ) -> None:
        self._me = me
        self._on_announce = on_announce or (lambda _peer: None)
        self._port, self._group, self._loopback = port, group, loopback
        self._event = on_event or (lambda _text: None)
        self._identity = identity or (lambda: None)
        self._misses: dict[str, int] = {}
        self._joined: set[str] = set()
        self._scanning = False
        self._peers: dict[str, DeviceInfo] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._sock: socket.socket | None = None
        self._threads: list[threading.Thread] = []
        self.error = ""

    # -- peers -----------------------------------------------------------
    def add_peer(self, peer: DeviceInfo) -> None:
        mine = self._me().fingerprint
        if not peer.fingerprint or peer.fingerprint == mine:
            return
        peer.last_seen = time.monotonic()
        with self._lock:
            new = peer.fingerprint not in self._peers
            self._peers[peer.fingerprint] = peer
            self._misses.pop(peer.fingerprint, None)
        if new:
            self._event(f"Found {peer.alias} at {peer.address}:{peer.port} ({peer.protocol}).")

    def peers(self) -> list[DeviceInfo]:
        """Devices stay listed until they stop answering (see _maintain)."""
        with self._lock:
            return sorted(self._peers.values(), key=lambda p: p.alias.casefold())

    def _maintain(self) -> None:
        cutoff = time.monotonic() - CHECK_AFTER_SECONDS
        with self._lock:
            stale = [p for p in self._peers.values() if p.last_seen < cutoff]
        for peer in stale:
            if self._stop.is_set():
                return
            if probe_peer(peer):
                with self._lock:
                    peer.last_seen = time.monotonic()
                    self._misses.pop(peer.fingerprint, None)
                continue
            with self._lock:
                misses = self._misses.get(peer.fingerprint, 0) + 1
                self._misses[peer.fingerprint] = misses
                gone = misses >= MISSES_BEFORE_REMOVAL
                if gone:
                    self._peers.pop(peer.fingerprint, None)
                    self._misses.pop(peer.fingerprint, None)
            if gone:
                self._event(f"{peer.alias} at {peer.address} stopped answering and was removed.")

    # -- looking on the network -------------------------------------------
    def scan(self) -> None:
        """Ask every address on this computer's networks (like LocalSend does when multicast is blocked)."""
        with self._lock:
            if self._scanning:
                return
            self._scanning = True
        threading.Thread(target=self._scan, name="nearby-scan", daemon=True).start()

    def _scan(self) -> None:
        try:
            mine = set(local_addresses())
            targets: list[str] = []
            for address in mine:
                prefix = address.rsplit(".", 1)[0]
                targets += [f"{prefix}.{n}" for n in range(1, 255) if f"{prefix}.{n}" not in mine]
            targets = list(dict.fromkeys(targets))
            self._event(f"Looking for devices on {len(targets)} addresses.")
            lock = threading.Lock()
            queue = list(targets)

            def worker() -> None:
                while not self._stop.is_set():
                    with lock:
                        if not queue:
                            return
                        address = queue.pop()
                    if not is_listening(address, self._port, SCAN_TIMEOUT):
                        continue
                    peer = fetch_info(address, self._port, timeout=3.0)
                    if peer is not None:
                        self.add_peer(peer)
                        self._on_announce(peer)

            workers = [threading.Thread(target=worker, daemon=True) for _ in range(SCAN_WORKERS)]
            for thread in workers:
                thread.start()
            for thread in workers:
                thread.join()
        finally:
            with self._lock:
                self._scanning = False

    # -- lifecycle -------------------------------------------------------
    def start(self) -> bool:
        if self._sock is not None:
            return True
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, "SO_REUSEPORT"):
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
                except OSError:
                    pass
            sock.bind(("", self._port))
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1 if self._loopback else 0)
            sock.settimeout(1.0)
        except OSError as exc:
            self.error = f"Nearby discovery is not available: {exc}"
            return False
        self._sock = sock
        self._stop.clear()
        joined = self._join_groups()
        self._event(f"Listening for devices on port {self._port}; multicast joined on {joined or 'no network'}.")
        for target in (self._listen, self._announce_loop, self._maintain_loop):
            thread = threading.Thread(target=target, name="nearby-discovery", daemon=True)
            thread.start()
            self._threads.append(thread)
        return True

    def _join_groups(self) -> str:
        """Join the group on every network adapter, not only the one Windows picks first."""
        sock = self._sock
        if sock is None:
            return ""
        names: list[str] = []
        for address in local_addresses() or ["0.0.0.0"]:
            if address in self._joined:
                continue
            try:
                membership = struct.pack("4s4s", socket.inet_aton(self._group), socket.inet_aton(address))
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, membership)
                self._joined.add(address)
                names.append(address)
            except OSError:
                continue
        return ", ".join(sorted(self._joined)) if self._joined else ""

    def stop(self) -> None:
        self._stop.set()
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        for thread in self._threads:
            thread.join(timeout=2.0)
        self._threads.clear()
        with self._lock:
            self._peers.clear()
            self._misses.clear()
        self._joined.clear()

    # -- loops -----------------------------------------------------------
    def announce(self) -> None:
        sock = self._sock
        if sock is None:
            return
        data = dumps(self._me().to_wire(announce=True))
        self._send_everywhere(sock, data)

    def _send_everywhere(self, sock: socket.socket, data: bytes) -> None:
        sent = False
        for address in local_addresses():
            try:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(address))
                sock.sendto(data, (self._group, self._port))
                sent = True
            except OSError:
                continue
        if not sent:
            try:
                sock.sendto(data, (self._group, self._port))
            except OSError:
                pass

    def _announce_loop(self) -> None:
        # Said a few times at the start, since one message is easily lost.
        for pause in (0.5, 1.5):
            self._join_groups()
            self.announce()
            if self._stop.wait(pause):
                return
        while not self._stop.is_set():
            self._join_groups()
            self.announce()
            self._stop.wait(ANNOUNCE_EVERY_SECONDS)

    def _maintain_loop(self) -> None:
        while not self._stop.wait(MAINTAIN_EVERY_SECONDS):
            self._maintain()

    def _reply(self, peer: DeviceInfo) -> None:
        """Answer an announcement so the other device lists us (LocalSend: HTTP register, else multicast)."""
        me = self._me()
        if register_with(peer, me, self._identity()):
            return
        self._event(f"Could not reach {peer.alias} at {peer.address}:{peer.port} to answer; replying by multicast.")
        sock = self._sock
        if sock is not None:
            self._send_everywhere(sock, dumps(me.to_wire(announce=False)))

    def _listen(self) -> None:
        while not self._stop.is_set():
            sock = self._sock
            if sock is None:
                return
            try:
                data, (address, _port) = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                return
            self.handle_datagram(data, address)

    def handle_datagram(self, data: bytes, address: str) -> None:
        try:
            message = json.loads(data)
        except ValueError:
            return
        peer = DeviceInfo.from_wire(message, address)
        if peer is None or peer.fingerprint == self._me().fingerprint:
            return
        self.add_peer(peer)
        if isinstance(message, dict) and (message.get("announce") or message.get("announcement")):
            self._on_announce(peer)
            if self._sock is not None:
                threading.Thread(target=self._reply, args=(peer,), name="nearby-reply", daemon=True).start()
