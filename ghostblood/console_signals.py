"""Starting and gracefully stopping live recorders.

A Windows process started with ``CREATE_NO_WINDOW`` has no console, and a console
signal cannot reach it, so Stop could only kill the recorder and lose the end of
the file. Recorders therefore get a real console that is kept hidden, and Stop
sends the same Ctrl+C a user would type into it.
"""

from __future__ import annotations

import os
import signal
import subprocess
import threading
from typing import Any, Callable

SHARED_CONSOLE = "shared-console"
HIDDEN_CONSOLE = "hidden-console"
POSIX = "posix"

_CREATE_NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
_CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
_STARTF_USESHOWWINDOW = getattr(subprocess, "STARTF_USESHOWWINDOW", 0x00000001)
_SW_HIDE = 0
_CTRL_C_EVENT = 0

_attach_lock = threading.Lock()


def own_console_present() -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.kernel32.GetConsoleWindow())  # type: ignore[attr-defined]
    except Exception:
        return False


def recorder_spawn_options(own_console: bool | None = None) -> tuple[int, Any, str]:
    """Return ``(creationflags, startupinfo, mode)`` for a live recorder."""
    if os.name != "nt":
        return 0, None, POSIX
    if own_console is None:
        own_console = own_console_present()
    if own_console:
        # Started from a terminal: share it and use a separate process group so
        # Ctrl+Break can target only the recorder.
        return _CREATE_NEW_PROCESS_GROUP, None, SHARED_CONSOLE
    info = subprocess.STARTUPINFO()  # type: ignore[attr-defined]
    info.dwFlags |= _STARTF_USESHOWWINDOW
    info.wShowWindow = _SW_HIDE
    return _CREATE_NEW_CONSOLE, info, HIDDEN_CONSOLE


def send_ctrl_c_to_console_of(pid: int) -> bool:
    """Attach to the recorder's hidden console and send it Ctrl+C."""
    if os.name != "nt":
        return False
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    with _attach_lock:
        kernel32.FreeConsole()
        if not kernel32.AttachConsole(int(pid)):
            return False
        try:
            # Ghostblood must not react to the Ctrl+C it is sending.
            kernel32.SetConsoleCtrlHandler(None, True)
            return bool(kernel32.GenerateConsoleCtrlEvent(_CTRL_C_EVENT, 0))
        finally:
            kernel32.FreeConsole()
            kernel32.SetConsoleCtrlHandler(None, False)


def interrupt_recorder(
    process: subprocess.Popen,
    mode: str,
    *,
    ctrl_c: Callable[[int], bool] = send_ctrl_c_to_console_of,
) -> bool:
    """Ask a recorder to finish and keep what it captured. False if it must be killed."""
    if process.poll() is not None:
        return True
    try:
        if mode == HIDDEN_CONSOLE:
            return bool(ctrl_c(process.pid))
        if mode == SHARED_CONSOLE:
            process.send_signal(getattr(signal, "CTRL_BREAK_EVENT", signal.SIGTERM))
            return True
        os.killpg(os.getpgid(process.pid), signal.SIGINT)
        return True
    except Exception:
        return False
