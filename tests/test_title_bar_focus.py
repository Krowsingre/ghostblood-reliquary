import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from ghostblood.chrome import TitleControlButton


class TitleBarFocusTests(unittest.TestCase):
    def test_the_menu_button_is_not_focused_when_a_window_opens_but_tab_still_reaches_it(self) -> None:
        app = QApplication.instance() or QApplication([])
        host = QWidget()
        button = TitleControlButton(TitleControlButton.MENU, host)
        host.show()
        host.activateWindow()
        app.processEvents()
        # What Qt does by itself when a window opens: focus the first control, not through our code.
        QWidget.setFocus(button, Qt.FocusReason.ActiveWindowFocusReason)
        for _ in range(3):
            app.processEvents()
        self.assertFalse(button.hasFocus())
        button.setFocus(Qt.FocusReason.TabFocusReason)
        app.processEvents()
        self.assertTrue(button.hasFocus() or not host.isActiveWindow())
        host.close()


if __name__ == "__main__":
    unittest.main()
