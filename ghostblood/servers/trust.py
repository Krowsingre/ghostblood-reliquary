from __future__ import annotations

import json
import threading
from pathlib import Path

from ..atomic_write import set_aside_corrupt, write_text_atomic
from .base import ChangedIdentity, UnknownIdentity


class TrustStore:
    """Remembers which server keys and certificates the user accepted.

    Holds only the server name, port, kind and a fingerprint of its public key.
    """

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()

    def _load(self, *, for_write: bool = False) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            data = None
        if isinstance(data, dict):
            return data
        if for_write:
            set_aside_corrupt(self._path)  # GB-027: keep the unreadable copy
        return {}

    @staticmethod
    def _key(host: str, port: int, kind: str) -> str:
        return f"{kind}|{host.lower()}|{port}"

    def check(self, host: str, port: int, kind: str, fingerprint: str) -> None:
        known = self._load().get(self._key(host, port, kind))
        if known is None:
            raise UnknownIdentity(host, port, kind, fingerprint)
        if known != fingerprint:
            raise ChangedIdentity(host, port, kind, fingerprint)

    def trust(self, host: str, port: int, kind: str, fingerprint: str) -> None:
        with self._lock:
            data = self._load(for_write=True)
            data[self._key(host, port, kind)] = fingerprint
            write_text_atomic(self._path, json.dumps(data, indent=1))

    def forget(self, host: str, port: int, kind: str) -> None:
        with self._lock:
            data = self._load(for_write=True)
            if data.pop(self._key(host, port, kind), None) is not None:
                write_text_atomic(self._path, json.dumps(data, indent=1))

    def clear(self) -> None:
        with self._lock:
            try:
                self._path.unlink()
            except OSError:
                pass
