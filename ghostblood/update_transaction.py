from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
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


class RecoveryOutcome(str, Enum):
    """What recovery of an interrupted runtime update found and did (RP-009).

    Never test an outcome for truthiness: use ``runtime_usable`` and
    ``allows_mutation``. A usable runtime is not permission to change it.
    """

    NO_RECOVERY_REQUIRED = "no-recovery-required"
    COMMITTED_CLEANUP_COMPLETED = "committed-cleanup-completed"
    COMMITTED_CLEANUP_PENDING = "committed-cleanup-pending"
    ROLLBACK_COMPLETED = "rollback-completed"
    RECOVERY_FAILED = "recovery-failed"
    JOURNAL_INVALID = "journal-invalid"
    MANUAL_INTERVENTION_REQUIRED = "manual-intervention-required"

    def __bool__(self) -> bool:  # pragma: no cover - guard against old boolean callers
        raise TypeError("RecoveryOutcome has no truth value; check runtime_usable or allows_mutation.")

    @property
    def runtime_usable(self) -> bool:
        """The runtime files are in a known, consistent state and may be published."""
        return self in {
            RecoveryOutcome.NO_RECOVERY_REQUIRED,
            RecoveryOutcome.COMMITTED_CLEANUP_COMPLETED,
            RecoveryOutcome.COMMITTED_CLEANUP_PENDING,
            RecoveryOutcome.ROLLBACK_COMPLETED,
        }

    @property
    def allows_mutation(self) -> bool:
        """A new runtime update may start (the journal location is free)."""
        return self in {
            RecoveryOutcome.NO_RECOVERY_REQUIRED,
            RecoveryOutcome.COMMITTED_CLEANUP_COMPLETED,
            RecoveryOutcome.ROLLBACK_COMPLETED,
        }

    @property
    def restored(self) -> bool:
        return self is RecoveryOutcome.ROLLBACK_COMPLETED


def _fsync_file(path: Path) -> None:
    try:
        with open(path, "rb+") as handle:
            os.fsync(handle.fileno())
    except OSError:
        pass  # best effort: some file systems refuse fsync


def _fsync_dir(path: Path) -> None:
    if os.name == "nt":
        return  # Windows cannot open a directory for fsync; NTFS journals metadata
    try:
        fd = os.open(str(path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # A unique temp name keeps two writers (or a crashed earlier write) apart.
    temporary = path.with_name(f".{path.name}.{os.getpid()}-{uuid.uuid4().hex[:8]}.tmp")
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        _fsync_dir(path.parent)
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
        _fsync_file(temporary)
        os.replace(temporary, destination)
        _fsync_dir(destination.parent)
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


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_manifest(active: Path) -> dict | None:
    payload = _read_json(active / "manifest.json")
    if not isinstance(payload, dict):
        return None
    try:
        if int(payload.get("schema_version", 0)) != _SCHEMA_VERSION:
            return None
    except (TypeError, ValueError):
        return None
    if not isinstance(payload.get("entries"), list):
        return None
    return payload


def _marker_valid(marker_path: Path, manifest: dict | None) -> bool:
    """A commit marker counts only if it parses, has our schema and our transaction id.

    Journals written before transaction ids existed (no id in the manifest or
    the marker) are accepted when both lack one, so an older install recovers.
    """
    marker = _read_json(marker_path)
    if not isinstance(marker, dict):
        return False
    try:
        if int(marker.get("schema_version", 0)) != _SCHEMA_VERSION:
            return False
    except (TypeError, ValueError):
        return False
    if manifest is None:
        return False
    expected = str(manifest.get("transaction_id") or "")
    return str(marker.get("transaction_id") or "") == expected


def _snapshots_present(app_data: Path, active: Path, manifest: dict) -> bool:
    for entry in manifest.get("entries", []):
        if not isinstance(entry, dict):
            return False
        if entry.get("existed") and not (active / "files" / Path(str(entry.get("path", "")))).is_file():
            return False
    return True


def _targets_untouched(app_data: Path, active: Path, manifest: dict) -> bool:
    """Every protected target still equals its snapshot (no mutation happened)."""
    for entry in manifest.get("entries", []):
        relative = Path(str(entry.get("path", "")))
        target = app_data / relative
        if entry.get("existed"):
            snapshot = active / "files" / relative
            try:
                if not target.is_file() or _sha256(target) != _sha256(snapshot):
                    return False
            except OSError:
                return False
        elif target.exists():
            return False
    return True


def _remove_journal(active: Path) -> bool:
    shutil.rmtree(active, ignore_errors=True)
    return not active.exists()


def recover_interrupted_update(app_data: Path | str) -> RecoveryOutcome:
    """Bring the runtime back to a known state after an interrupted update.

    The journal folder is published only after every protected target has been
    snapshotted and the manifest written. A valid commit marker means the new
    files were verified: keep them and only clean up. Otherwise restore the
    snapshot. Recovery material that cannot be trusted is never thrown away.
    """
    app_data = Path(app_data)
    active = active_update_root(app_data)
    if not active.exists():
        return RecoveryOutcome.NO_RECOVERY_REQUIRED
    if not active.is_dir():
        return RecoveryOutcome.MANUAL_INTERVENTION_REQUIRED
    manifest = _read_manifest(active)
    marker = active / "committed.json"
    if marker.exists():
        if _marker_valid(marker, manifest):
            if _remove_journal(active):
                return RecoveryOutcome.COMMITTED_CLEANUP_COMPLETED
            return RecoveryOutcome.COMMITTED_CLEANUP_PENDING
        # A marker that cannot be trusted: the update may or may not have
        # committed. Keep everything for a person to look at.
        return RecoveryOutcome.MANUAL_INTERVENTION_REQUIRED
    if manifest is None:
        return RecoveryOutcome.JOURNAL_INVALID
    if not _snapshots_present(app_data, active, manifest):
        return RecoveryOutcome.MANUAL_INTERVENTION_REQUIRED
    if _targets_untouched(app_data, active, manifest):
        # Nothing changed yet: the journal is safe to drop.
        return RecoveryOutcome.ROLLBACK_COMPLETED if _remove_journal(active) else RecoveryOutcome.RECOVERY_FAILED
    try:
        _restore_snapshot(app_data, active)
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError):
        return RecoveryOutcome.RECOVERY_FAILED
    if not _targets_untouched(app_data, active, manifest):
        return RecoveryOutcome.RECOVERY_FAILED  # do not trust a restore just because it raised nothing
    if not _remove_journal(active):
        # The files are restored; a leftover journal would only restore the
        # same files again, which is harmless, but it blocks new updates.
        return RecoveryOutcome.RECOVERY_FAILED
    return RecoveryOutcome.ROLLBACK_COMPLETED


@dataclass
class UpdateTransaction:
    app_data: Path
    targets: tuple[Path | str, ...]
    label: str = "update"
    _active: bool = False
    transaction_id: str = ""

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
        self.transaction_id = ""

    @property
    def active(self) -> bool:
        return self._active

    def begin(self) -> "UpdateTransaction":
        recovery = recovery_root(self.app_data)
        recovery.mkdir(parents=True, exist_ok=True)
        if active_update_root(self.app_data).exists():
            outcome = recover_interrupted_update(self.app_data)
            if not outcome.allows_mutation or active_update_root(self.app_data).exists():
                raise RuntimeError(
                    "Ghostblood could not recover the previous interrupted update transaction "
                    f"({outcome.value}); its recovery files were kept."
                )
        self.transaction_id = uuid.uuid4().hex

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
                    _fsync_file(snapshot)
                entries.append({"path": relative.as_posix(), "existed": existed})

            _write_json_atomic(
                stage / "manifest.json",
                {
                    "schema_version": _SCHEMA_VERSION,
                    "transaction_id": self.transaction_id,
                    "label": self.label,
                    "prepared_at": datetime.now(timezone.utc).isoformat(),
                    "entries": entries,
                },
            )
            os.replace(stage, active_update_root(self.app_data))
            _fsync_dir(recovery)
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
                "transaction_id": self.transaction_id,
                "label": self.label,
                "committed_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        self._active = False
        # If this cleanup fails, the next recovery sees a valid marker and keeps
        # the committed files (COMMITTED_CLEANUP_PENDING), never rolling them back.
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
