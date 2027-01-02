from __future__ import annotations

import http.cookiejar
import os
import secrets
import tempfile
import json
import subprocess
import threading
import urllib.request
from dataclasses import dataclass, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from PySide6.QtCore import QThread, Signal

from .capabilities import feature_status
from .downloader import _discover_dynamic_media, _format_selector, _gallery_resolved_media
from .profiles import DownloadProfile, ProfileStore
from .runtime_tools import sandbox_ready_which as sandbox_which, ytdlp_runtime_args
from .site_sessions import SiteSessionStore, browser_cookie_args
from .source_resolver import ResolutionState, ResolvedSource, SourceResolver, write_header_cookie_file


@dataclass(frozen=True)
class PreviewInput:
    url: str
    headers: dict[str, str]
    has_video: bool = False
    has_audio: bool = False
    vcodec: str = ""
    acodec: str = ""


@dataclass(frozen=True)
class PreviewResolution:
    inputs: tuple[PreviewInput, ...]
    mode: str
    profile_id: str
    profile_name: str
    is_live: bool = False
    title: str = ""
    source_url: str = ""
    duration_s: float = 0.0


def _is_copyable_video(vcodec: str) -> bool:
    """H.264 can be passed straight into the preview stream without re-encoding."""
    return str(vcodec or "").strip().lower().startswith(("avc1", "avc3", "h264"))


class PreviewResolver(QThread):
    """Resolve Preview through the same source-neutral resolver as Download."""

    status_changed = Signal(str)
    resolved = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        profile_store: ProfileStore,
        url: str,
        mode: str,
        quality: str,
        parent=None,
        *,
        session_store: SiteSessionStore | None = None,
        source: ResolvedSource | None = None,
    ) -> None:
        super().__init__(parent)
        self.profile_store = profile_store
        # A file already found on a page (the picker): previewed through its own
        # handler without resolving the page again.
        self.source = source
        self.url = str(url or "").strip()
        self.mode = mode
        self.quality = quality
        self.session_store = session_store
        self._cancel_requested = False
        self._process: subprocess.Popen[str] | None = None
        self._cookie_files: list[str] = []

    def cancel(self) -> None:
        self._cancel_requested = True
        process = self._process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass

            def finish(current: subprocess.Popen[str] = process) -> None:
                # A process that ignores terminate is killed after 2 s, off the
                # GUI thread, so Cancel never waits on it.
                try:
                    current.wait(timeout=2)
                except Exception:
                    try:
                        current.kill()
                    except OSError:
                        pass

            threading.Thread(target=finish, name="preview-stop", daemon=True).start()

    def run(self) -> None:
        try:
            result = self._resolve()
        except Exception as exc:  # pragma: no cover - worker-thread safety boundary
            if not self._cancel_requested:
                self.failed.emit(str(exc) or "Preview source could not be resolved.")
            return
        finally:
            for temp in self._cookie_files:
                try:
                    os.unlink(temp)
                except OSError:
                    pass
            self._cookie_files.clear()
        if self._cancel_requested:
            return
        if result is None:
            self.failed.emit("Preview source could not be resolved.")
        else:
            self.resolved.emit(result)

    def _run_capture(
        self, args: list[str], *, split_stderr: bool = False, timeout: float = 120
    ) -> tuple[int, str] | tuple[int, str, str]:
        if self._cancel_requested:
            return (130, "", "") if split_stderr else (130, "")
        self._process = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=(subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0),
        )
        try:
            if self._cancel_requested:
                # cancel() ran between the check above and this process starting.
                self._process.terminate()
            stdout, stderr = self._process.communicate(timeout=max(1.0, float(timeout)))
            if split_stderr:
                return self._process.returncode, stdout, stderr or ""
            if self._process.returncode == 0:
                return 0, stdout
            return self._process.returncode, stderr or stdout
        except subprocess.TimeoutExpired:
            self._process.kill()
            stdout, stderr = self._process.communicate()
            if split_stderr:
                return 124, stdout, stderr or "Preview source resolution timed out."
            return 124, stderr or stdout or "Preview source resolution timed out."
        finally:
            self._process = None

    def _run_capture_split(self, args: list[str], timeout: float = 120) -> tuple[int, str, str]:
        result = self._run_capture(args, split_stderr=True, timeout=timeout)
        assert len(result) == 3
        return result

    def _resolve(self) -> PreviewResolution | None:
        profiles = self.profile_store.load()
        if self.source is not None:
            return self._resolve_found(profiles, self.source)
        resolver = SourceResolver(
            run_capture=self._run_capture,
            run_capture_split=self._run_capture_split,
            status_callback=self.status_changed.emit,
            cancel_check=lambda: self._cancel_requested,
            which_executable=sandbox_which,
            session_store=self.session_store,
            dynamic_discover_callback=_discover_dynamic_media,
        )
        source = resolver.resolve(profiles, self.url, self.mode)
        if self._cancel_requested or source.state is ResolutionState.CANCELLED:
            return None
        if not source.success:
            raise RuntimeError(source.error or "Preview source could not be resolved.")
        if len(source.candidates) > 1:
            # Several files on one page: the download picker chooses among them.
            source = source.candidates[0]
        return self._route(profiles, source)

    def _resolve_found(
        self, profiles: list[DownloadProfile], source: ResolvedSource
    ) -> PreviewResolution | None:
        """Preview one candidate from the picker through its own handler."""
        if source.is_grouped:
            items = source.media_items or source.entries
            if not items:
                raise RuntimeError("This group has no file to preview.")
            first = dict(items[0])
            target = str(first.get("url") or "").strip()
            headers = tuple(first.get("request_headers") or source.request_headers)
            if first.get("direct"):
                entry = replace(
                    source,
                    is_grouped=False,
                    method="direct-media",
                    resolved_url=target,
                    request_headers=headers,
                    media_items=(first,),
                    entries=(),
                    has_audio=first.get("has_audio", source.has_audio),
                    has_video=first.get("has_video", source.has_video),
                )
                return self._resolve_direct(entry)
            entry = replace(
                source,
                is_grouped=False,
                resolved_url=target,
                request_headers=headers,
                media_items=(first,),
                entries=(),
            )
            return self._route(profiles, entry)
        return self._route(profiles, source)

    def _route(
        self, profiles: list[DownloadProfile], source: ResolvedSource
    ) -> PreviewResolution | None:
        if source.method == "direct-media" and source.resolved_url:
            # The resolver already found the media itself. Preview it directly
            # (the downloader would fetch the same address with the same
            # headers) instead of asking yt-dlp to extract it a second time.
            return self._resolve_direct(source)
        if source.is_grouped:
            raise RuntimeError("Preview one media item at a time.")

        profile = next((item for item in profiles if item.id == source.profile_id), None)
        if profile is None:
            handler = "gallery-dl" if source.method == "gallery-dl" else "yt-dlp"
            profile = next(
                (item for item in profiles if item.enabled and item.handler == handler),
                None,
            )
        if profile is None:
            raise RuntimeError("The resolved Preview engine is no longer available.")

        target_url = source.resolved_url or source.original_url or self.url
        if profile.handler == "gallery-dl":
            return self._resolve_gallery_dl(profile, source, target_url)
        if profile.handler == "yt-dlp":
            return self._resolve_ytdlp(profile, source, target_url)
        raise RuntimeError("The resolved Preview engine is not supported.")

    def _probe_duration(self, url: str, headers: dict[str, str]) -> float:
        probe = sandbox_which("ffprobe")
        if probe is None or self._cancel_requested:
            return 0.0
        args = [probe, "-v", "error", "-show_entries", "format=duration", "-of", "json"]
        if headers:
            args.extend(
                ["-headers", "".join(f"{k}: {v}\r\n" for k, v in headers.items())]
            )
        args.append(url)
        try:
            code, output = self._run_capture(args)
            if code != 0:
                return 0.0
            value = float((json.loads(output).get("format") or {}).get("duration") or 0.0)
            return value if value > 0 else 0.0
        except (ValueError, TypeError, OSError):
            return 0.0

    def _resolve_direct(self, source: ResolvedSource) -> PreviewResolution:
        url = str(source.resolved_url)
        headers = source.headers
        audio_only = source.has_video is False
        mode = "audio" if (self.mode == "audio" or audio_only) else "video"
        self.status_changed.emit("Preparing preview")
        is_live = bool(source.is_live)
        return PreviewResolution(
            (
                PreviewInput(
                    url=url,
                    headers=headers,
                    has_video=source.has_video is not False,
                    has_audio=source.has_audio is not False,
                ),
            ),
            mode,
            source.profile_id,
            source.profile_name,
            is_live=is_live,
            title=str(source.media_title or source.source_title or "").strip(),
            source_url=source.original_url or self.url,
            duration_s=0.0 if is_live else self._probe_duration(url, headers),
        )

    def _context_args(self, headers: dict[str, str], cookie_file: str, url: str = "") -> list[str]:
        # GB-016: cookies never go on the command line, where other programs can
        # read them; a Cookie header is folded into a private file instead.
        args: list[str] = []
        cookie_header = "; ".join(
            str(v) for k, v in headers.items() if str(k).strip().casefold() == "cookie" and v
        )
        if cookie_header and url:
            try:
                handle, temp = tempfile.mkstemp(prefix="ghostblood-preview-", suffix=".cookies.txt")
                os.close(handle)
                self._cookie_files.append(temp)
                cookie_file = write_header_cookie_file(Path(temp), url, cookie_header, cookie_file)
            except OSError:
                pass
        if cookie_file:
            args.extend(["--cookies", cookie_file])
        args.extend(browser_cookie_args(self.url or url))
        for name, value in headers.items():
            if str(name).strip().casefold() == "cookie":
                continue
            if str(name).strip() and value is not None:
                args.extend(["--add-headers", f"{name}:{value}"])
        return args

    def _resolve_ytdlp(
        self,
        profile: DownloadProfile,
        source: ResolvedSource,
        target_url: str,
    ) -> PreviewResolution | None:
        executable = sandbox_which("yt-dlp")
        if executable is None:
            return None
        self.status_changed.emit("Preparing preview")
        args = [
            executable,
            *ytdlp_runtime_args(),
            "--dump-single-json",
            "--skip-download",
            "--no-playlist",
            "--no-warnings",
            "-f",
            _format_selector(self.mode, self.quality),
        ]
        args.extend(self._context_args(source.headers, source.cookie_file, target_url))
        args.append(target_url)
        code, output = self._run_capture(args)
        if self._cancel_requested:
            return None
        if code != 0:
            last = next(
                (line for line in reversed(output.splitlines()) if line.strip()),
                "yt-dlp failed to prepare Preview",
            )
            raise RuntimeError(last)
        payload = json.loads(output)
        fallback_headers = dict(source.headers)
        cookie_header = self._cookie_header(source.cookie_file, target_url)
        if cookie_header and not any(name.casefold() == "cookie" for name in fallback_headers):
            fallback_headers["Cookie"] = cookie_header
        inputs = self._inputs_from_ytdlp_payload(payload, fallback_headers)
        if not inputs:
            return None
        live_status = str(payload.get("live_status") or "").strip().lower()
        is_live = source.is_live or bool(payload.get("is_live")) or live_status == "is_live"
        try:
            duration_s = 0.0 if is_live else max(0.0, float(payload.get("duration") or 0.0))
        except (TypeError, ValueError):
            duration_s = 0.0
        return PreviewResolution(
            tuple(inputs),
            self.mode,
            profile.id,
            profile.name,
            is_live=is_live,
            title=str(payload.get("title") or source.media_title or source.source_title or "").strip(),
            source_url=source.original_url or self.url,
            duration_s=duration_s,
        )

    @staticmethod
    def _cookie_header(cookie_file: str, url: str) -> str:
        if not cookie_file:
            return ""
        try:
            jar = http.cookiejar.MozillaCookieJar(cookie_file)
            jar.load(ignore_discard=True, ignore_expires=True)
            request = urllib.request.Request(url)
            jar.add_cookie_header(request)
            return str(request.get_header("Cookie") or "")
        except (OSError, http.cookiejar.LoadError, ValueError):
            return ""

    @staticmethod
    def _headers_from_format(value: dict[str, Any], fallback: dict[str, str]) -> dict[str, str]:
        headers: dict[str, str] = dict(fallback)
        raw = value.get("http_headers")
        if isinstance(raw, dict):
            headers.update({str(key): str(item) for key, item in raw.items() if item is not None})
        return headers

    def _inputs_from_ytdlp_payload(
        self,
        payload: dict[str, Any],
        fallback_headers: dict[str, str] | None = None,
    ) -> list[PreviewInput]:
        common_headers = dict(fallback_headers or {})
        raw_common = payload.get("http_headers")
        if isinstance(raw_common, dict):
            common_headers.update(
                {str(key): str(value) for key, value in raw_common.items() if value is not None}
            )

        selected = payload.get("requested_formats")
        formats = selected if isinstance(selected, list) and selected else [payload]
        inputs: list[PreviewInput] = []
        video_added = False
        audio_added = False
        for value in formats:
            if not isinstance(value, dict):
                continue
            url = str(value.get("url") or "").strip()
            if not url:
                continue
            vcodec = str(value.get("vcodec") or "none").lower()
            acodec = str(value.get("acodec") or "none").lower()
            has_video = vcodec not in {"", "none", "null"}
            has_audio = acodec not in {"", "none", "null"}
            if self.mode == "audio" and not has_audio:
                continue
            if self.mode == "video":
                if has_video and video_added and not has_audio:
                    continue
                if has_audio and audio_added and not has_video:
                    continue
            inputs.append(
                PreviewInput(
                    url=url,
                    headers=self._headers_from_format(value, common_headers),
                    has_video=has_video,
                    has_audio=has_audio,
                    vcodec=vcodec if has_video else "",
                    acodec=acodec if has_audio else "",
                )
            )
            video_added = video_added or has_video
            audio_added = audio_added or has_audio
            if self.mode == "audio" and audio_added:
                break
            if self.mode == "video" and video_added and audio_added:
                break
        return inputs

    def _resolve_gallery_dl(
        self,
        profile: DownloadProfile,
        source: ResolvedSource,
        target_url: str,
    ) -> PreviewResolution | None:
        executable = sandbox_which("gallery-dl")
        if executable is None:
            return None
        self.status_changed.emit("Preparing preview")
        # Preview the item the resolver selected, not whichever name is longest.
        first = source.media_items[0] if source.media_items else {}
        try:
            position = int(first.get("handler_item_index") or 0)
        except (TypeError, ValueError):
            position = 0
        range_args = ["--range", str(position)] if position > 0 else []
        code, output = self._run_capture(
            [
                executable,
                "--no-input",
                "--config-ignore",  # GB-014: never read the user's own gallery-dl config
                "--windows-filenames",
                "-o",
                "output.private=true",
                *range_args,
                "--resolve-json",
                target_url,
            ]
        )
        if self._cancel_requested:
            return None
        if code != 0:
            last = next(
                (line for line in reversed(output.splitlines()) if line.strip()),
                "gallery-dl failed to prepare Preview",
            )
            raise RuntimeError(last)
        media = _gallery_resolved_media(output.splitlines())
        if not media:
            return None
        selected = media[0] if position > 0 else max(media, key=lambda item: len(item.filename))
        return PreviewResolution(
            (
                PreviewInput(
                    url=selected.url,
                    headers={**source.headers, **selected.headers},
                    has_video=self.mode == "video",
                    has_audio=True,
                ),
            ),
            self.mode,
            profile.id,
            profile.name,
            is_live=source.is_live,
            title=selected.filename or source.media_title,
            source_url=source.original_url or self.url,
        )


MAX_PREVIEW_PROCESSES = 2


class PreviewStreamProxy:
    """Local, no-file proxy that remuxes original sources for Qt playback."""

    def __init__(self, resolution: PreviewResolution) -> None:
        self.resolution = resolution
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._processes: set[subprocess.Popen[bytes]] = set()
        self._lock = threading.Lock()
        self._ffmpeg_tail: list[str] = []
        self._completed = False
        # GB-026: only this playback session's player knows the path.
        self._token = secrets.token_urlsafe(18)

    def stream_completed(self) -> bool:
        """True when the last stream FFmpeg produced reached its natural end and was fully sent."""
        with self._lock:
            return self._completed

    @property
    def url(self) -> str:
        if self._server is None:
            return ""
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/{self._token}/preview.ts"

    def start(self) -> str:
        ready, reason = feature_status("preview", sandbox_which)
        if not ready:
            raise RuntimeError(reason)
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def _start_seconds(self) -> float:
                query = parse_qs(urlsplit(self.path).query)
                try:
                    return max(0.0, float((query.get("start") or ["0"])[0]))
                except (TypeError, ValueError):
                    return 0.0

            def do_HEAD(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
                if self.path.split("?", 1)[0] != f"/{proxy._token}/preview.ts":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "video/mp2t")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Accept-Ranges", "none")
                self.send_header("Connection", "close")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
                if self.path.split("?", 1)[0] != f"/{proxy._token}/preview.ts":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "video/mp2t")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Accept-Ranges", "none")
                self.send_header("Connection", "close")
                self.end_headers()
                process = proxy._launch_ffmpeg(self._start_seconds())
                with proxy._lock:
                    # GB-026: seeking starts a new stream; older ones still
                    # running are ended so the count stays bounded.
                    older = [p for p in proxy._processes if p.poll() is None]
                    proxy._processes.add(process)
                    proxy._completed = False
                for stale in older[: max(0, len(older) - (MAX_PREVIEW_PROCESSES - 1))]:
                    try:
                        stale.terminate()
                    except OSError:
                        pass
                reached_end = False
                try:
                    assert process.stdout is not None
                    while True:
                        chunk = process.stdout.read(64 * 1024)
                        if not chunk:
                            reached_end = True
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    if reached_end:
                        try:
                            process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            pass
                        with proxy._lock:
                            proxy._completed = process.returncode == 0
                    if process.poll() is None:
                        process.terminate()
                    try:
                        process.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    if process.stdout is not None:
                        process.stdout.close()
                    with proxy._lock:
                        proxy._processes.discard(process)

            def log_message(self, _format: str, *_args) -> None:
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.url

    @staticmethod
    def _header_blob(headers: dict[str, str]) -> str:
        return "".join(
            f"{name}: {value}\r\n"
            for name, value in headers.items()
            if str(name).strip() and value is not None
        )

    def _launch_ffmpeg(self, start_seconds: float = 0.0) -> subprocess.Popen[bytes]:
        executable = sandbox_which("ffmpeg")
        if executable is None:
            raise RuntimeError("FFmpeg is unavailable.")
        args: list[str] = [executable, "-hide_banner", "-loglevel", "error", "-nostdin"]
        # The stream cannot be range-seeked, so a seek restarts it at the new
        # time. Live sources have no timeline and always start at the edge.
        seek = 0.0 if self.resolution.is_live else max(0.0, float(start_seconds))
        for item in self.resolution.inputs:
            is_http = item.url.lower().startswith(("http://", "https://"))
            if is_http:
                args.extend(["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"])
                header_blob = self._header_blob(item.headers)
                if header_blob:
                    args.extend(["-headers", header_blob])
            if seek > 0:
                args.extend(["-ss", f"{seek:.3f}"])
            args.extend(["-i", item.url])

        if self.resolution.mode == "audio":
            audio_index = next(
                (index for index, item in enumerate(self.resolution.inputs) if item.has_audio),
                0,
            )
            args.extend(["-map", f"{audio_index}:a:0?", "-vn"])
        else:
            video_index = next(
                (index for index, item in enumerate(self.resolution.inputs) if item.has_video),
                0,
            )
            audio_index = next(
                (index for index, item in enumerate(self.resolution.inputs) if item.has_audio),
                video_index,
            )
            args.extend(["-map", f"{video_index}:v:0?", "-map", f"{audio_index}:a:0?"])
            video_input = self.resolution.inputs[video_index] if self.resolution.inputs else None
            if video_input is not None and _is_copyable_video(video_input.vcodec):
                # Already H.264: pass it through so the picture is the real
                # quality of the chosen format and no CPU is spent re-encoding.
                args.extend(["-c:v", "copy"])
            else:
                args.extend(["-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency"])

        args.extend([
            "-c:a", "aac",
            "-b:a", "192k",
            "-ar", "48000",
            "-ac", "2",
            "-muxdelay", "0",
            "-muxpreload", "0",
            "-f", "mpegts",
            "pipe:1",
        ])
        process = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=(subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0),
        )
        threading.Thread(target=self._drain_stderr, args=(process,), daemon=True).start()
        return process

    def _drain_stderr(self, process: subprocess.Popen[bytes]) -> None:
        """Keep FFmpeg's last error lines for the diagnostic log."""
        stream = process.stderr
        if stream is None:
            return
        try:
            for raw in iter(stream.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    with self._lock:
                        self._ffmpeg_tail = (self._ffmpeg_tail + [line])[-8:]
        except (OSError, ValueError):
            pass

    def ffmpeg_tail(self) -> str:
        with self._lock:
            return " | ".join(self._ffmpeg_tail)

    def stop(self) -> None:
        server = self._server
        self._server = None
        if server is not None:
            server.shutdown()
            server.server_close()
        with self._lock:
            processes = list(self._processes)
            self._processes.clear()
        for process in processes:
            if process.poll() is None:
                try:
                    process.terminate()
                except OSError:
                    pass
        thread = self._thread
        self._thread = None

        def finish() -> None:
            # GB-020: the bounded waits and the forced kill happen off the GUI thread.
            for process in processes:
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    try:
                        process.kill()
                    except OSError:
                        pass
            if thread is not None and thread.is_alive():
                thread.join(timeout=2)

        threading.Thread(target=finish, name="preview-stop", daemon=True).start()
