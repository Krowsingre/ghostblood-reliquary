from __future__ import annotations

import functools
import json
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .atomic_write import write_text_atomic
from .runtime_tools import sandbox_program_ready


PROFILE_SCHEMA_VERSION = 3
SUPPORTED_HANDLERS = ("yt-dlp", "gallery-dl")

_HANDLER_DESCRIPTIONS = {
    "yt-dlp": "General audio and video downloader using yt-dlp.",
    "gallery-dl": "General media downloader using gallery-dl.",
}
_HANDLER_PROGRAMS = {
    "yt-dlp": ("yt-dlp",),
    "gallery-dl": ("gallery-dl",),
}

@dataclass
class DownloadProfile:
    id: str
    name: str
    handler: str
    enabled: bool = True
    supports_audio: bool = True
    supports_video: bool = True
    subfolder: str = ""
    description: str = ""

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "DownloadProfile":
        handler = str(value.get("handler", "")).strip().lower()
        if handler not in SUPPORTED_HANDLERS:
            raise ValueError(f"Unsupported profile handler: {handler or 'missing'}")
        return cls(
            id=handler,
            name=handler,
            handler=handler,
            enabled=bool(value.get("enabled", True)),
            supports_audio=bool(value.get("supports_audio", True)),
            supports_video=bool(value.get("supports_video", True)),
            subfolder=str(value.get("subfolder", "")).strip(),
            description=_HANDLER_DESCRIPTIONS[handler],
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def supports_mode(self, mode: str) -> bool:
        if mode == "audio":
            return self.supports_audio
        if mode == "video":
            return self.supports_video
        return False

    def required_programs(self) -> tuple[str, ...]:
        return _HANDLER_PROGRAMS.get(self.handler, ())

    def missing_programs(self) -> list[str]:
        return [name for name in self.required_programs() if not sandbox_program_ready(name)]


def default_profiles() -> list[DownloadProfile]:
    return [
        DownloadProfile(
            id=handler,
            name=handler,
            handler=handler,
            description=_HANDLER_DESCRIPTIONS[handler],
        )
        for handler in SUPPORTED_HANDLERS
    ]


_STORE_LOCKS: dict[str, threading.RLock] = {}
_STORE_LOCKS_GUARD = threading.Lock()


def _serialized(method):
    """GB-027: a whole read-modify-write runs alone, across every store of one file."""

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)

    return wrapper


class ProfileStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        key = str(Path(path).resolve())
        with _STORE_LOCKS_GUARD:
            self._lock = _STORE_LOCKS.setdefault(key, threading.RLock())
        self._ensure_initialized()

    @staticmethod
    def _normalized_profiles(raw_profiles: Any) -> list[DownloadProfile]:
        profiles: list[DownloadProfile] = []
        used_handlers: set[str] = set()
        if not isinstance(raw_profiles, list):
            return profiles

        for value in raw_profiles:
            if not isinstance(value, dict):
                continue
            try:
                profile = DownloadProfile.from_dict(value)
            except ValueError:
                continue
            if profile.handler in used_handlers:
                continue
            profiles.append(profile)
            used_handlers.add(profile.handler)
        return profiles

    @_serialized
    def _ensure_initialized(self) -> None:
        try:
            current = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            current = None

        is_current_schema = (
            isinstance(current, dict)
            and current.get("schema_version") == PROFILE_SCHEMA_VERSION
        )
        raw_profiles = current.get("profiles", []) if is_current_schema else []
        profiles = self._normalized_profiles(raw_profiles)

        # An empty profile list is a valid fresh-install state. Older schema
        # layouts are not inferred or migrated by the current product. Profiles
        # are installed explicitly by Initial Setup or update/bootstrap.
        normalized = {
            "schema_version": PROFILE_SCHEMA_VERSION,
            "initialized": True,
            "profiles": [profile.to_dict() for profile in profiles],
        }
        if current != normalized:
            self._write_payload(normalized)

    def load(self) -> list[DownloadProfile]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Could not read the profile list: {exc}") from exc

        if not isinstance(data, dict) or data.get("schema_version") != PROFILE_SCHEMA_VERSION:
            raise RuntimeError("The profile list does not use the current Ghostblood schema.")
        return self._normalized_profiles(data.get("profiles", []))

    def _write_payload(self, payload: dict[str, Any]) -> None:
        # GB-027: unique temporary name and fsync, not a fixed profiles.tmp.
        write_text_atomic(self.path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")

    @_serialized
    def save(self, profiles: list[DownloadProfile]) -> None:
        normalized: list[DownloadProfile] = []
        used_handlers: set[str] = set()
        for profile in profiles:
            if profile.handler not in SUPPORTED_HANDLERS or profile.handler in used_handlers:
                continue
            normalized.append(
                DownloadProfile(
                    id=profile.handler,
                    name=profile.handler,
                    handler=profile.handler,
                    enabled=profile.enabled,
                    supports_audio=profile.supports_audio,
                    supports_video=profile.supports_video,
                    subfolder=profile.subfolder.strip(),
                    description=_HANDLER_DESCRIPTIONS[profile.handler],
                )
            )
            used_handlers.add(profile.handler)

        payload = {
            "schema_version": PROFILE_SCHEMA_VERSION,
            "initialized": True,
            "profiles": [profile.to_dict() for profile in normalized],
        }
        self._write_payload(payload)

    @_serialized
    def ensure_handler(self, handler: str) -> DownloadProfile:
        normalized = str(handler or "").strip().lower()
        if normalized not in SUPPORTED_HANDLERS:
            raise ValueError(f"Unsupported handler: {normalized}")
        profiles = self.load()
        for profile in profiles:
            if profile.handler == normalized:
                return profile
        profile = DownloadProfile(
            id=normalized,
            name=normalized,
            handler=normalized,
            description=_HANDLER_DESCRIPTIONS[normalized],
        )
        profiles.append(profile)
        self.save(profiles)
        return profile

    def has_profiles(self) -> bool:
        return bool(self.load())

    @_serialized
    def replace(self, profile_id: str, replacement: DownloadProfile) -> None:
        profiles = self.load()
        for index, profile in enumerate(profiles):
            if profile.id == profile_id:
                if replacement.handler != profile_id and any(
                    item.handler == replacement.handler for item in profiles
                ):
                    raise ValueError(f'The "{replacement.handler}" handler is already configured.')
                profiles[index] = replacement
                self.save(profiles)
                return
        raise KeyError(profile_id)

    @_serialized
    def remove(self, profile_id: str) -> None:
        profiles = [profile for profile in self.load() if profile.id != profile_id]
        self.save(profiles)

    @_serialized
    def append(self, profile: DownloadProfile) -> None:
        profiles = self.load()
        if any(existing.handler == profile.handler for existing in profiles):
            raise ValueError(f'The "{profile.handler}" handler is already configured.')
        profiles.append(profile)
        self.save(profiles)

    @_serialized
    def move(self, profile_id: str, offset: int) -> int:
        profiles = self.load()
        index = next(
            (position for position, profile in enumerate(profiles) if profile.id == profile_id),
            -1,
        )
        if index < 0:
            return -1
        target = max(0, min(len(profiles) - 1, index + offset))
        if target != index:
            profile = profiles.pop(index)
            profiles.insert(target, profile)
            self.save(profiles)
        return target

    @_serialized
    def reorder(self, profile_ids: list[str]) -> None:
        profiles = self.load()
        by_id = {profile.id: profile for profile in profiles}
        if len(profile_ids) != len(profiles) or set(profile_ids) != set(by_id):
            raise ValueError("The reordered profile list does not match the saved profiles.")
        self.save([by_id[profile_id] for profile_id in profile_ids])





def is_probable_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except ValueError:
        return False
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)
