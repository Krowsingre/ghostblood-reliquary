from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

PORT = 53317
MULTICAST_GROUP = "224.0.0.167"
API = "/api/localsend/v2"
PROTOCOL_VERSION = "2.0"


@dataclass
class DeviceInfo:
    alias: str
    fingerprint: str
    port: int = PORT
    protocol: str = "https"
    version: str = PROTOCOL_VERSION
    device_model: str = "Ghostblood"
    device_type: str = "desktop"
    download: bool = False
    address: str = ""  # filled in from the sender, never taken from the message
    last_seen: float = 0.0

    def to_wire(self, *, announce: bool | None = None) -> dict:
        wire = {
            "alias": self.alias,
            "version": self.version,
            "deviceModel": self.device_model,
            "deviceType": self.device_type,
            "fingerprint": self.fingerprint,
            "port": self.port,
            "protocol": self.protocol,
            "download": self.download,
        }
        if announce is not None:
            wire["announce"] = announce
            wire["announcement"] = announce  # older LocalSend versions use this name
        return wire

    @classmethod
    def from_wire(cls, data: object, address: str = "") -> "DeviceInfo | None":
        if not isinstance(data, dict):
            return None
        alias = str(data.get("alias") or "").strip()[:60]
        fingerprint = str(data.get("fingerprint") or "").strip().lower()
        try:
            port = int(data.get("port", PORT))
        except (TypeError, ValueError):
            return None
        if not alias or not fingerprint or not 0 < port < 65536:
            return None
        protocol = "http" if str(data.get("protocol")) == "http" else "https"
        return cls(
            alias=alias,
            fingerprint=fingerprint,
            port=port,
            protocol=protocol,
            version=str(data.get("version") or PROTOCOL_VERSION)[:10],
            device_model=str(data.get("deviceModel") or "")[:60],
            device_type=str(data.get("deviceType") or "desktop")[:20],
            download=bool(data.get("download", False)),
            address=address,
        )


@dataclass
class FileMeta:
    id: str
    file_name: str
    size: int
    file_type: str = "application/octet-stream"
    sha256: str = ""

    def to_wire(self) -> dict:
        wire = {"id": self.id, "fileName": self.file_name, "size": self.size, "fileType": self.file_type}
        if self.sha256:
            wire["sha256"] = self.sha256
        return wire

    @classmethod
    def from_wire(cls, key: str, data: object) -> "FileMeta | None":
        if not isinstance(data, dict):
            return None
        try:
            size = int(data.get("size", -1))
        except (TypeError, ValueError):
            return None
        name = str(data.get("fileName") or "")
        if size < 0 or not name:
            return None
        return cls(
            id=str(data.get("id") or key)[:80],
            file_name=name,
            size=size,
            file_type=str(data.get("fileType") or "application/octet-stream")[:100],
            sha256=str(data.get("sha256") or "").lower()[:64],
        )


_BAD_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def safe_relative_name(file_name: str) -> list[str] | None:
    """Split a received file name into safe folder parts, or None if it is unsafe.

    Names come from another device, so anything that could leave the receive
    folder (absolute paths, "..", drive letters) is refused outright.
    """
    text = str(file_name).replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        return None
    parts: list[str] = []
    for part in text.split("/"):
        if part in {"", "."}:
            continue
        if part == "..":
            return None
        cleaned = _BAD_CHARS.sub("_", part).rstrip(". ")[:150]
        if not cleaned:
            return None
        if cleaned.split(".")[0].casefold() in _RESERVED:
            cleaned = "_" + cleaned
        parts.append(cleaned)
    return parts or None


def dumps(value: object) -> bytes:
    return json.dumps(value, separators=(",", ":")).encode("utf-8")
