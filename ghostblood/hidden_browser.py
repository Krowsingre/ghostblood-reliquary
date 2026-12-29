"""A hidden Edge/Chrome the app can drive through the DevTools protocol.

DevTools runs over the browser's own pipes (``--remote-debugging-pipe``), not a
local network port, so no other program can attach to it.

Used for sign-in and for pages that only show their media after running
JavaScript. Nothing is bundled: it borrows the Edge or Chrome already on the
computer, with a throwaway profile folder that is deleted when it closes, so
the user's own history, cookies and logins are never touched.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any


class BrowserUnavailable(RuntimeError):
    """No Edge or Chrome could be started."""


class CDPError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# Finding a browser
# --------------------------------------------------------------------------

# Browsers that can be driven over DevTools for "Type my details", in the order
# tried when the person has not picked one. Opera is left out: its opera.exe is
# a launcher that starts the real browser as another process, so the DevTools
# pipe never reaches it.
TYPING_BROWSERS = ("edge", "chrome", "brave", "vivaldi", "chromium")

# Where each browser installs on Windows, relative to Program Files (x86),
# Program Files and the per-user LocalAppData folder.
WINDOWS_BROWSER_PATHS: dict[str, tuple[str, ...]] = {
    "edge": ("Microsoft/Edge/Application/msedge.exe",),
    "chrome": ("Google/Chrome/Application/chrome.exe",),
    "firefox": ("Mozilla Firefox/firefox.exe",),
    "brave": ("BraveSoftware/Brave-Browser/Application/brave.exe",),
    "vivaldi": ("Vivaldi/Application/vivaldi.exe",),
    "opera": ("Opera/opera.exe", "Programs/Opera/opera.exe"),
    "chromium": ("Chromium/Application/chrome.exe",),
}

_MAC_BROWSERS = {
    "edge": "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "chrome": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "chromium": "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "brave": "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "vivaldi": "/Applications/Vivaldi.app/Contents/MacOS/Vivaldi",
}
_LINUX_BROWSERS = {
    "edge": ("microsoft-edge",),
    "chrome": ("google-chrome",),
    "chromium": ("chromium", "chromium-browser"),
    "brave": ("brave-browser",),
    "vivaldi": ("vivaldi",),
}


def windows_browser_roots() -> list[Path]:
    return [
        Path(base) for base in (
            os.environ.get(variable, "") for variable in ("ProgramFiles(x86)", "ProgramFiles", "LocalAppData")
        ) if base
    ]


def windows_browser_path(name: str, roots: list[Path] | None = None) -> str | None:
    """The installed executable of ``name`` on Windows, or None."""
    for root in windows_browser_roots() if roots is None else roots:
        for relative in WINDOWS_BROWSER_PATHS.get(name, ()):
            candidate = root / relative
            if candidate.is_file():
                return str(candidate)
    return None


def _browser_candidates(name: str) -> list[str]:
    if sys.platform == "win32":
        found = windows_browser_path(name)
        return [found] if found else []
    if sys.platform == "darwin":
        path = _MAC_BROWSERS.get(name)
        return [path] if path else []
    candidates = [found for found in (shutil.which(p) for p in _LINUX_BROWSERS.get(name, ())) if found]
    if name == "chromium":
        root = os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "")
        if root:
            candidates += [str(p) for p in sorted(Path(root).glob("chromium-*/chrome-linux*/chrome"))]
    return candidates


def find_browser(preferred: str = "") -> str | None:
    """A Chromium-based browser for the hidden browser.

    ``preferred`` is the browser the person picked in the sign-in card; it is
    used when it can be driven and is installed, otherwise the usual order.
    """
    override = os.environ.get("GHOSTBLOOD_BROWSER", "").strip()
    if override and Path(override).is_file():
        return override
    order = list(TYPING_BROWSERS)
    choice = str(preferred or "").strip().lower()
    if choice in order:
        order.remove(choice)
        order.insert(0, choice)
    for name in order:
        for candidate in _browser_candidates(name):
            if candidate and Path(candidate).is_file():
                return candidate
    return None


# --------------------------------------------------------------------------
# DevTools over the browser's own pipes (no network port)
# --------------------------------------------------------------------------

class _PipeTransport:
    """DevTools messages over two pipes, each message ended by a NUL byte.

    ``--remote-debugging-pipe`` makes the browser read commands from one pipe
    and write answers to another instead of opening a local TCP port, so no
    other program on the computer can connect while a password is typed.
    """

    def __init__(self, read_fd: int, write_fd: int) -> None:
        self._read_fd = read_fd
        self._write_fd = write_fd
        self._messages: "queue.Queue[str | None]" = queue.Queue()
        self._send_lock = threading.Lock()
        self._closed = False
        self._reader = threading.Thread(target=self._read_loop, name="devtools-pipe", daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        pending = b""
        try:
            while True:
                chunk = os.read(self._read_fd, 65536)
                if not chunk:
                    break
                pending += chunk
                while b"\0" in pending:
                    message, _, pending = pending.partition(b"\0")
                    self._messages.put(message.decode("utf-8", "replace"))
        except OSError:
            pass
        finally:
            self._messages.put(None)

    def send_text(self, text: str) -> None:
        data = text.encode("utf-8") + b"\0"
        with self._send_lock:
            if self._closed:
                raise CDPError("The browser is not running.")
            view = memoryview(data)
            try:
                while view:
                    written = os.write(self._write_fd, view)
                    view = view[written:]
            except OSError as exc:
                raise CDPError("The browser closed the debugging connection.") from exc

    def recv_text(self, timeout: float) -> str | None:
        try:
            message = self._messages.get(timeout=max(0.0, timeout))
        except queue.Empty:
            return None
        if message is None:
            self._messages.put(None)  # stay closed for later reads
            raise CDPError("The browser closed the debugging connection.")
        return message

    def close(self) -> None:
        """Stop sending. The read end stays open until ``finish``.

        On Windows the C runtime holds a lock on a file descriptor for as long
        as a read on it is blocked, so closing the read end here, while the
        browser is still running, would wait forever. ``finish`` closes it
        once the browser has gone and the reader has seen the end.
        """
        with self._send_lock:
            if self._closed:
                return
            self._closed = True
        try:
            os.close(self._write_fd)
        except OSError:
            pass

    def finish(self, timeout: float = 5.0) -> None:
        self.close()
        self._reader.join(timeout)
        if self._reader.is_alive():
            return  # something still holds the browser's end; never block on it
        if self._read_fd >= 0:
            try:
                os.close(self._read_fd)
            except OSError:
                pass
            self._read_fd = -1


def _pipe_launch(args: list[str], kwargs: dict[str, Any]) -> tuple[list[str], dict[str, Any], tuple[int, int], tuple[int, int]]:
    """Command line and Popen options that hand the browser its two pipes.

    Returns (args, kwargs, (our_read, our_write), (child_read, child_write)).
    The child's ends must be closed by the caller once the browser started.
    """
    to_browser_read, to_browser_write = os.pipe()
    from_browser_read, from_browser_write = os.pipe()
    ours = (from_browser_read, to_browser_write)
    childs = (to_browser_read, from_browser_write)
    kwargs = dict(kwargs)
    if sys.platform == "win32":
        import msvcrt

        read_handle = msvcrt.get_osfhandle(to_browser_read)
        write_handle = msvcrt.get_osfhandle(from_browser_write)
        os.set_handle_inheritable(read_handle, True)
        os.set_handle_inheritable(write_handle, True)
        startupinfo = subprocess.STARTUPINFO()
        # Only these two handles (and the standard ones) reach the browser.
        startupinfo.lpAttributeList = {"handle_list": [read_handle, write_handle]}
        kwargs["startupinfo"] = startupinfo
        kwargs["close_fds"] = True
        args = [*args, "--remote-debugging-pipe", f"--remote-debugging-io-pipes={read_handle},{write_handle}"]
    else:
        # Chromium reads commands on fd 3 and writes answers on fd 4. A shell
        # moves the pipes there just before it becomes the browser. Lift them
        # to 10 or above first so neither can be one of the targets, and use
        # bash, which (unlike dash) accepts descriptors above 9.
        import fcntl

        lifted = tuple(fcntl.fcntl(fd, fcntl.F_DUPFD, 10) for fd in childs)
        for fd in childs:
            os.close(fd)
        childs = lifted
        shell = "/bin/bash" if Path("/bin/bash").is_file() else (shutil.which("bash") or "")
        if not shell:
            for fd in (*ours, *childs):
                os.close(fd)
            raise BrowserUnavailable("The hidden browser needs bash on this system.")
        kwargs["pass_fds"] = childs
        args = [
            shell, "-c", f'exec "$@" 3<&{childs[0]} 4>&{childs[1]}', "bash",
            *args, "--remote-debugging-pipe",
        ]
    return args, kwargs, ours, childs


# --------------------------------------------------------------------------
# The hidden browser
# --------------------------------------------------------------------------

_USER_AGENT_FIX = ("HeadlessChrome", "Chrome")


class HiddenBrowser:
    def __init__(
        self, executable: str | None = None, *, language: str = "en-US", preferred: str = ""
    ) -> None:
        self.executable = executable or find_browser(preferred)
        self.language = language
        self._process: subprocess.Popen | None = None
        self._profile: Path | None = None
        self._ws: _PipeTransport | None = None
        self._session = ""
        self._next_id = 0
        self._events: list[dict[str, Any]] = []
        self.user_agent_override: dict[str, Any] = {}

    # -- lifecycle -----------------------------------------------------
    def start(self) -> "HiddenBrowser":
        if not self.executable:
            raise BrowserUnavailable("Edge or Chrome was not found on this computer.")
        self._profile = Path(tempfile.mkdtemp(prefix="ghostblood-browser-"))
        args = [
            self.executable,
            "--headless=new",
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
        ]
        if os.environ.get("GHOSTBLOOD_BROWSER_NO_SANDBOX") == "1":
            args.append("--no-sandbox")
        kwargs: dict[str, Any] = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
                                  "stderr": subprocess.DEVNULL}
        if sys.platform == "win32":
            kwargs["creationflags"] = 0x08000000 | 0x00000200  # no window, new group
        else:
            kwargs["start_new_session"] = True
        # 4.3: DevTools over pipes, never a local port another program could use.
        args, kwargs, ours, childs = _pipe_launch(args, kwargs)
        args.append("about:blank")
        try:
            self._process = subprocess.Popen(args, **kwargs)
        except OSError as exc:
            for fd in (*ours, *childs):
                try:
                    os.close(fd)
                except OSError:
                    pass
            self.close()
            raise BrowserUnavailable(f"The browser could not be started: {exc}") from exc
        for fd in childs:
            try:
                os.close(fd)
            except OSError:
                pass
        self._ws = _PipeTransport(*ours)
        try:
            self._session = self._attach_to_page()
            self.call("Page.enable")
            self.call("Runtime.enable")
            version = self.call("Browser.getVersion")
            agent = str(version.get("userAgent", ""))
            if agent:
                self.user_agent_override = {
                    "userAgent": agent.replace(*_USER_AGENT_FIX), "acceptLanguage": self.language,
                }
                self.call("Network.setUserAgentOverride", self.user_agent_override)
        except Exception:
            self.close()
            raise
        return self

    def _attach_to_page(self) -> str:
        """Attach to the browser's first page and return its session id."""
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if self._process is not None and self._process.poll() is not None:
                raise BrowserUnavailable("The browser stopped before it was ready.")
            try:
                targets = self.call("Target.getTargets", timeout=max(1.0, deadline - time.monotonic()))
            except CDPError as exc:
                if self._process is not None and self._process.poll() is not None:
                    raise BrowserUnavailable("The browser stopped before it was ready.") from exc
                if "in time" in str(exc):
                    raise BrowserUnavailable("The browser did not become ready in time.") from exc
                raise
            for info in targets.get("targetInfos", []):
                if info.get("type") == "page" and info.get("targetId"):
                    attached = self.call(
                        "Target.attachToTarget", {"targetId": info["targetId"], "flatten": True}
                    )
                    session = str(attached.get("sessionId", ""))
                    if session:
                        return session
            time.sleep(0.15)
        raise BrowserUnavailable("The browser did not open a page.")

    def close(self) -> None:
        transport, self._ws = self._ws, None
        if transport is not None:
            transport.close()
        self._session = ""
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
        if transport is not None:
            transport.finish()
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
    def call(
        self,
        method: str,
        params: dict | None = None,
        timeout: float = 20.0,
        *,
        session: str | None = None,
    ) -> dict:
        """Send one DevTools command.

        ``session`` sends it to another attached target (an embedded player's
        frame) instead of the page; ``""`` sends it to the browser itself.
        """
        if self._ws is None:
            raise CDPError("The browser is not running.")
        self._next_id += 1
        ident = self._next_id
        message_out: dict[str, Any] = {"id": ident, "method": method, "params": params or {}}
        if session is not None:
            if session:
                message_out["sessionId"] = session
        elif self._session and not method.startswith(("Target.", "Browser.")):
            message_out["sessionId"] = self._session
        self._ws.send_text(json.dumps(message_out))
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
    @property
    def page_session(self) -> str:
        return self._session

    def evaluate(self, expression: str, timeout: float = 20.0, *, session: str | None = None) -> Any:
        result = self.call(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
            timeout=timeout,
            session=session,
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
