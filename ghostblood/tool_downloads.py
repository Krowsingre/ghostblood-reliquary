"""A stop signal for tool downloads (setup and updates), so quitting never waits
for a long download (GB-021). Activation, once it starts, is not interrupted."""
from __future__ import annotations

import threading

_CANCEL = threading.Event()


class DownloadCancelled(RuntimeError):
    """The person quit while a tool was downloading."""


def request_cancel() -> None:
    _CANCEL.set()


def reset() -> None:
    _CANCEL.clear()


def cancelled() -> bool:
    return _CANCEL.is_set()


def check() -> None:
    if _CANCEL.is_set():
        raise DownloadCancelled("The tool download was stopped because Ghostblood is closing.")


__all__ = ["DownloadCancelled", "cancelled", "check", "request_cancel", "reset"]
