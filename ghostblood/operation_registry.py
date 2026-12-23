"""Operation ownership (plan 4.7 / GB-028): an opt-in preference, off by default.

With "Stricter Task Coordination" on, each operation takes the resources it
uses before it starts, all at once or not at all, and gives them back exactly
once when it ends. Several operations may share a resource; one that needs it
alone (cache clearing, replacing a tool) is refused while anyone holds it, and
the reverse. Nothing ever waits: a refused start says why and does not start.

The GB-007 busy check (``_operation_active``) stays on underneath in both
modes; this registry only adds protection on top of it.
"""
from __future__ import annotations

import threading
from enum import Enum

SETTING_KEY = "advanced/strict_coordination"


class Resource(str, Enum):
    RUNTIME = "runtime executables"
    DOWNLOAD_STAGING = "download staging"
    TRANSFER_STAGING = "transfer staging"
    SESSION_FILES = "session files"
    MAINTENANCE = "maintenance"
    PUBLICATION = "destination publication"
    SHUTDOWN = "application shutdown"


SHARED = "shared"
EXCLUSIVE = "exclusive"


class OperationRegistry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._held: dict[str, dict[Resource, str]] = {}  # owner -> resource -> mode

    def try_acquire(self, owner: str, wanted: dict[Resource, str]) -> bool:
        """Take every resource in ``wanted`` atomically, or none. No upgrades."""
        with self._lock:
            if owner in self._held:
                return False  # one set per owner; release first
            for resource, mode in wanted.items():
                for other, held in self._held.items():
                    theirs = held.get(resource)
                    if theirs is None:
                        continue
                    if mode == EXCLUSIVE or theirs == EXCLUSIVE:
                        return False
            self._held[owner] = dict(wanted)
            return True

    def release(self, owner: str) -> bool:
        """Give back everything ``owner`` holds. True the first time only."""
        with self._lock:
            return self._held.pop(owner, None) is not None

    def holder_of(self, resource: Resource) -> list[str]:
        with self._lock:
            return [owner for owner, held in self._held.items() if resource in held]

    def idle(self) -> bool:
        with self._lock:
            return not self._held

    def clear(self) -> None:
        with self._lock:
            self._held.clear()


DOWNLOAD_SET = {Resource.RUNTIME: SHARED, Resource.DOWNLOAD_STAGING: SHARED, Resource.PUBLICATION: SHARED}
INSPECT_SET = {Resource.RUNTIME: SHARED, Resource.SESSION_FILES: SHARED}
PREVIEW_SET = {Resource.RUNTIME: SHARED}
CACHE_CLEAR_SET = {Resource.DOWNLOAD_STAGING: EXCLUSIVE, Resource.SESSION_FILES: EXCLUSIVE,
                   Resource.MAINTENANCE: EXCLUSIVE}
TOOL_REPLACE_SET = {Resource.RUNTIME: EXCLUSIVE, Resource.MAINTENANCE: EXCLUSIVE}


class CoordinationMixin:
    """Window glue. Requires ``settings``, ``_operation_active`` and ``_profile_update_active``."""

    def _coordination(self) -> OperationRegistry:
        registry = getattr(self, "_operations", None)
        if registry is None:
            registry = self._operations = OperationRegistry()
            self._strict_mode = False
        return registry

    def _strict_coordination(self) -> bool:
        """The preference, adopted only while nothing runs (V7A-020)."""
        registry = self._coordination()
        try:
            wanted = bool(self.settings.value(SETTING_KEY, False, type=bool))
        except Exception:  # noqa: BLE001
            wanted = False
        if wanted != self._strict_mode and registry.idle():
            busy = self._operation_active()
            updating = getattr(self, "_profile_update_active", lambda: False)()
            if not busy and not updating:
                self._strict_mode = wanted
        return self._strict_mode

    def _own(self, owner: str, wanted: dict[Resource, str]) -> bool:
        """Off: always True (GB-007 alone). On: atomic acquire or refuse."""
        if not self._strict_coordination():
            return True
        return self._coordination().try_acquire(owner, wanted)

    def _disown(self, owner: str) -> None:
        self._coordination().release(owner)
