"""A hidden Edge/Chrome the app can drive through the DevTools protocol.

Used for sign-in and for pages that only show their media after running
JavaScript. Nothing is bundled: it borrows the Edge or Chrome already on the
computer, with a throwaway profile folder that is deleted when it closes, so
the user's own history, cookies and logins are never touched.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any


class BrowserUnavailable(RuntimeError):
    """No Edge or Chrome could be started."""


class CDPError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# Finding a browser
# --------------------------------------------------------------------------

def find_browser() -> str | None:
    override = os.environ.get("GHOSTBLOOD_BROWSER", "").strip()
    if override and Path(override).is_file():
        return override
    candidates: list[str] = []
    if sys.platform == "win32":
        for variable in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData"):
            base = os.environ.get(variable)
            if not base:
                continue
            candidates.append(str(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"))
            candidates.append(str(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"))
            candidates.append(str(Path(base) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe"))
            candidates.append(str(Path(base) / "Vivaldi" / "Application" / "vivaldi.exe"))
    elif sys.platform == "darwin":
        candidates += [
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Vivaldi.app/Contents/MacOS/Vivaldi",
        ]
    else:
        for name in ("microsoft-edge", "google-chrome", "chromium", "chromium-browser", "brave-browser", "vivaldi"):
            found = shutil.which(name)
            if found:
                candidates.append(found)
        root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
        if root:
            candidates += [str(p) for p in sorted(Path(root).glob("chromium-*/chrome-linux/chrome"))]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


# --------------------------------------------------------------------------
# A very small WebSocket client (text frames only), enough for DevTools
# --------------------------------------------------------------------------

class _WebSocket:
    def __init__(self, host: str, port: int, path: str, timeout: float = 10.0) -> None:
        self._sock = socket.create_connection((host, port), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
            f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(request.encode("ascii"))
        response = b""
        while b"\r\n\r\n" not in response:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise CDPError("The browser closed the debugging connection.")
            response += chunk
        header, _, rest = response.partition(b"\r\n\r\n")
        if b" 101 " not in header.split(b"\r\n", 1)[0] + b" ":
            raise CDPError("The browser refused the debugging connection.")
        self._buffer = rest
        self._send_lock = threading.Lock()

    def _read(self, count: int) -> bytes:
        while len(self._buffer) < count:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise CDPError("The browser closed the debugging connection.")
            self._buffer += chunk
        data, self._buffer = self._buffer[:count], self._buffer[count:]
        return data

    def send_text(self, text: str) -> None:
        payload = text.encode("utf-8")
        header = bytearray([0x81])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", length)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", length)
        mask = os.urandom(4)
        masked = bytes(byte ^ mask[index % 4] for index, byte in enumerate(payload))
        with self._send_lock:
            self._sock.sendall(bytes(header) + mask + masked)

    def recv_text(self, timeout: float) -> str | None:
        """Return the next text message, or None if nothing arrives in time."""
        self._sock.settimeout(timeout)
        message = b""
        try:
            while True:
                first, second = self._read(2)
                opcode = first & 0x0F
                length = second & 0x7F
                if length == 126:
                    length = struct.unpack(">H", self._read(2))[0]
                elif length == 127:
                    length = struct.unpack(">Q", self._read(8))[0]
                payload = self._read(length)
                if opcode == 0x9:  # ping
                    with self._send_lock:
                        self._sock.sendall(bytes([0x8A, 0x80]) + os.urandom(4))
                    continue
                if opcode == 0x8:
                    raise CDPError("The browser closed the debugging connection.")
                message += payload
                if first & 0x80:
                    return message.decode("utf-8", "replace")
        except socket.timeout:
            if message:
                raise CDPError("The browser sent a partial message.")
            return None

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


# --------------------------------------------------------------------------
# The hidden browser
# --------------------------------------------------------------------------

_USER_AGENT_FIX = ("HeadlessChrome", "Chrome")


class HiddenBrowser:
    def __init__(self, executable: str | None = None, *, language: str = "en-US") -> None:
        self.executable = executable or find_browser()
        self.language = language
        self._process: subprocess.Popen | None = None
        self._profile: Path | None = None
        self._ws: _WebSocket | None = None
        self._next_id = 0
        self._events: list[dict[str, Any]] = []

    # -- lifecycle -----------------------------------------------------
    def start(self) -> "HiddenBrowser":
        if not self.executable:
            raise BrowserUnavailable("Edge or Chrome was not found on this computer.")
        self._profile = Path(tempfile.mkdtemp(prefix="ghostblood-browser-"))
        args = [
            self.executable,
            "--headless=new",
            "--remote-debugging-port=0",
            f"--user-data-dir={self._profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-sync",
            "--disable-background-networking",
            "--disable-component-update",
            "--mute-audio",
            "--disable-gpu",
            "--window-size=1280,900",
            f"--lang={self.language}",
            "about:blank",
        ]
        if os.environ.get("GHOSTBLOOD_BROWSER_NO_SANDBOX") == "1":
            args.append("--no-sandbox")
        kwargs: dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                                  "stderr": subprocess.DEVNULL}
        if sys.platform == "win32":
            kwargs["creationflags"] = 0x08000000 | 0x00000200  # no window, new group
        else:
            kwargs["start_new_session"] = True
        try:
            self._process = subprocess.Popen(args, **kwargs)
        except OSError as exc:
            self.close()
            raise BrowserUnavailable(f"The browser could not be started: {exc}") from exc
        try:
            port = self._wait_for_port()
            target = self._page_target(port)
            self._ws = _WebSocket("127.0.0.1", port, target)
            self.call("Page.enable")
            self.call("Runtime.enable")
            version = self.call("Browser.getVersion")
            agent = str(version.get("userAgent", ""))
            if agent:
                self.call(
                    "Network.setUserAgentOverride",
                    {"userAgent": agent.replace(*_USER_AGENT_FIX), "acceptLanguage": self.language},
                )
        except Exception:
            self.close()
            raise
        return self

    def _wait_for_port(self) -> int:
        assert self._profile is not None and self._process is not None
        marker = self._profile / "DevToolsActivePort"
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                raise BrowserUnavailable("The browser stopped before it was ready.")
            try:
                lines = marker.read_text(encoding="utf-8").splitlines()
                if lines and lines[0].strip().isdigit():
                    return int(lines[0].strip())
            except OSError:
                pass
            time.sleep(0.1)
        raise BrowserUnavailable("The browser did not become ready in time.")

    @staticmethod
    def _page_target(port: int) -> str:
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=3) as r:
                    for item in json.load(r):
                        if item.get("type") == "page" and item.get("webSocketDebuggerUrl"):
                            return "/" + item["webSocketDebuggerUrl"].split("/", 3)[3]
            except Exception:
                pass
            time.sleep(0.15)
        raise BrowserUnavailable("The browser did not open a page.")

    def close(self) -> None:
        if self._ws is not None:
            self._ws.close()
            self._ws = None
        process, self._process = self._process, None
        if process is not None:
            try:
                if process.poll() is None:
                    if sys.platform == "win32":
                        subprocess.run(
                            ["taskkill", "/T", "/F", "/PID", str(process.pid)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=0x08000000, timeout=10,
                        )
                    else:
                        os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                process.wait(timeout=10)
            except Exception:
                try:
                    process.kill()
                except Exception:
                    pass
        profile, self._profile = self._profile, None
        if profile is not None:
            for _ in range(10):
                shutil.rmtree(profile, ignore_errors=True)
                if not profile.exists():
                    break
                time.sleep(0.3)

    def __enter__(self) -> "HiddenBrowser":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- protocol ------------------------------------------------------
    def call(self, method: str, params: dict | None = None, timeout: float = 20.0) -> dict:
        if self._ws is None:
            raise CDPError("The browser is not running.")
        self._next_id += 1
        ident = self._next_id
        self._ws.send_text(json.dumps({"id": ident, "method": method, "params": params or {}}))
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise CDPError(f"The browser did not answer {method} in time.")
            raw = self._ws.recv_text(min(remaining, 1.0))
            if raw is None:
                continue
            message = json.loads(raw)
            if message.get("id") == ident:
                if "error" in message:
                    raise CDPError(str(message["error"].get("message", message["error"])))
                return message.get("result", {})
            if "method" in message:
                self._events.append(message)
                if len(self._events) > 2000:
                    del self._events[:1000]

    def drain_events(self, wait: float = 0.0) -> list[dict[str, Any]]:
        if self._ws is not None and wait > 0:
            deadline = time.monotonic() + wait
            while time.monotonic() < deadline:
                raw = self._ws.recv_text(min(0.25, max(0.01, deadline - time.monotonic())))
                if raw:
                    message = json.loads(raw)
                    if "method" in message:
                        self._events.append(message)
        events, self._events = self._events, []
        return events

    # -- helpers -------------------------------------------------------
    def evaluate(self, expression: str, timeout: float = 20.0) -> Any:
        result = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
            timeout=timeout,
        )
        if "exceptionDetails" in result:
            raise CDPError(str(result["exceptionDetails"].get("text", "script error")))
        return result.get("result", {}).get("value")

    def navigate(self, url: str, timeout: float = 25.0) -> None:
        self.call("Page.navigate", {"url": url})
        self.wait_until_loaded(timeout)

    def wait_until_loaded(self, timeout: float = 15.0) -> None:
        deadline = time.monotonic() + timeout
        time.sleep(0.4)
        while time.monotonic() < deadline:
            try:
                if self.evaluate("document.readyState", timeout=5) == "complete":
                    return
            except CDPError:
                pass  # the page is changing under us
            time.sleep(0.2)

    def current_url(self) -> str:
        try:
            return str(self.evaluate("location.href", timeout=5) or "")
        except CDPError:
            return ""

    def cookies(self) -> list[dict[str, Any]]:
        return list(self.call("Network.getAllCookies").get("cookies", []))

    def click_at(self, x: float, y: float) -> None:
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            self.call(
                "Input.dispatchMouseEvent",
                {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1,
                 "buttons": 1 if kind == "mousePressed" else 0},
            )

    def insert_text(self, text: str) -> None:
        self.call("Input.insertText", {"text": text})

    def press_enter(self) -> None:
        for kind in ("keyDown", "keyUp"):
            self.call(
                "Input.dispatchKeyEvent",
                {"type": kind, "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13,
                 "nativeVirtualKeyCode": 13, "text": "\r" if kind == "keyDown" else ""},
            )
