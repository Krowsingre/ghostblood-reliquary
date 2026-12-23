from __future__ import annotations

import json
import threading
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from ..atomic_write import set_aside_corrupt, write_text_atomic
from .base import RemoteError, RemoteSession
from .trust import TrustStore

SERVICE = "Ghostblood Reliquary"
PROTOCOLS = {"ftp": 21, "ftps": 21, "sftp": 22}
PROTOCOL_LABELS = {"ftp": "FTP (not encrypted)", "ftps": "FTPS (FTP over TLS)", "sftp": "SFTP (over SSH)"}


@dataclass
class SavedSite:
    name: str
    protocol: str
    host: str
    port: int
    user: str
    key_file: str = ""
    id: str = ""


class SiteStore:
    """Saved servers. Only the name, protocol, host, port and user name are kept."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._lock = threading.RLock()  # GB-027: the whole read-modify-write

    def list(self, *, for_write: bool = False) -> list[SavedSite]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            if for_write:
                set_aside_corrupt(self._path)
            return []
        sites = []
        for item in raw if isinstance(raw, list) else []:
            try:
                sites.append(SavedSite(
                    name=str(item["name"]), protocol=str(item["protocol"]), host=str(item["host"]),
                    port=int(item["port"]), user=str(item.get("user", "")),
                    key_file=str(item.get("key_file", "")), id=str(item["id"]),
                ))
            except (KeyError, TypeError, ValueError):
                continue
        return [s for s in sites if s.protocol in PROTOCOLS]

    def save(self, site: SavedSite) -> SavedSite:
        if site.protocol not in PROTOCOLS:
            raise ValueError("Unknown protocol")
        if not site.id:
            site.id = uuid.uuid4().hex
        if not site.port:
            site.port = PROTOCOLS[site.protocol]
        with self._lock:
            sites = [s for s in self.list(for_write=True) if s.id != site.id] + [site]
            self._write(sites)
        return site

    def remove(self, site_id: str) -> None:
        with self._lock:
            self._write([s for s in self.list(for_write=True) if s.id != site_id])
        PasswordVault.forget(site_id)

    def _write(self, sites: list[SavedSite]) -> None:
        data = [asdict(s) for s in sorted(sites, key=lambda s: s.name.casefold())]
        write_text_atomic(self._path, json.dumps(data, indent=1))


class PasswordVault:
    """Optional password storage in the system's own vault (Windows Credential Manager)."""

    @staticmethod
    def _keyring():
        try:
            import keyring
            from keyring.backends import fail

            if isinstance(keyring.get_keyring(), fail.Keyring):
                return None
            return keyring
        except Exception:  # noqa: BLE001 - a missing or broken vault just means "not available"
            return None

    @classmethod
    def available(cls) -> bool:
        return cls._keyring() is not None

    @classmethod
    def store(cls, site_id: str, password: str) -> bool:
        vault = cls._keyring()
        if vault is None:
            return False
        try:
            vault.set_password(SERVICE, site_id, password)
            return True
        except Exception:  # noqa: BLE001
            return False

    @classmethod
    def recall(cls, site_id: str) -> str | None:
        vault = cls._keyring()
        if vault is None:
            return None
        try:
            return vault.get_password(SERVICE, site_id)
        except Exception:  # noqa: BLE001
            return None

    @classmethod
    def forget(cls, site_id: str) -> None:
        vault = cls._keyring()
        if vault is not None:
            try:
                vault.delete_password(SERVICE, site_id)
            except Exception:  # noqa: BLE001
                pass


def connect(site: SavedSite, password: str, trust: TrustStore | None) -> RemoteSession:
    """Open a session. Raises UnknownIdentity when the server has not been trusted yet."""
    if site.protocol == "sftp":
        from .sftp import SftpSession

        return SftpSession(site.host, site.port, site.user, password, key_file=site.key_file, trust=trust)
    from .ftp import FtpSession

    return FtpSession(site.host, site.port, site.user, password, secure=site.protocol == "ftps", trust=trust)


def describe(site: SavedSite) -> str:
    return f"{site.name}  ({site.protocol}://{site.host}:{site.port})"


__all__ = ["SavedSite", "SiteStore", "PasswordVault", "connect", "describe", "RemoteError"]
