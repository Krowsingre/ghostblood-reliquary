from __future__ import annotations

import json
import threading
from pathlib import Path

from .base import ChangedIdentity, UnknownIdentity


class TrustStore:
    """Remembers which server keys and certificates the user accepted.

    Holds only the server name, port, kind and a fingerprint of its public key.
    """

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.Lock()

    def _load(self) -> dict:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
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
            data = self._load()
            data[self._key(host, port, kind)] = fingerprint
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(data, indent=1), encoding="utf-8")

    def forget(self, host: str, port: int, kind: str) -> None:
        with self._lock:
            data = self._load()
            if data.pop(self._key(host, port, kind), None) is not None:
                self._path.write_text(json.dumps(data, indent=1), encoding="utf-8")

    def clear(self) -> None:
        with self._lock:
            try:
                self._path.unlink()
            except OSError:
                pass
