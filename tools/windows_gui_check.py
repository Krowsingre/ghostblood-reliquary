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
    # Ghostblood draws its own title bar: Windows must add no frame around it.
    frame = window.frameGeometry()
    inner = window.geometry()
    print("frame geometry:", frame, "client geometry:", inner)
    if frame.size() != inner.size():
        failures.append(f"Windows draws a frame around the window: {frame} around {inner}")
    if not window.windowFlags() & Qt.WindowType.FramelessWindowHint:
        failures.append("the window is not frameless")
    window.grab().save(str(out / "1-normal.png"))
    screen_shot = window.screen().grabWindow(0, frame.x(), frame.y(), frame.width(), frame.height())
    screen_shot.save(str(out / "0-on-screen.png"))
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

    # Control: the frame check must notice a window that does get Windows'
    # frame, or it proves nothing. The min/max hints are what brought it back.
    if app.platformName() == "windows":
        from PySide6.QtWidgets import QWidget

        control = QWidget()
        control.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowMinimizeButtonHint | Qt.WindowType.WindowMaximizeButtonHint
        )
        control.resize(400, 300)
        control.show()
        wait(600)
        framed = control.frameGeometry().size() != control.geometry().size()
        print("control window with min/max hints gets a Windows frame:", framed,
              control.frameGeometry(), control.geometry())
        # As a CI annotation so the result shows on the check, not just the log.
        print(f"::notice::frame check control (min/max hints) framed={framed}; "
              f"main window frame={frame.size().toTuple()} client={inner.size().toTuple()}")
        control.screen().grabWindow(
            0, control.frameGeometry().x(), control.frameGeometry().y(),
            control.frameGeometry().width(), control.frameGeometry().height(),
        ).save(str(out / "4-control-with-hints.png"))
        control.close()
        wait(200)
    for failure in failures:
        print("FAIL:", failure)
        print(f"::error::{failure}")
    print("Windows GUI check:", "failed" if failures else "passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
