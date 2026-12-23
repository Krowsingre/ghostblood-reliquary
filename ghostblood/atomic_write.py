"""One way to replace a small state file without ever leaving it half-written (GB-027).

Unique temporary name beside the target, write, flush, fsync, ``os.replace``,
then fsync the folder where the platform allows it. A file that cannot be
read is set aside (``name.corrupt-<time>.ext``) before it is replaced, so the
last copy is never lost.
"""
from __future__ import annotations

import os
import uuid
from datetime import datetime
from pathlib import Path


def write_text_atomic(path: Path | str, text: str, *, encoding: str = "utf-8") -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temporary, "w", encoding=encoding, newline="") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise
    _fsync_folder(target.parent)


def _fsync_folder(folder: Path) -> None:
    if os.name == "nt":
        return  # folders cannot be opened for fsync on Windows
    try:
        fd = os.open(str(folder), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def set_aside_corrupt(path: Path | str) -> Path | None:
    """Rename an unreadable file out of the way. Returns the new name."""
    source = Path(path)
    if not source.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    candidate = source.with_name(f"{source.stem}.corrupt-{stamp}{source.suffix}")
    counter = 1
    while candidate.exists():
        candidate = source.with_name(f"{source.stem}.corrupt-{stamp}-{counter}{source.suffix}")
        counter += 1
    try:
        source.replace(candidate)
    except OSError:
        return None
    return candidate


__all__ = ["set_aside_corrupt", "write_text_atomic"]
