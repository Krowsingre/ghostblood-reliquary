from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QStandardPaths


def resource_root() -> Path:
    """Return Ghostblood's read-only application resource root.

    Source runs read assets from the project root. PyInstaller folder releases
    expose collected resources through ``sys._MEIPASS``. Neither path is a
    writable application-data location and this module never creates or mutates
    anything below it.
    """
    if getattr(sys, "frozen", False):
        bundled_root = getattr(sys, "_MEIPASS", "")
        if bundled_root:
            return Path(bundled_root).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def _write_json_if_missing(path: Path, payload: dict) -> None:
    if path.exists():
        if not path.is_file():
            raise OSError(f"Ghostblood expected a file but found another object at {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, raw_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    os.close(fd)
    temporary = Path(raw_name)
    try:
        temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        try:
            os.link(temporary, path)
        except FileExistsError:
            pass
        except OSError:
            if not path.exists():
                os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@dataclass(frozen=True)
class AppPaths:
    """Canonical writable-data and read-only-resource boundaries.

    Everything Ghostblood creates at runtime lives below ``app_data``. The
    packaged resource fields point only at immutable application assets. Media
    executables have one replaceable private runtime under ``runtime`` and are
    never bundled with, or discovered beside, the application executable.
    """

    app_data: Path
    settings: Path
    history: Path
    profiles: Path
    temporary: Path
    logs: Path
    site_sessions: Path
    runtime: Path
    runtime_profiles: Path
    runtime_tools: Path
    packaged_data: Path
    packaged_ost: Path

    @classmethod
    def create(cls) -> "AppPaths":
        writable = QStandardPaths.writableLocation(
            QStandardPaths.StandardLocation.AppLocalDataLocation
        )
        app_data = Path(writable) if writable else Path.home() / ".ghostblood-reliquary"

        # Persistent user/application state. These paths survive application
        # replacement and are never stored in the packaged application tree.
        settings = app_data / "settings"
        history = app_data / "history"
        profiles = app_data / "profiles"
        logs = app_data / "logs"
        site_sessions = app_data / "site-sessions"

        # Replaceable/ephemeral application-owned state.
        temporary = app_data / "temporary"
        runtime = app_data / "runtime"
        runtime_profiles = runtime / "profiles"
        runtime_tools = runtime / "tools"

        writable_folders = (
            app_data,
            settings,
            history,
            profiles,
            temporary,
            logs,
            site_sessions,
            runtime,
            runtime_profiles,
            runtime_tools,
        )
        for folder in writable_folders:
            folder.mkdir(parents=True, exist_ok=True)
            if not folder.is_dir():
                raise OSError(f"Ghostblood expected a writable directory at {folder}")

        history_file = history / "download-history.json"
        _write_json_if_missing(
            history_file,
            {"completed": [], "cancelled": [], "failed": []},
        )

        profiles_file = profiles / "profiles.json"
        _write_json_if_missing(profiles_file, {"profiles": []})

        # Packaged assets are read-only application resources. Never mkdir,
        # migrate, hide, cache, or otherwise mutate these locations at runtime.
        packaged_data = resource_root() / "data"
        packaged_ost = packaged_data / "ost"

        return cls(
            app_data=app_data,
            settings=settings,
            history=history,
            profiles=profiles,
            temporary=temporary,
            logs=logs,
            site_sessions=site_sessions,
            runtime=runtime,
            runtime_profiles=runtime_profiles,
            runtime_tools=runtime_tools,
            packaged_data=packaged_data,
            packaged_ost=packaged_ost,
        )
