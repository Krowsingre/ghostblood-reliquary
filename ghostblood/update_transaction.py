from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


_SCHEMA_VERSION = 1
_RECOVERY_DIR = "recovery"
_ACTIVE_DIR = "active-update"
_LAST_KNOWN_GOOD_DIR = "last-known-good"


def recovery_root(app_data: Path | str) -> Path:
    return Path(app_data) / _RECOVERY_DIR


def active_update_root(app_data: Path | str) -> Path:
    return recovery_root(app_data) / _ACTIVE_DIR


def last_known_good_root(app_data: Path | str) -> Path:
    return recovery_root(app_data) / _LAST_KNOWN_GOOD_DIR


def _relative_target(app_data: Path, target: Path) -> Path:
    root = app_data.resolve(strict=False)
    resolved = target.resolve(strict=False)
    try:
        relative = resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("Update transactions may only protect Ghostblood application-data files.") from exc
    if not relative.parts or relative.parts[0].casefold() == _RECOVERY_DIR.casefold():
        raise ValueError("Ghostblood recovery storage cannot protect itself.")
    return relative


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # A unique temp name keeps two writers (or a crashed earlier write) apart.
    temporary = path.with_name(f".{path.name}.{os.getpid()}-{uuid.uuid4().hex[:8]}.tmp")
    try:
        temporary.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _copy_file_atomic(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, raw_name = tempfile.mkstemp(prefix=f".{destination.name}.", dir=str(destination.parent))
    os.close(fd)
    temporary = Path(raw_name)
    try:
        shutil.copy2(source, temporary)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _normalize_targets(app_data: Path, targets: Iterable[Path | str]) -> tuple[tuple[Path, Path], ...]:
    normalized: list[tuple[Path, Path]] = []
    seen: set[str] = set()
    for raw in targets:
        target = Path(raw)
        if not target.is_absolute():
            target = app_data / target
        relative = _relative_target(app_data, target)
        key = os.path.normcase(str(relative))
        if key in seen:
            continue
        seen.add(key)
        normalized.append((target, relative))
    return tuple(normalized)


def _restore_snapshot(app_data: Path, snapshot_root: Path) -> None:
    manifest_path = snapshot_root / "manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    if int(payload.get("schema_version", 0)) != _SCHEMA_VERSION:
        raise RuntimeError("Ghostblood update rollback metadata is not compatible with this build.")
    entries = payload.get("entries", [])
    if not isinstance(entries, list):
        raise RuntimeError("Ghostblood update rollback metadata is invalid.")

    for entry in entries:
        if not isinstance(entry, dict):
            raise RuntimeError("Ghostblood update rollback metadata is invalid.")
        relative = Path(str(entry.get("path", "")))
        target = app_data / relative
        _relative_target(app_data, target)
        existed = bool(entry.get("existed", False))
        snapshot = snapshot_root / "files" / relative
        if existed:
            if not snapshot.is_file():
                raise RuntimeError(f"Ghostblood rollback snapshot is missing {relative}.")
            if target.exists() and target.is_dir():
                shutil.rmtree(target)
            _copy_file_atomic(snapshot, target)
        else:
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=False)
            else:
                target.unlink(missing_ok=True)


def recover_interrupted_update(app_data: Path | str) -> bool:
    """Restore the exact pre-update snapshot when activation was interrupted.

    The transaction directory is published only after every protected target has
    been snapshotted and the manifest has been written. If it exists on startup,
    an update reached the mutation boundary but never committed.
    """
    app_data = Path(app_data)
    active = active_update_root(app_data)
    if not active.is_dir():
        return False
    # A durable commit marker is written only after every activation and
    # metadata check succeeds. If cleanup itself was interrupted after that
    # marker, preserve the committed state and remove only the stale journal.
    if (active / "committed.json").is_file():
        shutil.rmtree(active, ignore_errors=True)
        return False
    try:
        _restore_snapshot(app_data, active)
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
        return False
    shutil.rmtree(active, ignore_errors=True)
    return True


@dataclass
class UpdateTransaction:
    app_data: Path
    targets: tuple[Path | str, ...]
    label: str = "update"
    _active: bool = False

    def __init__(
        self,
        app_data: Path | str,
        targets: Iterable[Path | str],
        *,
        label: str = "update",
    ) -> None:
        self.app_data = Path(app_data)
        self.targets = tuple(targets)
        self.label = str(label or "update").strip() or "update"
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def begin(self) -> "UpdateTransaction":
        recovery = recovery_root(self.app_data)
        recovery.mkdir(parents=True, exist_ok=True)
        if active_update_root(self.app_data).exists():
            if not recover_interrupted_update(self.app_data):
                raise RuntimeError("Ghostblood could not recover the previous interrupted update transaction.")

        pairs = _normalize_targets(self.app_data, self.targets)
        stage = Path(tempfile.mkdtemp(prefix=".active-update-", dir=str(recovery)))
        try:
            entries: list[dict[str, object]] = []
            for target, relative in pairs:
                if target.exists() and target.is_dir():
                    raise ValueError(f"Update transactions currently protect files, not directories: {relative}")
                existed = target.is_file()
                if existed:
                    snapshot = stage / "files" / relative
                    snapshot.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, snapshot)
                entries.append({"path": relative.as_posix(), "existed": existed})

            _write_json_atomic(
                stage / "manifest.json",
                {
                    "schema_version": _SCHEMA_VERSION,
                    "label": self.label,
                    "prepared_at": datetime.now(timezone.utc).isoformat(),
                    "entries": entries,
                },
            )
            os.replace(stage, active_update_root(self.app_data))
            self._active = True
            return self
        except Exception:
            shutil.rmtree(stage, ignore_errors=True)
            raise

    def commit(self) -> None:
        if not self._active:
            return
        active = active_update_root(self.app_data)
        _write_json_atomic(
            active / "committed.json",
            {
                "schema_version": _SCHEMA_VERSION,
                "label": self.label,
                "committed_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        self._active = False
        shutil.rmtree(active, ignore_errors=True)

    def rollback(self) -> None:
        if not self._active:
            return
        active = active_update_root(self.app_data)
        _restore_snapshot(self.app_data, active)
        shutil.rmtree(active, ignore_errors=True)
        self._active = False


def _load_lkg_manifest(root: Path) -> dict:
    path = root / "manifest.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"schema_version": _SCHEMA_VERSION, "entries": {}}
    if not isinstance(payload, dict):
        return {"schema_version": _SCHEMA_VERSION, "entries": {}}
    try:
        schema = int(payload.get("schema_version", 0))
    except (TypeError, ValueError):
        schema = 0
    if schema != _SCHEMA_VERSION:
        return {"schema_version": _SCHEMA_VERSION, "entries": {}}
    if not isinstance(payload.get("entries"), dict):
        payload["entries"] = {}
    return payload


def publish_last_known_good(
    app_data: Path | str,
    targets: Iterable[Path | str],
    *,
    label: str = "verified-active-state",
) -> tuple[Path, ...]:
    """Persist verified active files as component-level Last Known Good copies.

    Callers are responsible for passing only files they have already verified.
    Existing LKG entries for unrelated components are retained.
    """
    app_data = Path(app_data)
    root = last_known_good_root(app_data)
    files_root = root / "files"
    root.mkdir(parents=True, exist_ok=True)
    payload = _load_lkg_manifest(root)
    entries: dict[str, dict] = payload.setdefault("entries", {})
    captured: list[Path] = []

    for target, relative in _normalize_targets(app_data, targets):
        if not target.is_file():
            continue
        destination = files_root / relative
        _copy_file_atomic(target, destination)
        stat = destination.stat()
        entries[relative.as_posix()] = {
            "sha256": _sha256(destination),
            "size": stat.st_size,
            "label": str(label),
            "captured_at": datetime.now(timezone.utc).isoformat(),
        }
        captured.append(target)

    payload["schema_version"] = _SCHEMA_VERSION
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_json_atomic(root / "manifest.json", payload)
    return tuple(captured)


def last_known_good_copy(app_data: Path | str, target: Path | str) -> Path | None:
    app_data = Path(app_data)
    target = Path(target)
    if not target.is_absolute():
        target = app_data / target
    relative = _relative_target(app_data, target)
    root = last_known_good_root(app_data)
    payload = _load_lkg_manifest(root)
    entry = payload.get("entries", {}).get(relative.as_posix())
    candidate = root / "files" / relative
    if not isinstance(entry, dict) or not candidate.is_file():
        return None
    expected_size = int(entry.get("size", -1))
    expected_digest = str(entry.get("sha256", "")).strip().lower()
    try:
        if expected_size >= 0 and candidate.stat().st_size != expected_size:
            return None
        if expected_digest and _sha256(candidate).lower() != expected_digest:
            return None
    except OSError:
        return None
    return candidate


def restore_last_known_good_file(app_data: Path | str, target: Path | str) -> bool:
    app_data = Path(app_data)
    target = Path(target)
    if not target.is_absolute():
        target = app_data / target
    candidate = last_known_good_copy(app_data, target)
    if candidate is None:
        return False
    try:
        if target.exists() and target.is_dir():
            shutil.rmtree(target)
        _copy_file_atomic(candidate, target)
    except OSError:
        return False
    return True
