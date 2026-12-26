"""Background thread that signs in through a hidden browser."""
from __future__ import annotations

import threading

from PySide6.QtCore import QThread, Signal

from .site_login import LoginResult, Outcome, run_login


class SignInWorker(QThread):
    status_changed = Signal(str)
    code_needed = Signal(str)
    finished_result = Signal(object)

    CODE_WAIT_SECONDS = 240.0

    def __init__(self, url: str, username: str, password: str, parent=None, browser: str = "") -> None:
        super().__init__(parent)
        self._url = url
        self._browser = browser
        self._username = username
        self._password = password
        self._cancel = threading.Event()
        self._code_ready = threading.Event()
        self._code = ""

    def provide_code(self, code: str) -> None:
        self._code = str(code or "")
        self._code_ready.set()

    def cancel(self) -> None:
        self._cancel.set()
        self._code_ready.set()

    def _ask_code(self, prompt: str) -> str | None:
        self._code_ready.clear()
        self.code_needed.emit(prompt)
        self._code_ready.wait(self.CODE_WAIT_SECONDS)
        code, self._code = self._code, ""
        return None if self._cancel.is_set() or not code else code

    def run(self) -> None:
        try:
            result = run_login(
                self._url,
                self._username,
                self._password,
                ask_code=self._ask_code,
                on_status=self.status_changed.emit,
                cancelled=self._cancel.is_set,
                browser=self._browser,
            )
        except Exception as exc:  # the card must always get an answer
            result = LoginResult(Outcome.ERROR, str(exc) or exc.__class__.__name__)
        finally:
            self._username = ""
            self._password = ""
        self.finished_result.emit(result)
