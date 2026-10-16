from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("PySide6 is required for sigil rail tests") from exc

from ghostblood.paths import AppPaths
from ghostblood.sigil_rail import ordered_modes, sigil_positions
from ghostblood.unlocks import CONVERSION_UNLOCK_BIT, SEARCH_UNLOCK_BIT, TRANSFER_UNLOCK_BIT
from ghostblood.window import GhostbloodWindow

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CANON = ("download", "convert", "transfer", "search")


class SigilLayoutTests(unittest.TestCase):
    def test_one_sigil_is_centred(self) -> None:
        self.assertEqual(sigil_positions(1, 400, 44), [178])

    def test_two_split_top_and_bottom(self) -> None:
        top, bottom = sigil_positions(2, 400, 44)
        self.assertEqual(top, 18)
        self.assertEqual(bottom, 400 - 18 - 44)

    def test_three_puts_the_middle_one_in_the_middle(self) -> None:
        first, middle, last = sigil_positions(3, 400, 44)
        self.assertEqual(first, 18)
        self.assertEqual(middle, round((18 + 338) / 2))
        self.assertEqual(last, 338)

    def test_many_are_evenly_spaced(self) -> None:
        positions = sigil_positions(5, 500, 40)
        steps = {b - a for a, b in zip(positions, positions[1:])}
        self.assertLessEqual(max(steps) - min(steps), 1)

    def test_order_keeps_unlock_order_and_download_first(self) -> None:
        self.assertEqual(
            ordered_modes(["search", "convert"], ["convert", "search", "transfer"], CANON),
            ["download", "search", "convert", "transfer"],
        )
        self.assertEqual(ordered_modes([], [], CANON), ["download"])
        self.assertEqual(ordered_modes(["transfer"], ["convert"], CANON), ["download", "convert"])


class SigilRailWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    @classmethod
    def _settle(cls) -> None:
        import gc

        for _ in range(3):
            gc.collect()
            cls.app.sendPostedEvents(None, 16)
            cls.app.processEvents()

    def setUp(self) -> None:
        self._settle()
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        for name in ("settings", "history", "profiles", "temporary", "logs", "site-sessions"):
            (root / name).mkdir(parents=True, exist_ok=True)
        (root / "history" / "download-history.json").write_text(
            json.dumps({"completed": [], "cancelled": [], "failed": []}), encoding="utf-8"
        )
        self.paths = AppPaths(
            app_data=root, settings=root / "settings", history=root / "history",
            profiles=root / "profiles", temporary=root / "temporary", logs=root / "logs",
            site_sessions=root / "site-sessions", runtime=root / "runtime",
            runtime_profiles=root / "runtime" / "profiles", runtime_tools=root / "runtime" / "tools",
            packaged_data=PROJECT_ROOT / "data", packaged_ost=PROJECT_ROOT / "data" / "ost",
        )
        self.settings = QSettings(str(root / "settings" / "ghostblood.ini"), QSettings.Format.IniFormat)
        self.window = None

    def tearDown(self) -> None:
        if self.window is not None:
            self.window.close()
            self.window.deleteLater()
        self._settle()

    def build(self, mask: int) -> GhostbloodWindow:
        self.settings.setValue("secrets/unlock_mask", mask)
        self.settings.sync()
        self.window = GhostbloodWindow(self.paths, self.settings)
        self.window.show()
        self.app.processEvents()
        QTest.qWait(50)
        return self.window

    def test_no_rail_until_something_is_unlocked(self) -> None:
        window = self.build(0)
        self.assertFalse(window.sigil_rail.isVisible())
        self.assertEqual(window.sigil_rail.modes, ["download"])

    def test_rail_starts_hidden_then_opens_with_handle_and_shortcut(self) -> None:
        window = self.build(TRANSFER_UNLOCK_BIT)
        rail = window.sigil_rail
        self.assertTrue(rail.isVisible())
        self.assertFalse(rail.is_open)
        self.assertFalse(rail.button("download").isVisible())
        rail.handle.click()
        self.assertTrue(rail.is_open)
        self.assertTrue(rail.button("transfer").isVisible())
        host = window.frameGeometry()
        self.assertEqual(rail.geometry().right() + 1, host.left()) if rail.side == "left" else None
        rail.set_open(False)
        window.activateWindow()
        QTest.keyClick(window, Qt.Key.Key_R, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        # Qt remembers the last modifiers it saw, which would leak into later tests.
        QTest.keyClick(window, Qt.Key.Key_Shift, Qt.KeyboardModifier.NoModifier)
        self.assertTrue(rail.is_open)

    def test_clicking_a_sigil_switches_function_and_tabs_stay_hidden(self) -> None:
        window = self.build(CONVERSION_UNLOCK_BIT | TRANSFER_UNLOCK_BIT)
        home = window.pages["home"]
        rail = window.sigil_rail
        rail.set_open(True)
        self.assertEqual(rail.modes, ["download", "convert", "transfer"])
        rail.button("transfer").click()
        self.assertEqual(home.current_mode, "transfer")
        self.assertTrue(rail.button("transfer").selected)
        rail.button("download").click()
        self.assertEqual(home.current_mode, "download")
        for tab in home.mode_tabs.values():
            self.assertFalse(tab.isVisible())

    def test_new_unlock_joins_the_end_and_pulses_hidden_handle(self) -> None:
        window = self.build(SEARCH_UNLOCK_BIT)
        rail = window.sigil_rail
        self.assertEqual(rail.modes, ["download", "search"])
        window._unlock_mask |= CONVERSION_UNLOCK_BIT
        window.pages["home"].set_unlock_mask(window._unlock_mask)
        self.assertEqual(rail.modes, ["download", "search", "convert"])
        self.assertTrue(rail.handle.pulsing())
        self.assertEqual(str(self.settings.value("secrets/unlock_order")), "download,search,convert")

    def test_saved_order_is_restored_and_rail_hides_off_the_home_page(self) -> None:
        self.settings.setValue("secrets/unlock_order", "download,search,convert")
        window = self.build(CONVERSION_UNLOCK_BIT | SEARCH_UNLOCK_BIT)
        rail = window.sigil_rail
        self.assertEqual(rail.modes, ["download", "search", "convert"])
        self.assertTrue(rail.isVisible())
        window.show_page("preferences")
        self.app.processEvents()
        self.assertFalse(rail.isVisible())
        window.show_page("home")
        self.app.processEvents()
        self.assertTrue(rail.isVisible())


if __name__ == "__main__":
    unittest.main()
