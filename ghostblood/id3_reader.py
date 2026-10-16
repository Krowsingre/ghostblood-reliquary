"""Minimal ID3v2 reader for the bundled music: title and track number only.

Written in-house so the app ships no copyleft tag library.
"""
from __future__ import annotations

from pathlib import Path


class ID3NoHeaderError(Exception):
    pass


def _syncsafe(raw: bytes) -> int:
    value = 0
    for byte in raw:
        value = (value << 7) | (byte & 0x7F)
    return value


def _decode(payload: bytes) -> str:
    if not payload:
        return ""
    encoding, data = payload[0], payload[1:]
    try:
        if encoding == 0:
            text = data.decode("latin-1")
        elif encoding == 1:
            text = data.decode("utf-16")
        elif encoding == 2:
            text = data.decode("utf-16-be")
        else:
            text = data.decode("utf-8")
    except UnicodeDecodeError:
        return ""
    return text.split("\x00", 1)[0].strip()


def read_id3_text_frames(path: Path) -> dict[str, str]:
    """Return {"TIT2": ..., "TRCK": ...} for the frames present."""
    with open(path, "rb") as handle:
        header = handle.read(10)
        if len(header) < 10 or header[:3] != b"ID3":
            raise ID3NoHeaderError(str(path))
        version = header[3]
        flags = header[5]
        size = _syncsafe(header[6:10])
        body = handle.read(size)
    if version not in (2, 3, 4):
        raise ValueError("unsupported ID3 version")
    offset = 0
    if flags & 0x40 and version in (3, 4) and len(body) >= 4:
        ext = body[:4]
        offset = _syncsafe(ext) if version == 4 else int.from_bytes(ext, "big") + 4
    wanted = {"TIT2": "TIT2", "TRCK": "TRCK", "TT2": "TIT2", "TRK": "TRCK"}
    found: dict[str, str] = {}
    id_len, size_len, flag_len = (3, 3, 0) if version == 2 else (4, 4, 2)
    head_len = id_len + size_len + flag_len
    while offset + head_len <= len(body):
        frame_id = body[offset : offset + id_len]
        if not frame_id.strip(b"\x00"):
            break
        raw_size = body[offset + id_len : offset + id_len + size_len]
        if version == 4:
            frame_size = _syncsafe(raw_size)
        else:
            frame_size = int.from_bytes(raw_size, "big")
        start = offset + head_len
        end = start + frame_size
        if frame_size <= 0 or end > len(body):
            break
        key = wanted.get(frame_id.decode("latin-1", "replace"))
        if key and key not in found:
            found[key] = _decode(body[start:end])
        offset = end
    return found
