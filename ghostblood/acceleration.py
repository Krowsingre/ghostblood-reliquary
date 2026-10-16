from __future__ import annotations

import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ACCELERATION_LEVELS = {
    "Balanced": 4,
    "Fast": 8,
    "Maximum": 16,
}


class AccelerationUnavailable(RuntimeError):
    """Raised when a source does not safely support segmented transfer."""


class AccelerationFailed(RuntimeError):
    """Raised when an accelerated transfer begins but cannot complete."""


class AccelerationCancelled(RuntimeError):
    """Raised when the active segmented transfer is cancelled."""


@dataclass(frozen=True)
class SegmentedDownloadResult:
    path: Path
    total_bytes: int
    segment_count: int


@dataclass(frozen=True)
class RangeProbe:
    total_bytes: int
    if_range: str = ""


ProgressCallback = Callable[[int, int, float | None, int | None], None]


class SegmentedDownloader:
    """Download one direct HTTP file with validated byte-range requests."""

    def __init__(
        self,
        connections: int,
        *,
        progress_callback: ProgressCallback | None = None,
        timeout: int = 25,
        minimum_segment_bytes: int = 256 * 1024,
    ) -> None:
        self.connections = max(1, int(connections))
        self.progress_callback = progress_callback
        self.timeout = timeout
        self.minimum_segment_bytes = minimum_segment_bytes
        self._cancel_event = threading.Event()
        self._response_lock = threading.Lock()
        self._responses: set[object] = set()
        self._progress_lock = threading.Lock()
        self._downloaded = 0
        self._started_at = 0.0
        self._last_emit = 0.0

    def cancel(self) -> None:
        self._cancel_event.set()
        with self._response_lock:
            responses = list(self._responses)
        for response in responses:
            try:
                response.close()
            except Exception:
                pass

    def download(
        self,
        url: str,
        target: Path,
        *,
        headers: dict[str, str] | None = None,
    ) -> SegmentedDownloadResult:
        request_headers = {
            str(key): str(value)
            for key, value in (headers or {}).items()
            if str(key).strip() and value is not None
        }
        request_headers.setdefault("Accept-Encoding", "identity")
        self._cancel_event.clear()
        probe = self._probe_range_support(url, request_headers)
        total_bytes = probe.total_bytes
        segment_count = min(
            self.connections,
            max(1, total_bytes // self.minimum_segment_bytes),
        )
        if segment_count < 2:
            raise AccelerationUnavailable("The file is too small for segmented downloading.")

        target.parent.mkdir(parents=True, exist_ok=True)
        segment_size = (total_bytes + segment_count - 1) // segment_count
        segments: list[tuple[int, int]] = []
        for index in range(segment_count):
            start = index * segment_size
            end = min(total_bytes - 1, start + segment_size - 1)
            if start <= end:
                segments.append((start, end))
        segment_count = len(segments)
        if segment_count < 2:
            raise AccelerationUnavailable("The file cannot be split into multiple segments.")

        part_paths = [target.with_name(f"{target.name}.gbpart{index:03d}") for index in range(segment_count)]
        assembled = target.with_name(f"{target.name}.part")
        self._downloaded = 0
        self._started_at = time.monotonic()
        self._last_emit = 0.0
        self._emit_progress(total_bytes, force=True)

        try:
            with ThreadPoolExecutor(max_workers=segment_count) as pool:
                futures = [
                    pool.submit(
                        self._download_segment,
                        url,
                        request_headers,
                        start,
                        end,
                        part_paths[index],
                        total_bytes,
                        probe.if_range,
                    )
                    for index, (start, end) in enumerate(segments)
                ]
                for future in as_completed(futures):
                    future.result()
                    if self._cancel_event.is_set():
                        raise AccelerationCancelled("The accelerated download was cancelled.")

            if self._cancel_event.is_set():
                raise AccelerationCancelled("The accelerated download was cancelled.")

            with assembled.open("wb") as output:
                for part in part_paths:
                    with part.open("rb") as source:
                        while True:
                            chunk = source.read(1024 * 1024)
                            if not chunk:
                                break
                            output.write(chunk)
            if assembled.stat().st_size != total_bytes:
                raise AccelerationFailed("The assembled file size did not match the source.")
            os.replace(assembled, target)
            self._emit_progress(total_bytes, force=True)
            return SegmentedDownloadResult(target, total_bytes, segment_count)
        except AccelerationCancelled:
            raise
        except AccelerationUnavailable:
            raise
        except Exception as exc:
            if self._cancel_event.is_set():
                raise AccelerationCancelled("The accelerated download was cancelled.") from exc
            if isinstance(exc, AccelerationFailed):
                raise
            raise AccelerationFailed(str(exc)) from exc
        finally:
            for path in [*part_paths, assembled]:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass

    def _probe_range_support(self, url: str, headers: dict[str, str]) -> RangeProbe:
        if self.connections < 2:
            raise AccelerationUnavailable("Acceleration is disabled.")
        probe_headers = dict(headers)
        probe_headers["Range"] = "bytes=0-0"
        response = None
        try:
            response = urlopen(Request(url, headers=probe_headers), timeout=self.timeout)
            self._register_response(response)
            status = int(getattr(response, "status", response.getcode()))
            content_range = str(response.headers.get("Content-Range", ""))
            match = re.fullmatch(r"bytes\s+0-0/(\d+)", content_range.strip(), re.IGNORECASE)
            if status != 206 or match is None:
                raise AccelerationUnavailable("The server did not accept byte-range requests.")
            total = int(match.group(1))
            if total <= 1:
                raise AccelerationUnavailable("The source did not report a usable file size.")
            response.read(1)
            etag = str(response.headers.get("ETag", "")).strip()
            if_range = etag if etag and not etag.lower().startswith("w/") else ""
            if not if_range:
                if_range = str(response.headers.get("Last-Modified", "")).strip()
            return RangeProbe(total, if_range)
        except HTTPError as exc:
            if exc.code in {400, 403, 405, 416}:
                raise AccelerationUnavailable("The server rejected byte-range requests.") from exc
            raise AccelerationFailed(str(exc)) from exc
        except URLError as exc:
            raise AccelerationFailed(str(exc.reason)) from exc
        finally:
            if response is not None:
                self._unregister_response(response)
                try:
                    response.close()
                except Exception:
                    pass

    def _download_segment(
        self,
        url: str,
        headers: dict[str, str],
        start: int,
        end: int,
        output_path: Path,
        total_bytes: int,
        if_range: str = "",
    ) -> None:
        if self._cancel_event.is_set():
            raise AccelerationCancelled("The accelerated download was cancelled.")
        segment_headers = dict(headers)
        segment_headers["Range"] = f"bytes={start}-{end}"
        if if_range:
            segment_headers["If-Range"] = if_range
        response = None
        expected = end - start + 1
        written = 0
        try:
            response = urlopen(Request(url, headers=segment_headers), timeout=self.timeout)
            self._register_response(response)
            status = int(getattr(response, "status", response.getcode()))
            content_range = str(response.headers.get("Content-Range", ""))
            expected_range = re.compile(
                rf"bytes\s+{start}-{end}/{total_bytes}",
                re.IGNORECASE,
            )
            if status != 206 or expected_range.fullmatch(content_range.strip()) is None:
                raise AccelerationUnavailable(
                    "A segment request was not honored consistently by the server."
                )
            content_length = response.headers.get("Content-Length")
            if content_length:
                try:
                    reported_length = int(content_length)
                except (TypeError, ValueError):
                    reported_length = -1
                if reported_length != expected:
                    raise AccelerationUnavailable(
                        "A segment response reported an unexpected size."
                    )
            with output_path.open("wb") as output:
                while True:
                    if self._cancel_event.is_set():
                        raise AccelerationCancelled("The accelerated download was cancelled.")
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
                    written += len(chunk)
                    with self._progress_lock:
                        self._downloaded += len(chunk)
                        self._emit_progress_locked(total_bytes)
            if written != expected:
                raise AccelerationFailed("A downloaded segment was incomplete.")
        except HTTPError as exc:
            if exc.code in {400, 403, 405, 416}:
                raise AccelerationUnavailable("The server rejected a segment request.") from exc
            raise AccelerationFailed(str(exc)) from exc
        except URLError as exc:
            if self._cancel_event.is_set():
                raise AccelerationCancelled("The accelerated download was cancelled.") from exc
            raise AccelerationFailed(str(exc.reason)) from exc
        finally:
            if response is not None:
                self._unregister_response(response)
                try:
                    response.close()
                except Exception:
                    pass

    def _register_response(self, response: object) -> None:
        with self._response_lock:
            self._responses.add(response)

    def _unregister_response(self, response: object) -> None:
        with self._response_lock:
            self._responses.discard(response)

    def _emit_progress(self, total_bytes: int, *, force: bool = False) -> None:
        with self._progress_lock:
            self._emit_progress_locked(total_bytes, force=force)

    def _emit_progress_locked(self, total_bytes: int, *, force: bool = False) -> None:
        if self.progress_callback is None:
            return
        now = time.monotonic()
        if not force and now - self._last_emit < 0.12:
            return
        elapsed = max(0.001, now - self._started_at)
        speed = self._downloaded / elapsed if self._downloaded else None
        remaining = max(0, total_bytes - self._downloaded)
        eta = int(remaining / speed) if speed else None
        self._last_emit = now
        self.progress_callback(
            min(self._downloaded, total_bytes),
            total_bytes,
            speed,
            eta,
        )
