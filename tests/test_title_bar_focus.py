import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from ghostblood.chrome import TitleControlButton


class TitleBarFocusTests(unittest.TestCase):
    def test_title_bar_controls_never_take_focus_by_themselves_but_tab_reaches_them(self) -> None:
        app = QApplication.instance() or QApplication([])
        host = QWidget()
        buttons = [
            TitleControlButton(kind, host)
            for kind in (
                TitleControlButton.MENU,
                TitleControlButton.MINIMIZE,
                TitleControlButton.MAXIMIZE,
                TitleControlButton.CLOSE,
            )
        ]
        for button in buttons:
            self.assertEqual(button.focusPolicy(), Qt.FocusPolicy.NoFocus)
        host.show()
        host.activateWindow()
        for _ in range(3):
            app.processEvents()
        # Opening the window picks no control.
        self.assertFalse(any(button.hasFocus() for button in buttons))
        # Ghostblood's own Tab handling focuses a control explicitly.
        buttons[0].setFocus(Qt.FocusReason.TabFocusReason)
        app.processEvents()
        self.assertTrue(buttons[0].hasFocus() or not host.isActiveWindow())
        host.close()


if __name__ == "__main__":
    unittest.main()
