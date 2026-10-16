from __future__ import annotations

import json
import socket
import struct
import threading
import time
from typing import Callable

from .protocol import MULTICAST_GROUP, PORT, DeviceInfo, dumps

PEER_TTL_SECONDS = 25.0
ANNOUNCE_EVERY_SECONDS = 6.0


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
    ) -> None:
        self._me = me
        self._on_announce = on_announce or (lambda _peer: None)
        self._port, self._group, self._loopback = port, group, loopback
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
            self._peers[peer.fingerprint] = peer

    def peers(self) -> list[DeviceInfo]:
        cutoff = time.monotonic() - PEER_TTL_SECONDS
        with self._lock:
            for key in [k for k, p in self._peers.items() if p.last_seen < cutoff and not p.download]:
                del self._peers[key]
            return sorted(self._peers.values(), key=lambda p: p.alias.casefold())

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
            membership = struct.pack("4sl", socket.inet_aton(self._group), socket.INADDR_ANY)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, membership)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1 if self._loopback else 0)
            sock.settimeout(1.0)
        except OSError as exc:
            self.error = f"Nearby discovery is not available: {exc}"
            return False
        self._sock = sock
        self._stop.clear()
        for target in (self._listen, self._announce_loop):
            thread = threading.Thread(target=target, name="nearby-discovery", daemon=True)
            thread.start()
            self._threads.append(thread)
        return True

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

    # -- loops -----------------------------------------------------------
    def announce(self) -> None:
        sock = self._sock
        if sock is None:
            return
        try:
            sock.sendto(dumps(self._me().to_wire(announce=True)), (self._group, self._port))
        except OSError:
            pass

    def _announce_loop(self) -> None:
        while not self._stop.is_set():
            self.announce()
            self._stop.wait(ANNOUNCE_EVERY_SECONDS)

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
        if isinstance(message, dict) and message.get("announce"):
            self._on_announce(peer)
