from __future__ import annotations

import os
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .paths import AppPaths


_STALE_SYSTEM_TEMP_SECONDS = 24 * 60 * 60


@dataclass(frozen=True)
class CacheUsage:
    files: int = 0
    bytes: int = 0

    @property
    def empty(self) -> bool:
        return self.files == 0 and self.bytes == 0


@dataclass(frozen=True)
class CacheClearResult:
    removed_files: int = 0
    removed_bytes: int = 0
    failed_paths: tuple[Path, ...] = ()


def _is_stale_system_temp(path: Path, now: float) -> bool:
    try:
        modified = path.lstat().st_mtime
    except OSError:
        return False
    return now - modified >= _STALE_SYSTEM_TEMP_SECONDS


def _cache_roots(paths: AppPaths) -> tuple[Path, ...]:
    roots = [
        paths.temporary,
        paths.app_data / "cache",
        paths.app_data / "caches",
    ]
    system_temp = Path(tempfile.gettempdir())
    now = time.time()
    try:
        roots.extend(
            path
            for path in system_temp.glob("ghostblood-gallery-dl-*")
            if (path.is_dir() or path.is_symlink())
            and _is_stale_system_temp(path, now)
        )
    except OSError:
        pass

    unique: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = os.path.normcase(str(root.resolve(strict=False)))
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return tuple(unique)


def _path_usage(path: Path) -> CacheUsage:
    if not path.exists() and not path.is_symlink():
        return CacheUsage()
    if path.is_symlink():
        return CacheUsage(files=1, bytes=0)
    if path.is_file():
        try:
            return CacheUsage(files=1, bytes=path.stat().st_size)
        except OSError:
            return CacheUsage(files=1, bytes=0)

    files = 0
    total = 0
    try:
        for child in path.rglob("*"):
            if child.is_symlink():
                files += 1
                continue
            if not child.is_file():
                continue
            files += 1
            try:
                total += child.stat().st_size
            except OSError:
                continue
    except OSError:
        return CacheUsage()
    return CacheUsage(files=files, bytes=total)


def disposable_cache_usage(paths: AppPaths) -> CacheUsage:
    files = 0
    total = 0
    for root in _cache_roots(paths):
        usage = _path_usage(root)
        files += usage.files
        total += usage.bytes
    return CacheUsage(files=files, bytes=total)


def clear_disposable_cache(paths: AppPaths) -> CacheClearResult:
    removed_files = 0
    removed_bytes = 0
    failed: list[Path] = []
    for root in _cache_roots(paths):
        if not root.exists() and not root.is_symlink():
            continue
        usage = _path_usage(root)
        try:
            if root.is_symlink() or root.is_file():
                root.unlink(missing_ok=True)
            else:
                shutil.rmtree(root)
        except OSError:
            failed.append(root)
        else:
            removed_files += usage.files
            removed_bytes += usage.bytes

    paths.temporary.mkdir(parents=True, exist_ok=True)
    return CacheClearResult(
        removed_files=removed_files,
        removed_bytes=removed_bytes,
        failed_paths=tuple(failed),
    )
