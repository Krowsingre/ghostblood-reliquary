"""Check the real window on Windows (not offscreen): Maximize, Restore and focus.

CI runs this on windows-latest with the normal Qt platform, because the
offscreen tests on Linux cannot show how Windows treats a frameless window.
Screenshots go to the folder given as the first argument.
    python tools/windows_gui_check.py gui-check
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QSettings, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ghostblood.paths import AppPaths  # noqa: E402
from ghostblood.window import GhostbloodWindow  # noqa: E402


def wait(ms: int = 600) -> None:
    QTest.qWait(ms)


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "gui-check")
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    temporary = tempfile.TemporaryDirectory()
    root = Path(temporary.name)
    for name in ("settings", "history", "profiles", "temporary", "logs", "site-sessions"):
        (root / name).mkdir(parents=True, exist_ok=True)
    (root / "history" / "download-history.json").write_text(
        json.dumps({"completed": [], "cancelled": [], "failed": []}), encoding="utf-8"
    )
    paths = AppPaths(
        app_data=root, settings=root / "settings", history=root / "history",
        profiles=root / "profiles", temporary=root / "temporary", logs=root / "logs",
        site_sessions=root / "site-sessions", runtime=root / "runtime",
        runtime_profiles=root / "runtime" / "profiles",
        runtime_tools=root / "runtime" / "tools",
        packaged_data=ROOT / "data", packaged_ost=ROOT / "data" / "ost",
    )
    settings = QSettings(str(root / "settings" / "ghostblood.ini"), QSettings.Format.IniFormat)
    window = GhostbloodWindow(paths, settings)
    window.show()
    window.activateWindow()
    wait(1200)

    failures: list[str] = []
    screen = window.screen().availableGeometry()
    print("platform:", app.platformName(), "screen:", screen)
    print("flags:", window.windowFlags())
    focus = QApplication.focusWidget()
    print("focus after open:", type(focus).__name__ if focus else None)
    for name in ("menu_button", "minimize_button", "maximize_button", "close_button"):
        if getattr(window.title_bar, name).hasFocus():
            failures.append(f"{name} has focus after the window opened")
    window.grab().save(str(out / "1-normal.png"))
    normal = window.geometry()
    print("normal geometry:", normal)

    button = window.title_bar.maximize_button
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    wait()
    print("after Maximize click: maximized", window.isMaximized(), "state", window.windowState(), "geometry", window.geometry())
    if not window.isMaximized():
        failures.append("Maximize click did not maximize")
    elif window.frameGeometry().width() < screen.width() - 2:
        failures.append(f"maximized window is {window.frameGeometry()} on a {screen} screen")
    window.grab().save(str(out / "2-maximized.png"))

    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    wait()
    print("after Restore click: maximized", window.isMaximized(), "geometry", window.geometry())
    if window.isMaximized():
        failures.append("Restore click did not restore")
    window.grab().save(str(out / "3-restored.png"))

    window.close()
    wait(200)
    for failure in failures:
        print("FAIL:", failure)
    print("Windows GUI check:", "failed" if failures else "passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
