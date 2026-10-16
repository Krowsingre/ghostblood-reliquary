from __future__ import annotations

import http.cookiejar
import json
import subprocess
import threading
import urllib.request
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from PySide6.QtCore import QThread, Signal

from .downloader import _discover_dynamic_media, _format_selector, _gallery_resolved_media
from .profiles import DownloadProfile, ProfileStore
from .runtime_tools import sandbox_ready_which as sandbox_which, ytdlp_runtime_args
from .site_sessions import SiteSessionStore
from .source_resolver import ResolutionState, ResolvedSource, SourceResolver


@dataclass(frozen=True)
class PreviewInput:
    url: str
    headers: dict[str, str]
    has_video: bool = False
    has_audio: bool = False


@dataclass(frozen=True)
class PreviewResolution:
    inputs: tuple[PreviewInput, ...]
    mode: str
    profile_id: str
    profile_name: str
    is_live: bool = False
    title: str = ""
    source_url: str = ""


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
    ) -> None:
        super().__init__(parent)
        self.profile_store = profile_store
        self.url = str(url or "").strip()
        self.mode = mode
        self.quality = quality
        self.session_store = session_store
        self._cancel_requested = False
        self._process: subprocess.Popen[str] | None = None

    def cancel(self) -> None:
        self._cancel_requested = True
        process = self._process
        if process is not None and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass

    def run(self) -> None:
        try:
            result = self._resolve()
        except Exception as exc:  # pragma: no cover - worker-thread safety boundary
            if not self._cancel_requested:
                self.failed.emit(str(exc) or "Preview source could not be resolved.")
            return
        if self._cancel_requested:
            return
        if result is None:
            self.failed.emit("Preview source could not be resolved.")
        else:
            self.resolved.emit(result)

    def _run_capture(
        self, args: list[str], *, split_stderr: bool = False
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
            stdout, stderr = self._process.communicate(timeout=120)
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

    def _run_capture_split(self, args: list[str]) -> tuple[int, str, str]:
        result = self._run_capture(args, split_stderr=True)
        assert len(result) == 3
        return result

    def _resolve(self) -> PreviewResolution | None:
        profiles = self.profile_store.load()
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

    @staticmethod
    def _context_args(headers: dict[str, str], cookie_file: str) -> list[str]:
        args: list[str] = []
        if cookie_file:
            args.extend(["--cookies", cookie_file])
        for name, value in headers.items():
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
        if sandbox_which("deno") is None:
            raise RuntimeError(
                "Ghostblood's private Deno runtime is missing. Run update to repair the sandbox."
            )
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
        args.extend(self._context_args(source.headers, source.cookie_file))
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
        return PreviewResolution(
            tuple(inputs),
            self.mode,
            profile.id,
            profile.name,
            is_live=is_live,
            title=str(payload.get("title") or source.media_title or source.source_title or "").strip(),
            source_url=source.original_url or self.url,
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
        code, output = self._run_capture(
            [
                executable,
                "--no-input",
                "--windows-filenames",
                "-o",
                "output.private=true",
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
        selected = max(media, key=lambda item: len(item.filename))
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


class PreviewStreamProxy:
    """Local, no-file proxy that remuxes original sources for Qt playback."""

    def __init__(self, resolution: PreviewResolution) -> None:
        self.resolution = resolution
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._processes: set[subprocess.Popen[bytes]] = set()
        self._lock = threading.Lock()

    @property
    def url(self) -> str:
        if self._server is None:
            return ""
        host, port = self._server.server_address[:2]
        return f"http://{host}:{port}/preview.ts"

    def start(self) -> str:
        if sandbox_which("ffmpeg") is None:
            raise RuntimeError("Streaming Preview requires FFmpeg in PATH.")
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def do_HEAD(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
                if self.path.split("?", 1)[0] != "/preview.ts":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "video/mp2t")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Accept-Ranges", "none")
                self.send_header("Connection", "close")
                self.end_headers()

            def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
                if self.path.split("?", 1)[0] != "/preview.ts":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "video/mp2t")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Accept-Ranges", "none")
                self.send_header("Connection", "close")
                self.end_headers()
                process = proxy._launch_ffmpeg()
                with proxy._lock:
                    proxy._processes.add(process)
                try:
                    assert process.stdout is not None
                    while True:
                        chunk = process.stdout.read(64 * 1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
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

    def _launch_ffmpeg(self) -> subprocess.Popen[bytes]:
        executable = sandbox_which("ffmpeg")
        if executable is None:
            raise RuntimeError("FFmpeg is unavailable.")
        args: list[str] = [executable, "-hide_banner", "-loglevel", "error", "-nostdin"]
        for item in self.resolution.inputs:
            is_http = item.url.lower().startswith(("http://", "https://"))
            if is_http:
                args.extend(["-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5"])
                header_blob = self._header_blob(item.headers)
                if header_blob:
                    args.extend(["-headers", header_blob])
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
        return subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=(subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0),
        )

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
        for process in processes:
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
        thread = self._thread
        self._thread = None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)
