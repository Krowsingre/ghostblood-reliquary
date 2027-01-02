from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QEvent, QPoint, QSettings, Qt
    from PySide6.QtGui import QColor, QFont, QImage, QKeyEvent
    from PySide6.QtTest import QTest
    from PySide6.QtMultimedia import QVideoFrame
    from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QMessageBox, QVBoxLayout
except ModuleNotFoundError as exc:
    raise unittest.SkipTest("PySide6 is required for GUI runtime tests") from exc

from ghostblood.future_features import FutureFeature
from ghostblood.downloader import DownloadResult
from ghostblood.download_queue import QueueItem
from ghostblood.download_location import DownloadLocationPlan
from ghostblood.launch import LaunchScreen
from ghostblood.paths import AppPaths, resource_root
from ghostblood.pages import FolderPickerExtender
from ghostblood.unlocks import (
    ALL_UNLOCK_BITS,
    CONVERSION_UNLOCK_BIT,
    MUSIC_UNLOCK_BIT,
    PREVIEW_UNLOCK_BIT,
    SEARCH_UNLOCK_BIT,
    TRANSFER_UNLOCK_BIT,
)
from ghostblood.window import GhostbloodWindow


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class GuiRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        for name in ("settings", "history", "profiles", "temporary", "logs", "site-sessions"):
            (root / name).mkdir(parents=True, exist_ok=True)
        (root / "history" / "download-history.json").write_text(
            json.dumps({"completed": [], "cancelled": [], "failed": []}),
            encoding="utf-8",
        )
        self.paths = AppPaths(
            app_data=root,
            settings=root / "settings",
            history=root / "history",
            profiles=root / "profiles",
            temporary=root / "temporary",
            logs=root / "logs",
            site_sessions=root / "site-sessions",
            runtime=root / "runtime",
            runtime_profiles=root / "runtime" / "profiles",
            runtime_tools=root / "runtime" / "tools",
            packaged_data=PROJECT_ROOT / "data",
            packaged_ost=PROJECT_ROOT / "data" / "ost",
        )
        self.settings = QSettings(
            str(root / "settings" / "ghostblood.ini"),
            QSettings.Format.IniFormat,
        )
        self.window: GhostbloodWindow | None = None

    def tearDown(self) -> None:
        if self.window is not None:
            self.window.close()
            self.window.deleteLater()
            self.app.processEvents()
        self.settings.sync()
        self.temporary.cleanup()

    def build_window(self, unlock_mask: int = 0) -> GhostbloodWindow:
        self.settings.setValue("secrets/unlock_mask", unlock_mask)
        self.settings.sync()
        self.window = GhostbloodWindow(self.paths, self.settings)
        self.window.show()
        self.app.processEvents()
        return self.window

    def test_launch_uses_one_native_window_and_tagline_matches_home_footer(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        expected_top_left = home.bottom_version.mapTo(window, QPoint(0, 0))
        expected_footer = home.bottom_version.geometry()

        window.prepare_launch_overlay()
        launch = LaunchScreen(self.paths.packaged_data, 1.0, host_window=window)
        launch.sync_to_host()
        launch.show()
        launch.raise_()
        self.app.processEvents()

        self.assertFalse(launch.isWindow())
        self.assertIs(launch.parentWidget(), window)
        self.assertEqual(launch.geometry(), window.rect())
        self.assertEqual(
            launch.launch_bar.tagline.font().capitalization(),
            QFont.Capitalization.SmallCaps,
        )
        actual_top_left = launch.launch_bar.tagline.mapTo(window, QPoint(0, 0))
        self.assertEqual(actual_top_left, expected_top_left)
        self.assertEqual(launch.launch_bar.tagline.size(), expected_footer.size())



    def test_packaged_resources_are_read_only_and_separate_from_writable_state(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            user_root = root / "user-data"
            bundle_root = root / "bundle"
            bundle_root.mkdir()
            with (
                patch("ghostblood.paths.QStandardPaths.writableLocation", return_value=str(user_root)),
                patch("ghostblood.paths.sys.frozen", True, create=True),
                patch("ghostblood.paths.sys._MEIPASS", str(bundle_root), create=True),
            ):
                paths = AppPaths.create()
                self.assertEqual(resource_root(), bundle_root.resolve())

            self.assertEqual(paths.app_data, user_root)
            self.assertEqual(paths.runtime, user_root / "runtime")
            self.assertEqual(paths.packaged_data, bundle_root / "data")
            self.assertFalse((bundle_root / "data").exists())
            self.assertTrue((user_root / "runtime" / "profiles").is_dir())
            self.assertTrue((user_root / "runtime" / "tools").is_dir())

    def test_player_graphics_video_item_renders_frame_under_locked_controls(self) -> None:
        window = self.build_window(MUSIC_UNLOCK_BIT)
        window.show_page("player")
        self.app.processEvents()
        player = window.pages["player"]
        player.current_path = Path("synthetic-video.mp4")
        player.apply_scale(1.0)

        image = QImage(96, 54, QImage.Format.Format_RGB32)
        expected = QColor("#335577")
        image.fill(expected)
        sink = player.video_widget.video_item.videoSink()
        sink.setVideoFrame(QVideoFrame(image))
        player._show_controls(restart_timer=False)
        self.app.processEvents()

        self.assertEqual(player.video_widget.video_item.metaObject().className(), "QGraphicsVideoItem")
        self.assertIs(player.controls.parentWidget(), player.video_widget)
        self.assertFalse(player.controls.isHidden())
        self.assertFalse(player.video_widget.isHidden())

        rendered = player.video_widget.grab().toImage()
        sample = rendered.pixelColor(rendered.width() // 2, rendered.height() // 2)
        self.assertLess(abs(sample.red() - expected.red()), 12)
        self.assertLess(abs(sample.green() - expected.green()), 12)
        self.assertLess(abs(sample.blue() - expected.blue()), 12)

    def test_secret_counter_counts_all_six_password_slots(self) -> None:
        window = self.build_window(ALL_UNLOCK_BITS)
        home = window.pages["home"]
        self.assertEqual(home._discovered_secret_count(), 6)
        self.assertTrue(home.enter_password_mode(ALL_UNLOCK_BITS))
        self.app.processEvents()
        self.assertEqual(home.invalid_url_label.text(), "6 secrets discovered.")

    def test_repeated_password_skips_received_and_unlock_messages(self) -> None:
        window = self.build_window(MUSIC_UNLOCK_BIT)
        home = window.pages["home"]
        self.assertTrue(home.enter_password_mode(MUSIC_UNLOCK_BIT))
        home.show_passcode_result(
            MUSIC_UNLOCK_BIT,
            accepted=True,
            already_entered=True,
            feature_label="Media Player",
        )
        self.assertEqual(home.url_bar.text(), "password already entered")
        self.assertFalse(home._passcode_message_timer.isActive())
        self.assertTrue(home._passcode_finish_timer.isActive())

    def test_only_current_pages_are_instantiated(self) -> None:
        window = self.build_window()
        self.assertEqual(set(window.pages), {"home", "preferences", "preview", "player"})

        window.show_page("downloads")
        preferences = window.pages["preferences"]
        self.assertEqual(window._current_page_id, "preferences")
        self.assertEqual(preferences.active_section, "downloads")

        window.show_page("guide")
        self.assertEqual(window._current_page_id, "preferences")
        self.assertEqual(preferences.active_section, "info")
        self.assertEqual(preferences.active_guide_info_panel, "whats_new")

    def test_guide_uses_quick_link_stack_and_unlock_aware_topics(self) -> None:
        window = self.build_window()
        window.show_page("guide")
        self.app.processEvents()
        preferences = window.pages["preferences"]

        self.assertFalse(hasattr(preferences, "info_whats_new_button"))
        self.assertFalse(hasattr(preferences, "info_guide_button"))
        self.assertEqual(preferences.active_guide_info_panel, "whats_new")
        locked_topics = {
            str(preferences.guide_topic.itemData(index))
            for index in range(preferences.guide_topic.count())
        }
        self.assertNotIn("convert", locked_topics)
        self.assertNotIn("transfer", locked_topics)
        self.assertNotIn("search", locked_topics)
        self.assertNotIn("preferences", locked_topics)
        self.assertIn("preview", locked_topics)
        self.assertNotIn("media_player", locked_topics)

        preferences.show_guide_info_panel("license")
        self.assertEqual(preferences.active_guide_info_panel, "license")
        self.assertFalse(preferences.guide_license_content.isHidden())
        preferences.show_guide_info_panel("support")
        self.assertEqual(preferences.active_guide_info_panel, "support")
        self.assertFalse(preferences.guide_support_content.isHidden())
        self.assertFalse(preferences.guide_website_link.isEnabled())

        preferences.set_unlock_mask(
            PREVIEW_UNLOCK_BIT
            | MUSIC_UNLOCK_BIT
            | CONVERSION_UNLOCK_BIT
            | TRANSFER_UNLOCK_BIT
            | SEARCH_UNLOCK_BIT
        )
        unlocked_topics = {
            str(preferences.guide_topic.itemData(index))
            for index in range(preferences.guide_topic.count())
        }
        self.assertIn("preview", unlocked_topics)
        self.assertIn("media_player", unlocked_topics)
        self.assertIn("convert", unlocked_topics)
        self.assertIn("transfer", unlocked_topics)
        self.assertIn("search", unlocked_topics)
        self.assertNotIn("preferences", unlocked_topics)

        functional = FutureFeature("future", "Future", SEARCH_UNLOCK_BIT, functional=True)
        self.assertFalse(preferences._future_guide_visible(functional, 0))
        self.assertTrue(
            preferences._future_guide_visible(functional, SEARCH_UNLOCK_BIT)
        )

    def test_escape_returns_non_home_pages_directly_home(self) -> None:
        window = self.build_window()
        window.show_page("preferences")
        self.app.processEvents()
        self.assertEqual(window._current_page_id, "preferences")
        QTest.keyClick(window, Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertEqual(window._current_page_id, "home")

    def test_home_escape_quits_on_second_press_and_shift_escape_restarts_without_confirmations(self) -> None:
        window = self.build_window()
        self.assertEqual(window._current_page_id, "home")
        with patch.object(window, "close") as close_mock:
            QTest.keyClick(window, Qt.Key.Key_Escape)
            self.app.processEvents()
            close_mock.assert_not_called()
            QTest.keyClick(window, Qt.Key.Key_Escape)
            self.app.processEvents()
            close_mock.assert_called_once_with()
        # close() was mocked, so the force-quit request must not leak into the
        # real close in tearDown, which would arm the exit watchdog.
        window._force_quit_requested = False
        self.assertFalse(window._confirmation_active)
        self.assertEqual(window._confirmation_action, "")

        with patch.object(GhostbloodWindow, "restart_application", autospec=True) as restart_mock:
            QTest.keyClick(window, Qt.Key.Key_Escape, Qt.KeyboardModifier.ShiftModifier)
            self.app.processEvents()
            restart_mock.assert_called_once_with(window)

            # Ctrl+R is no longer an application command. It must not restart
            # Ghostblood when it reaches the global event filter.
            QTest.keyClick(window, Qt.Key.Key_R, Qt.KeyboardModifier.ControlModifier)
            self.app.processEvents()
            restart_mock.assert_called_once_with(window)
        self.assertFalse(window._confirmation_active)
        self.assertEqual(window._confirmation_action, "")

    def test_home_escape_needs_a_second_press_within_the_window(self) -> None:
        window = self.build_window()
        with patch.object(window, "close") as close_mock:
            QTest.keyClick(window, Qt.Key.Key_Escape)
            self.assertGreater(window._escape_quit_deadline, time.monotonic())
            # The first press expires, so the next one only arms it again.
            window._escape_quit_deadline = time.monotonic() - 1.0
            QTest.keyClick(window, Qt.Key.Key_Escape)
            self.app.processEvents()
            close_mock.assert_not_called()
            # Any other key disarms a pending quit.
            QTest.keyClick(window, Qt.Key.Key_A)
            self.assertEqual(window._escape_quit_deadline, 0.0)
            QTest.keyClick(window, Qt.Key.Key_Escape)
            self.app.processEvents()
            close_mock.assert_not_called()

    def test_close_stops_workers_before_removing_partial_files(self) -> None:
        window = self.build_window()
        partial = self.paths.temporary / ".media-item-test" / "video.f137.mp4.part"
        partial.parent.mkdir(parents=True, exist_ok=True)
        partial.write_bytes(b"partial")
        seen: dict[str, bool] = {}

        class FakeWorker:
            running = True

            def isRunning(self) -> bool:
                return self.running

            def stop_process_for_shutdown(self) -> None:
                seen["partial_present_when_stopped"] = partial.exists()

            def wait(self, _milliseconds: int) -> bool:
                self.running = False
                return True

        window.download_worker = FakeWorker()  # type: ignore[assignment]
        window._quit_confirmed = True  # the user already chose to quit
        window.close()
        self.app.processEvents()
        self.window = None
        self.assertTrue(seen["partial_present_when_stopped"])
        self.assertFalse(partial.exists())
        self.assertFalse(self.paths.temporary.exists())

    def test_force_quit_arms_an_exit_watchdog_and_still_cleans_up(self) -> None:
        window = self.build_window()
        partial = self.paths.temporary / ".media-item-test" / "audio.part"
        partial.parent.mkdir(parents=True, exist_ok=True)
        partial.write_bytes(b"partial")
        with patch("ghostblood.window.threading.Timer") as timer_mock:
            window.force_quit()
            self.app.processEvents()
        self.window = None
        timer_mock.assert_called_once()
        self.assertEqual(timer_mock.call_args.args[0], window._FORCE_QUIT_EXIT_SECONDS)
        timer_mock.return_value.start.assert_called_once_with()
        self.assertFalse(partial.exists())

    def test_normal_close_does_not_arm_the_exit_watchdog(self) -> None:
        window = self.build_window()
        with patch("ghostblood.window.threading.Timer") as timer_mock:
            window.close()
            self.app.processEvents()
        self.window = None
        timer_mock.assert_not_called()

    def test_escape_hint_appears_in_the_existing_message_area(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        with patch.object(window, "close"):
            QTest.keyClick(window, Qt.Key.Key_Escape)
            self.app.processEvents()
        window._force_quit_requested = False
        self.assertTrue(home._progress_visible)
        self.assertEqual(home.progress_status.text(), "Press Esc again to quit")

    def test_quit_asks_first_while_a_download_is_running(self) -> None:
        window = self.build_window()

        class RunningWorker:
            def isRunning(self) -> bool:
                return True

        window.download_worker = RunningWorker()
        with patch.object(window, "_stop_workers_for_quit") as stop:
            window.force_quit()
            self.app.processEvents()
        stop.assert_not_called()
        self.assertTrue(window._confirmation_active)
        self.assertFalse(window._force_quit_requested)
        # Confirming is an explicit choice, so the next close goes through.
        window._quit_confirmed = True
        window.download_worker = None
        window.close()
        self.app.processEvents()
        self.window = None

    def test_quit_is_immediate_when_nothing_is_running(self) -> None:
        window = self.build_window()
        with patch.object(window, "close") as close:
            window.force_quit()
        close.assert_called_once()
        window._force_quit_requested = False

    def _auth_required(self, url):
        from ghostblood.source_resolver import ResolutionState, ResolvedSource

        return ResolvedSource(
            success=False,
            state=ResolutionState.AUTHENTICATION_REQUIRED,
            original_url=url,
            error="This source requires authentication before Ghostblood can access its media.",
        )

    def test_a_login_wall_turns_the_function_bar_into_the_sign_in_card(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        window._inspection_urls = ["https://www.example.test/private/1"]
        from unittest.mock import patch as _patch

        # GB-017: the card depends on which browsers this computer has; with none
        # it opens in typed mode, so this test pins that and does not depend on
        # the machine it runs on.
        with _patch("ghostblood.download_controller.installed_cookie_browsers", return_value=[]), \
                _patch("ghostblood.download_controller.find_browser", return_value="/fake/msedge"):
            window._source_inspection_finished(
                "https://www.example.test/private/1",
                self._auth_required("https://www.example.test/private/1"),
            )
        for _ in range(30):
            self.app.processEvents()
            QTest.qWait(20)
        self.assertTrue(home.sign_in_active())
        self.assertTrue(home.sign_in.isVisible())
        self.assertEqual(home.sign_in.heading.text(), "Sign in to example.test")
        self.assertFalse(home.sign_in.sign_in_button.isEnabled())
        # The card takes exactly the function bar's width.
        self.assertEqual(
            home.sign_in.width(), round(516 * home._scale_factor)
        )
        seen = []
        home.sign_in_submitted.connect(lambda u, p: seen.append((u, p)))
        home.sign_in.user_edit.setText("me@example.test")
        home.sign_in.password_edit.setText("hunter2")
        self.assertTrue(home.sign_in.sign_in_button.isEnabled())
        from unittest.mock import patch

        from ghostblood.signin_worker import SignInWorker

        with patch.object(SignInWorker, "start"):
            home.sign_in.sign_in_button.click()
        self.assertEqual(seen, [("me@example.test", "hunter2")])
        # Nothing typed stays in the fields.
        self.assertEqual(home.sign_in.user_edit.text(), "")
        self.assertEqual(home.sign_in.password_edit.text(), "")
        home.sign_in.ask_code("Enter the code")
        self.assertTrue(home.sign_in.code_edit.isVisible())
        self.assertFalse(home.sign_in.password_edit.isVisible())
        window._signin_worker = None

    def _sign_in_card(self, browsers, can_type=True):
        window = self.build_window()
        home = window.pages["home"]
        window._inspection_urls = ["https://www.example.test/private/1"]
        from unittest.mock import patch as _patch

        with _patch("ghostblood.download_controller.installed_cookie_browsers", return_value=list(browsers)), \
                _patch("ghostblood.download_controller.find_browser",
                       return_value="/fake/msedge" if can_type else None):
            window._source_inspection_finished(
                "https://www.example.test/private/1",
                self._auth_required("https://www.example.test/private/1"),
            )
        for _ in range(30):
            self.app.processEvents()
            QTest.qWait(10)
        return window, home.sign_in

    def test_sign_in_card_with_one_browser_preselects_it(self) -> None:
        window, card = self._sign_in_card(["firefox"])
        self.assertTrue(card.browser_combo.isVisible())
        self.assertEqual(card.selected_browser(), "firefox")
        self.assertTrue(card.sign_in_button.isEnabled())
        self.assertEqual(card.sign_in_button.text(), "Use Firefox")
        window._signin_worker = None

    def test_sign_in_card_preselects_the_first_of_several_browsers(self) -> None:
        window, card = self._sign_in_card(["chrome", "firefox", "edge"])
        self.assertEqual(card.selected_browser(), "chrome")
        self.assertEqual(card.browser_combo.count(), 3)
        window._signin_worker = None

    def test_sign_in_card_switches_between_browser_and_typed_modes(self) -> None:
        window, card = self._sign_in_card(["firefox"])
        card.browser_button.click()  # "Type my details instead"
        self.assertTrue(card.user_edit.isVisible())
        self.assertFalse(card.sign_in_button.isEnabled())
        card.user_edit.setText("me@example.test")
        self.assertFalse(card.sign_in_button.isEnabled())  # still incomplete
        card.password_edit.setText("pw")
        self.assertTrue(card.sign_in_button.isEnabled())
        card.browser_button.click()  # back to the browser
        self.assertTrue(card.browser_combo.isVisible())
        self.assertTrue(card.sign_in_button.isEnabled())
        self.assertEqual(card.selected_browser(), "firefox")
        window._signin_worker = None

    def test_sign_in_card_browser_choice_is_handed_over(self) -> None:
        window, card = self._sign_in_card(["chrome", "firefox"])
        asked = []
        card.browser_requested.connect(asked.append)
        card.browser_combo.setCurrentIndex(1)
        card.sign_in_button.click()
        self.assertEqual(asked, ["firefox"])
        window._signin_worker = None

    def test_sign_in_card_browser_failure_shows_an_error_and_stays_usable(self) -> None:
        window, card = self._sign_in_card(["firefox"])
        card.show_error("Firefox did not give access.")
        self.assertIn("Firefox did not give access", card.status.text())
        self.assertTrue(card.sign_in_button.isEnabled())
        window._signin_worker = None

    # ----- Partly-built plan: cookies file, Firefox steering, Clear Sign-ins -----

    def _cookie_file(self, *lines: str, name: str = "exported-cookies.txt") -> Path:
        path = Path(self.temporary.name) / name
        path.write_text("# Netscape HTTP Cookie File\n" + "\n".join(lines) + "\n", encoding="utf-8")
        return path

    def test_sign_in_card_offers_a_cookies_file_in_both_views(self) -> None:
        window, card = self._sign_in_card(["chrome"])
        self.assertTrue(card.cookie_file_button.isVisible())
        asked = []
        card.cookie_file_requested.connect(lambda: asked.append(True))
        with patch.object(window, "_ask_cookie_file_path", return_value="") as picker:
            card.cookie_file_button.click()
        picker.assert_called_once()
        self.assertEqual(asked, [True])
        card.browser_button.click()  # typed view
        self.assertTrue(card.user_edit.isVisible())
        self.assertTrue(card.cookie_file_button.isVisible())
        card.ask_code("Enter the code")
        self.assertFalse(card.cookie_file_button.isVisible())
        window._signin_worker = None

    def test_sign_in_card_fits_every_control(self) -> None:
        for browsers, can_type, typed in (
            (["chrome", "firefox"], True, False),
            (["chrome"], True, True),
            (["firefox"], False, False),
            ([], False, False),
        ):
            with self.subTest(browsers=browsers, can_type=can_type, typed=typed):
                window, card = self._sign_in_card(browsers, can_type)
                if typed:
                    card.browser_button.click()
                for _ in range(20):
                    self.app.processEvents()
                    QTest.qWait(10)
                if not typed:  # switching views keeps the card's opening height
                    self.assertEqual(card.height(), round(card.preferred_height() * window.pages["home"]._scale_factor))
                visible = [
                    w for w in (
                        card.heading, card.message, card.browser_combo, card.note, card.user_edit,
                        card.password_edit, card.typing_note, card.cookie_file_button, card.status,
                        card.sign_in_button, card.browser_button, card.cancel_button,
                    ) if w.isVisible()
                ]
                for widget in visible:
                    self.assertTrue(
                        card.rect().contains(widget.geometry()),
                        f"{widget.objectName() or widget.text()} {widget.geometry()} outside {card.rect()}",
                    )
                link = card.cookie_file_button.geometry()
                for widget in visible:
                    if widget in (card.cookie_file_button, card.heading, card.message):
                        continue
                    self.assertFalse(link.intersects(widget.geometry()), widget.objectName())
                window.close()
                self.window = None

    def test_firefox_only_never_offers_to_type_details(self) -> None:
        window, card = self._sign_in_card(["firefox"], can_type=False)
        self.assertTrue(card.browser_combo.isVisible())
        self.assertEqual(card.selected_browser(), "firefox")
        self.assertTrue(card.browser_button.isHidden())
        self.assertTrue(card.typing_note.isVisible())
        self.assertIn("Typing your details needs Edge or Chrome", card.typing_note.text())
        self.assertTrue(card.cookie_file_button.isVisible())
        card._toggle_view()
        self.assertTrue(card.user_edit.isHidden())
        window._signin_worker = None

    def test_no_browser_at_all_leaves_the_cookies_file(self) -> None:
        window, card = self._sign_in_card([], can_type=False)
        self.assertTrue(card.browser_combo.isHidden())
        self.assertTrue(card.user_edit.isHidden())
        self.assertTrue(card.sign_in_button.isHidden())
        self.assertTrue(card.browser_button.isHidden())
        self.assertTrue(card.cookie_file_button.isVisible())
        self.assertIn("cookies file", card.message.text())
        window._signin_worker = None

    def test_a_cookies_file_loads_the_sign_in_and_retries_the_link(self) -> None:
        window, card = self._sign_in_card(["chrome"])
        home = window.pages["home"]
        path = self._cookie_file(
            ".example.test\tTRUE\t/\tTRUE\t2147483647\tsessionid\tsecret-value-1",
            ".bank.test\tTRUE\t/\tTRUE\t2147483647\tbanksid\tsecret-value-2",
        )
        retried = []
        window.COOKIE_NOTICE_MS = 10
        with patch.object(window, "_ask_cookie_file_path", return_value=str(path)), \
                patch.object(window, "_inspect_download_sources", side_effect=lambda urls: retried.append(urls)):
            card.cookie_file_button.click()
            self.assertIn("Loaded sign-in for example.test from exported-cookies.txt", card.message.text())
            self.assertIn("Ignored 1 cookie for other sites", card.message.text())
            for _ in range(60):
                self.app.processEvents()
                QTest.qWait(10)
                if retried:
                    break
        self.assertEqual(retried, [["https://www.example.test/private/1"]])
        self.assertIn("https://www.example.test/private/1", window._signin_tried)
        self.assertTrue(window.site_session_store.has_session_for("https://www.example.test/x"))
        self.assertFalse(window.site_session_store.has_session_for("https://bank.test/"))
        self.assertFalse(home.sign_in_active())
        log = window.message_log_file.read_text(encoding="utf-8")
        self.assertIn("Using a cookies file for example.test", log)
        for secret in ("secret-value-1", "secret-value-2", "sessionid", "banksid", str(path)):
            self.assertNotIn(secret, log)
        window.site_session_store.sign_out()

    def test_a_cookies_file_that_does_not_fit_says_why(self) -> None:
        window, card = self._sign_in_card(["chrome"])
        wrong = Path(self.temporary.name) / "notes.txt"
        wrong.write_text("hello\n", encoding="utf-8")
        cases = (
            (wrong, "That file isn't a cookies.txt file."),
            (self._cookie_file(".other.test\tTRUE\t/\tFALSE\t2147483647\tx\ty", name="other.txt"),
             "That file has no cookies for example.test."),
            (self._cookie_file(".example.test\tTRUE\t/\tFALSE\t1000\tx\ty", name="old.txt"),
             "Every cookie for example.test in that file has expired. Export a fresh one."),
        )
        for path, message in cases:
            with self.subTest(message=message):
                with patch.object(window, "_ask_cookie_file_path", return_value=str(path)), \
                        patch.object(window, "_inspect_download_sources") as inspect:
                    card.cookie_file_button.click()
                self.assertEqual(card.status.text(), message)
                inspect.assert_not_called()
                self.assertTrue(window.pages["home"].sign_in_active())
        self.assertEqual(window.site_session_store.signed_in_sites(), [])
        window._signin_worker = None

    def test_typed_sign_in_uses_the_browser_picked_in_the_card(self) -> None:
        window, card = self._sign_in_card(["brave", "firefox"])
        from ghostblood.signin_worker import SignInWorker

        card.browser_button.click()
        card.user_edit.setText("me@example.test")
        card.password_edit.setText("pw")
        with patch.object(SignInWorker, "start"):
            card.sign_in_button.click()
        self.assertEqual(window._signin_worker._browser, "brave")
        window._signin_worker = None

    def test_maintenance_lists_sign_ins_and_clear_forgets_them(self) -> None:
        from ghostblood.site_sessions import browser_cookie_source, set_browser_cookie_source

        window = self.build_window()
        preferences = window.pages["preferences"]
        window.show_page("preferences")
        preferences.show_section("maintenance")
        self.app.processEvents()
        row = preferences.sign_ins_maintenance
        self.assertEqual(row.title.property("fullText") or row.title.text(), "Sign-ins")
        self.assertEqual(row.description.text(), "None this session")
        self.assertFalse(row.button.isEnabled())
        self.assertTrue(preferences.maintenance_container.rect().contains(row.geometry()))
        for tool_row in preferences.tool_rows.values():
            self.assertTrue(preferences.maintenance_container.rect().contains(tool_row.geometry()))
            self.assertFalse(tool_row.geometry().intersects(row.geometry()))

        store = window.site_session_store
        store.import_cookie_file(self._cookie_file(
            ".a.test\tTRUE\t/\tFALSE\t0\tx\t1", ".b.test\tTRUE\t/\tFALSE\t0\tx\t1",
            ".c.test\tTRUE\t/\tFALSE\t0\tx\t1", ".d.test\tTRUE\t/\tFALSE\t0\tx\t1",
        ))
        set_browser_cookie_source("firefox", ["https://e.test/"])
        preferences.show_section("maintenance")
        self.app.processEvents()
        self.assertEqual(row.description.text(), "5 sites this session: a.test, b.test, c.test and 2 more")
        self.assertTrue(row.button.isEnabled())
        row.button.click()
        self.app.processEvents()
        self.assertEqual(row.description.text(), "Cleared")
        self.assertFalse(row.button.isEnabled())
        self.assertEqual(store.signed_in_sites(), [])
        self.assertEqual(browser_cookie_source("https://e.test/"), "")
        self.assertEqual(preferences.sign_ins_summary(["a.test"]), "1 site this session: a.test")

    # ----- Partly-built plan: Audio Format, acceleration, retired settings -----

    def test_quality_card_offers_audio_format_only_when_asked(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        bar = home.download_step_bar
        window._pending_queue_items = [QueueItem(url="https://example.test/a", title="A")]
        self.settings.setValue("downloads/ask_quality", True)
        self.settings.setValue("downloads/audio_format", "m4a")
        home.audio_radio.setChecked(True)
        selected = []
        with patch.object(window, "_download_quality_selected", side_effect=lambda q, f="": selected.append((q, f))):
            window._continue_queue_setup([{"url": "https://example.test/a", "title": "A"}], "Q")
            for _ in range(30):
                self.app.processEvents()
                QTest.qWait(10)
            self.assertTrue(bar.audio_format_combo.isVisible())
            self.assertEqual(bar.audio_format_combo.currentData(), "m4a")
            self.assertTrue(bar.rect().contains(bar.audio_format_combo.geometry()))
            for button in (bar.cancel_button, bar.confirm_button, bar.preview_button):
                self.assertFalse(bar.audio_format_combo.geometry().intersects(button.geometry()))
            bar.audio_format_combo.setCurrentIndex(bar.audio_format_combo.findData("opus"))
            bar.confirm_button.click()
            self.app.processEvents()
        self.assertEqual(selected, [("Highest", "opus")])
        # The setting is unchanged by the per-download choice.
        self.assertEqual(self.settings.value("downloads/audio_format"), "m4a")

        # Video downloads never show it.
        home.finish_download_step()
        for _ in range(30):
            self.app.processEvents()
            QTest.qWait(10)
        home.begin_download_quality_step("High", "")
        self.app.processEvents()
        self.assertTrue(bar.audio_format_combo.isHidden())
        self.assertEqual(bar.selected_audio_format(), "")

    def test_per_download_audio_format_beats_the_setting_for_that_queue_only(self) -> None:
        from ghostblood.download_queue import QueueRun
        from ghostblood.downloader import DownloadRequest

        window = self.build_window()
        self.settings.setValue("downloads/audio_format", "mp3")
        self.settings.setValue("downloads/acceleration_level", "Fast")
        request = DownloadRequest(url="https://example.test/a", mode="audio", quality="High", destination=Path(self.temporary.name))
        configured = window._configured_download_request(request)
        self.assertEqual(configured.audio_format, "mp3")
        self.assertEqual(configured.acceleration_connections, 8)
        self.assertTrue(configured.acceleration_enabled)
        window.queue_run = QueueRun(
            items=[QueueItem(url="https://example.test/a")], destination=Path(self.temporary.name),
            name="Q", quality="High", media_mode="audio", audio_format="opus",
        )
        self.assertEqual(window._configured_download_request(request).audio_format, "opus")
        window.queue_run = None
        self.settings.setValue("downloads/acceleration_level", "Off")
        off = window._configured_download_request(request)
        self.assertFalse(off.acceleration_enabled)
        self.assertEqual(off.acceleration_connections, 1)

    def test_a_download_note_reaches_the_message_log(self) -> None:
        window = self.build_window()
        window._log_download_note(DownloadResult(success=True, note="Site limited parallel pieces; retried at Balanced."))
        self.assertIn("retried at Balanced", window.message_log_file.read_text(encoding="utf-8"))

    def test_retired_settings_are_removed_and_the_old_switch_becomes_off(self) -> None:
        for key, value in (
            ("downloads/ask_overwrite", True),
            ("downloads/default_type", "Audio"),
            ("history/enabled", True),
            ("preview/clear_on_close", True),
            ("downloads/acceleration_enabled", False),
            ("downloads/acceleration_level", "Maximum"),
        ):
            self.settings.setValue(key, value)
        window = self.build_window()
        for key in (
            "downloads/ask_overwrite", "downloads/default_type", "history/enabled",
            "preview/clear_on_close", "downloads/acceleration_enabled",
        ):
            self.assertFalse(self.settings.contains(key), key)
        self.assertEqual(self.settings.value("downloads/acceleration_level"), "Off")
        self.assertEqual(window.pages["preferences"].acceleration_combo.currentText(), "Off")

    def test_switch_left_on_keeps_the_saved_level(self) -> None:
        self.settings.setValue("downloads/acceleration_enabled", True)
        self.settings.setValue("downloads/acceleration_level", "Fast")
        self.build_window()
        self.assertFalse(self.settings.contains("downloads/acceleration_enabled"))
        self.assertEqual(self.settings.value("downloads/acceleration_level"), "Fast")

    def test_sign_in_card_closes_on_escape_and_restores_home(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        window._inspection_urls = ["https://www.example.test/private/1"]
        window._source_inspection_finished(
            "https://www.example.test/private/1",
            self._auth_required("https://www.example.test/private/1"),
        )
        for _ in range(30):
            self.app.processEvents()
            QTest.qWait(20)
        self.assertTrue(home.sign_in_active())
        QTest.keyClick(window, Qt.Key.Key_Escape)
        for _ in range(30):
            self.app.processEvents()
            QTest.qWait(20)
        self.assertFalse(home.sign_in_active())
        self.assertFalse(home.sign_in.isVisible())
        self.assertFalse(window._force_quit_requested)

    def test_successful_sign_in_keeps_cookies_in_memory_and_retries_the_link(self) -> None:
        from unittest.mock import patch

        from ghostblood.site_login import LoginResult, Outcome

        window = self.build_window()
        url = "https://www.example.test/private/1"
        window._inspection_urls = [url]
        window._source_inspection_finished(url, self._auth_required(url))
        for _ in range(30):
            self.app.processEvents()
            QTest.qWait(20)
        cookies = [{"name": "sid", "value": "SECRET", "domain": ".example.test", "path": "/", "secure": True,
                    "httpOnly": True, "expires": -1}]
        with patch.object(window, "_inspect_download_sources") as retry:
            window._sign_in_finished(LoginResult(Outcome.SIGNED_IN, cookies=cookies))
            for _ in range(40):
                self.app.processEvents()
                QTest.qWait(20)
        retry.assert_called_once_with([url])
        self.assertTrue(window.site_session_store.has_session_for(url))
        usable = window.site_session_store.usable_cookie_file(url)
        self.assertIn("SECRET", usable.read_text(encoding="utf-8"))
        self.assertFalse(any(
            "SECRET" in p.read_text(encoding="utf-8", errors="ignore")
            for p in self.paths.app_data.rglob("*") if p.is_file() and p != usable
        ))
        window.site_session_store.sign_out()
        self.assertFalse(usable.exists())

    def test_use_my_browser_sign_in_sets_the_browser_for_this_run_only(self) -> None:
        from unittest.mock import patch

        from ghostblood.site_sessions import browser_cookie_args, set_browser_cookie_source

        window = self.build_window()
        url = "https://www.example.test/private/1"
        window._inspection_urls = [url]
        window._source_inspection_finished(url, self._auth_required(url))
        for _ in range(30):
            self.app.processEvents()
            QTest.qWait(20)
        try:
            with patch("ghostblood.download_controller.installed_cookie_browsers", return_value=["edge"]), \
                    patch.object(window, "_inspect_download_sources") as retry:
                window._sign_in_use_browser()
                for _ in range(40):
                    self.app.processEvents()
                    QTest.qWait(20)
            retry.assert_called_once_with([url])
            self.assertEqual(browser_cookie_args(url), ["--cookies-from-browser", "edge"])
            # GB-016: only for the site that asked, never for an unrelated item.
            self.assertEqual(browser_cookie_args("https://other.test/v"), [])
            # Refused again: the choice is dropped and the user is told why.
            window._inspection_urls = [url]
            window._source_inspection_finished(url, self._auth_required(url))
            self.assertEqual(browser_cookie_args(url), [])
        finally:
            set_browser_cookie_source("")
            window.pages["home"].request_progress_acknowledgement  # keep the attribute referenced

    def test_sign_in_card_offers_the_browsers_first_and_explains_the_limits(self) -> None:
        from unittest.mock import patch

        from ghostblood.site_sessions import browser_cookie_args, set_browser_cookie_source

        window = self.build_window()
        home = window.pages["home"]
        url = "https://www.example.test/private/1"
        window._inspection_urls = [url]
        try:
            with patch("ghostblood.download_controller.installed_cookie_browsers",
                       return_value=["firefox", "edge", "chrome"]), \
                    patch.object(window, "_inspect_download_sources") as retry:
                window._source_inspection_finished(url, self._auth_required(url))
                for _ in range(30):
                    self.app.processEvents()
                    QTest.qWait(20)
                card = home.sign_in
                self.assertTrue(card.browser_combo.isVisible())
                self.assertFalse(card.user_edit.isVisible())
                self.assertEqual(card.selected_browser(), "firefox")
                self.assertEqual(
                    [card.browser_combo.itemText(i) for i in range(card.browser_combo.count())],
                    ["Firefox", "Edge", "Chrome"],
                )
                self.assertIn("no browser is guaranteed", card.note.text())
                self.assertIn("Firefox", card.note.text())
                self.assertEqual(card.sign_in_button.text(), "Use Firefox")
                # Switch to typing details and back.
                card.browser_button.click()
                self.assertTrue(card.user_edit.isVisible())
                card.browser_button.click()
                self.assertTrue(card.browser_combo.isVisible())
                card.browser_combo.setCurrentIndex(2)
                card.sign_in_button.click()
                for _ in range(40):
                    self.app.processEvents()
                    QTest.qWait(20)
            retry.assert_called_once_with([url])
            self.assertEqual(browser_cookie_args(url), ["--cookies-from-browser", "chrome"])
        finally:
            set_browser_cookie_source("")

    def test_escape_hint_does_not_disturb_a_running_operation(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        home.begin_progress("Downloading video")
        self.app.processEvents()
        cancel_before = home._cancel_enabled
        with patch.object(window, "close"):
            QTest.keyClick(window, Qt.Key.Key_Escape)
            self.app.processEvents()
        self.assertEqual(home.progress_status.text(), "Press Esc again to quit")
        self.assertTrue(home._progress_visible)
        self.assertEqual(home._cancel_enabled, cancel_before)
        # Once the hint expires the operation's own stage text returns.
        home._transient_status_until = 0.0
        home._render_ellipsis()
        self.assertTrue(home.progress_status.text().startswith("Downloading video"))

    def test_dialogs_keep_their_own_escape_and_tab_behaviour(self) -> None:
        window = self.build_window()
        dialog = QDialog(window)
        layout = QVBoxLayout(dialog)
        first = QLineEdit(dialog)
        second = QLineEdit(dialog)
        layout.addWidget(first)
        layout.addWidget(second)
        dialog.show()
        first.setFocus()
        self.app.processEvents()

        with patch.object(window, "close") as close_mock:
            for _ in range(2):
                self.app.sendEvent(
                    first,
                    QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier),
                )
            close_mock.assert_not_called()
        self.assertEqual(window._escape_quit_deadline, 0.0)

        before = window._tab_focus_step
        self.app.sendEvent(
            first,
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier),
        )
        self.app.processEvents()
        self.assertEqual(window._tab_focus_step, before)
        self.assertIs(dialog.focusWidget(), second)
        dialog.close()

    def test_guide_preserves_standard_frame_and_even_three_panel_composition(self) -> None:
        window = self.build_window()
        window.show_page("guide")
        self.app.processEvents()
        preferences = window.pages["preferences"]

        self.assertEqual((window.width(), window.height()), (720, 450))
        self.assertEqual(preferences.active_section, "info")
        self.assertEqual(preferences.info_container.objectName(), "GuidePageSurface")
        self.assertEqual(preferences.info_container.metaObject().className(), "QWidget")
        self.assertIs(preferences.info_container.parent(), preferences)
        self.assertTrue(preferences.scroll.isHidden())
        self.assertEqual(
            preferences.scroll.verticalScrollBarPolicy(),
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
        )
        self.assertEqual(preferences.guide_left_panel.geometry().getRect(), (10, 8, 334, 368))
        self.assertEqual(preferences.guide_topic.geometry().getRect(), (28, 40, 278, 34))
        self.assertEqual(preferences.guide_intro.geometry().getRect(), (28, 82, 278, 48))
        self.assertEqual(preferences.guide_topic.x(), preferences.guide_intro.x())
        self.assertEqual(preferences.guide_topic.width(), preferences.guide_intro.width())
        self.assertEqual(preferences.guide_information_panel.geometry().getRect(), (354, 8, 342, 248))
        self.assertEqual(preferences.guide_quick_links_panel.geometry().getRect(), (354, 264, 342, 112))
        self.assertEqual(preferences.guide_release_timeline.geometry().getRect(), (0, 0, 318, 196))
        self.assertEqual(
            preferences.guide_left_panel.geometry().bottom(),
            preferences.guide_quick_links_panel.geometry().bottom(),
        )
        self.assertEqual(
            preferences.guide_quick_links_panel.geometry().top()
            - preferences.guide_information_panel.geometry().bottom() - 1,
            8,
        )
        self.assertFalse(hasattr(preferences, "cleanup_release_title"))
        self.assertFalse(hasattr(preferences, "release_divider_two"))
        self.assertFalse(hasattr(preferences, "guide_tip"))
        self.assertFalse(hasattr(preferences, "current_release_badge"))
        self.assertFalse(hasattr(preferences, "full_changelog_button"))
        for row in preferences.guide_steps:
            self.assertEqual(row.number.x(), 0)
            self.assertEqual(row.title.x(), 28)
        self.assertEqual(
            [row.title.text() for row in preferences.guide_steps],
            ["Add a URL", "Choose Options", "Download", "Enjoy"],
        )
        self.assertEqual(
            preferences.guide_steps[0].description.text(),
            "Paste a valid URL for audio or video content into the input field on the Home tab.",
        )
        self.assertEqual(
            preferences.guide_steps[1].description.text(),
            "Select your preferred media type, quality, and any advanced download options.",
        )


    def test_preview_authorization_is_functional(self) -> None:
        window = self.build_window(PREVIEW_UNLOCK_BIT)
        self.assertTrue(window.preview_unlocked())
        preferences = window.pages["preferences"]
        window.show_page("preferences")
        preferences.show_section("general")
        self.app.processEvents()
        # Preview has no options in Preferences any more: it is always on.
        self.assertTrue(window.preview_enabled())
        self.assertFalse(hasattr(preferences, "preview_behavior_panel"))

        window.open_preview_page()
        self.app.processEvents()
        self.assertEqual(window._current_page_id, "preview")
        self.assertIs(window.page_stack.currentWidget(), window.pages["preview"])

    def _preview_window(self, urls: list[str], context: str = "home"):
        window = self.build_window(PREVIEW_UNLOCK_BIT)
        prepared: list[tuple[int, str | None, int]] = []
        window._prepare_preview_item = (  # type: ignore[method-assign]
            lambda index, quality=None, start_ms=0: prepared.append((index, quality, start_ms))
        )
        window.open_preview_page()
        entries = [(f"Video {i + 1}", url) for i, url in enumerate(urls)]
        window._begin_preview_session(entries, "High", context, "video")
        self.app.processEvents()
        return window, prepared

    def test_preview_controls_buffering_text_and_errors_sit_on_the_video(self) -> None:
        window, _prepared = self._preview_window(["https://example.test/a"])
        page = window.preview_page
        page.resize(900, 520)
        page.apply_scale(1.0)
        self.app.processEvents()
        page.set_loading(True)
        self.app.processEvents()
        status = page.status_label
        surface = page.canvas
        # Buffering text: bottom-left with equal left and bottom padding.
        self.assertEqual(status.text()[:9], "Preparing")
        self.assertEqual(status.x(), surface.height() - (status.y() + status.height()))
        page.set_loading(False)
        self.assertTrue(page.status_label.isHidden())
        page.set_error("This video is private.")
        self.assertFalse(page.error_label.isHidden())
        self.assertEqual(page.error_label.text(), "This video is private.")
        self.assertEqual(page.last_error, "This video is private.")
        # Single video: no previous/next controls.
        self.assertTrue(page.previous_button.isHidden())
        self.assertTrue(page.next_button.isHidden())

    def test_preview_end_of_video_error_is_the_end_not_a_failure(self) -> None:
        window, _prepared = self._preview_window(["https://example.test/a"])
        page = window.preview_page
        page.set_stream("http://127.0.0.1:9/preview.ts", "video", duration_s=60.0)
        self.app.processEvents()
        notes: list[str] = []
        page.diagnostic.connect(notes.append)
        completed = {"yes": False}
        page.stream_completed_check = lambda: completed["yes"]

        def error_at(ms: int) -> None:
            page._ended = False
            with patch.object(type(page), "current_position_ms", new_callable=lambda: property(lambda self: ms)):
                page._player_error(None, "Demuxing failed")

        # a few percent short of the stated length still counts as the end
        error_at(58_000)
        self.assertTrue(page._ended)
        self.assertTrue(page.error_label.isHidden())
        # well short of the end, but the whole stream arrived and playback is past halfway
        completed["yes"] = True
        error_at(40_000)
        self.assertTrue(page._ended)
        self.assertTrue(page.error_label.isHidden())
        self.assertTrue(any("treated as the end" in note for note in notes))
        # early in the video with a complete stream: resume from there instead of failing
        with patch.object(page, "_load_stream") as reload:
            error_at(10_000)
        reload.assert_called_once_with(10_000)
        self.assertTrue(page.error_label.isHidden())
        # a stream that did not finish cleanly is still an honest error
        completed["yes"] = False
        error_at(10_000)
        self.assertFalse(page.error_label.isHidden())

    def test_preview_click_on_the_picture_does_not_pause(self) -> None:
        window, _prepared = self._preview_window(["https://example.test/a"])
        page = window.preview_page
        page.resize(900, 520)
        page.apply_scale(1.0)
        page.set_stream("http://127.0.0.1:9/preview.ts", "video", duration_s=60.0)
        self.app.processEvents()
        with patch.object(page.player, "pause") as pause, patch.object(page.player, "play") as play, \
                patch.object(page, "_load_stream") as reload:
            QTest.mouseClick(page.chrome, Qt.MouseButton.LeftButton, pos=page.chrome.rect().center())
            QTest.mouseClick(page.canvas.view.viewport(), Qt.MouseButton.LeftButton)
            self.app.processEvents()
            pause.assert_not_called()
            play.assert_not_called()
            # Space (and K) still toggle playback; the Play button is the other way.
            self.assertTrue(page.handle_key(int(Qt.Key.Key_Space)))
            self.assertTrue(page.handle_key(int(Qt.Key.Key_K)))
            self.assertFalse(page.play_button.icon().isNull())
        page.clear_media()

    def test_preview_player_controls_collapse_speed_and_keys(self) -> None:
        window, _prepared = self._preview_window(["https://example.test/a"])
        page = window.preview_page
        page.resize(900, 520)
        page.apply_scale(1.0)
        page.set_stream("http://127.0.0.1:9/preview.ts", "video", duration_s=100.0)
        self.app.processEvents()
        # Every control is drawn, not missing an image asset.
        for button in (
            page.play_button, page.volume_button, page.fullscreen_button,
            page.mini_button, page.collapse_button, page.expand_button,
        ):
            self.assertFalse(button.icon().isNull(), button.toolTip())
        self.assertFalse(page.collapsed)
        self.assertFalse(page.capsule.isHidden())
        page.collapse_button.click()
        self.assertTrue(page.collapsed)
        self.assertTrue(page.capsule.isHidden())
        self.assertFalse(page.expand_button.isHidden())
        self.assertFalse(page.progress_line.isHidden())
        page.expand_button.click()
        self.assertFalse(page.collapsed)
        self.assertFalse(page.capsule.isHidden())
        # Speed.
        page.set_speed(1.5)
        self.assertEqual(page.speed_button.text(), "1.5×")
        self.assertAlmostEqual(page.player.playbackRate(), 1.5)
        page.handle_key(int(Qt.Key.Key_BracketRight))
        self.assertEqual(page._speed, 2.0)
        page.handle_key(int(Qt.Key.Key_BracketLeft))
        page.handle_key(int(Qt.Key.Key_BracketLeft))
        self.assertEqual(page._speed, 1.25)
        # Seek keys, volume wheel, mute.
        page._seek_to_ms(30_000)
        page.handle_key(int(Qt.Key.Key_L))
        self.assertEqual(page.current_position_ms, 40_000)
        page.handle_key(int(Qt.Key.Key_5))
        self.assertEqual(page.current_position_ms, 50_000)
        page.handle_key(int(Qt.Key.Key_Home))
        self.assertEqual(page.current_position_ms, 0)
        page.volume_slider.setValue(50)
        page._wheel_volume(120)
        self.assertEqual(page.volume_slider.value(), 55)
        page.handle_key(int(Qt.Key.Key_C))
        self.assertTrue(page.collapsed)
        page.handle_key(int(Qt.Key.Key_C))
        page.clear_media()

    def test_preview_miniplayer_moves_the_video_and_returns(self) -> None:
        window, _prepared = self._preview_window(["https://example.test/a"])
        page = window.preview_page
        page.resize(900, 520)
        page.apply_scale(1.0)
        page.set_stream("http://127.0.0.1:9/preview.ts", "video", duration_s=100.0)
        self.app.processEvents()
        asked = []
        page.expand_requested.connect(lambda: asked.append(True))
        page.mini_button.click()
        self.assertTrue(page.miniplayer_open)
        self.assertTrue(page.miniplayer.isVisible())
        self.assertFalse(page.mini_note.isHidden())
        # Leaving the page keeps it playing in the miniplayer.
        with patch.object(page.player, "pause") as pause:
            page.close_page()
            pause.assert_not_called()
        page.miniplayer.expand_button.click()
        self.assertFalse(page.miniplayer_open)
        self.assertFalse(page.miniplayer.isVisible())
        self.assertEqual(asked, [True])
        page.enter_miniplayer()
        page.clear_media()
        self.assertFalse(page.miniplayer_open)
        self.assertFalse(page.miniplayer.isVisible())

    def test_preview_scrubber_needs_a_duration_and_hides_for_live(self) -> None:
        window, _prepared = self._preview_window(["https://example.test/a"])
        page = window.preview_page
        page.set_stream("http://127.0.0.1:9/preview.ts", "video", duration_s=185.0)
        self.assertFalse(page.position_slider.isHidden())
        self.assertEqual(page.position_slider.maximum(), 185_000)
        self.assertEqual(page.duration_label.text(), "3:05")
        page.clear_media()
        page.set_live(True)
        page.set_stream("http://127.0.0.1:9/preview.ts", "video", duration_s=0.0)
        self.assertTrue(page.position_slider.isHidden())
        self.assertEqual(page.elapsed_label.text(), "LIVE")
        self.assertEqual(page.download_button.text(), "Record")
        page.clear_media()

    def test_preview_seek_restarts_the_stream_at_the_new_time(self) -> None:
        window, _prepared = self._preview_window(["https://example.test/a"])
        page = window.preview_page
        page.set_stream("http://127.0.0.1:9/preview.ts", "video", duration_s=300.0)
        page._seek_to_ms(90_000)
        self.assertIn("start=90.000", page.media_url.toString())
        self.assertEqual(page.current_position_ms, 90_000)
        page._seek_to_ms(0)
        self.assertNotIn("start=", page.media_url.toString())
        page.clear_media()

    def test_preview_cycles_the_queue_and_resets_quality_to_the_queue_default(self) -> None:
        window, prepared = self._preview_window(
            ["https://example.test/a", "https://example.test/b", "https://example.test/c"]
        )
        page = window.preview_page
        self.assertFalse(page.next_button.isHidden())
        self.assertEqual(prepared[-1][:2], (0, "High"))
        # Change video 1's quality: it is re-resolved at that quality.
        page._quality_chosen("Low")
        self.assertEqual(prepared[-1][:2], (0, "Low"))
        self.assertEqual(page.current_quality, "Low")
        self.assertEqual(window._preview_overrides, {"https://example.test/a": "Low"})
        # Next video opens at the queue-wide quality, wrapping around at the ends.
        page.cycle(1)
        self.assertEqual(page.current_index, 1)
        self.assertEqual(page.current_quality, "High")
        self.assertEqual(prepared[-1][:2], (1, "High"))
        page.cycle(-1)
        self.assertEqual(page.current_index, 0)
        self.assertEqual(page.current_quality, "High")
        page.cycle(-1)
        self.assertEqual(page.current_index, 2)
        # The earlier change is still remembered for the download.
        self.assertEqual(window._preview_overrides, {"https://example.test/a": "Low"})
        # Choosing the queue quality again removes the override.
        page.set_current_item(0)
        page._quality_chosen("Low")
        page._quality_chosen("High")
        self.assertEqual(window._preview_overrides, {})

    def test_preview_download_confirms_changed_quality_then_starts_from_home(self) -> None:
        window, _prepared = self._preview_window(
            ["https://example.test/a", "https://example.test/b"]
        )
        started: list[bool] = []
        window.start_download = lambda: started.append(True)  # type: ignore[method-assign]
        page = window.preview_page
        page._quality_chosen("Lowest")
        self.assertEqual(window._current_page_id, "preview")
        asked: list[str] = []

        def decline(_parent, _title, text, *_args):
            asked.append(text)
            return QMessageBox.StandardButton.Cancel

        with patch.object(QMessageBox, "question", side_effect=decline):
            page.download_button.click()
        self.assertIn("Video 1: Lowest", asked[0])
        self.assertNotIn("Video 2", asked[0])
        self.assertEqual(started, [])
        self.assertEqual(window._current_page_id, "preview")

        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ):
            page.download_button.click()
        self.assertEqual(started, [True])
        self.assertEqual(window._current_page_id, "home")
        # The change survives for the download.
        self.assertEqual(window._preview_overrides, {"https://example.test/a": "Lowest"})

    def test_preview_download_without_changes_does_not_ask(self) -> None:
        window, _prepared = self._preview_window(["https://example.test/a"])
        started: list[bool] = []
        window.start_download = lambda: started.append(True)  # type: ignore[method-assign]
        with patch.object(QMessageBox, "question") as question:
            window.preview_page.download_button.click()
        question.assert_not_called()
        self.assertEqual(started, [True])
        self.assertEqual(window._current_page_id, "home")

    def test_preview_back_discards_quality_changes(self) -> None:
        window, _prepared = self._preview_window(["https://example.test/a"])
        window.preview_page._quality_chosen("Low")
        self.assertTrue(window._preview_overrides)
        window.preview_page.close_button.click()
        self.assertEqual(window._preview_overrides, {})
        self.assertEqual(window._current_page_id, "home")

    def test_preview_download_from_the_quality_step_confirms_the_step(self) -> None:
        self.settings.setValue("downloads/ask_quality", True)
        window = self.build_window(PREVIEW_UNLOCK_BIT)
        home = window.pages["home"]
        window._prepare_preview_item = lambda *a, **k: None  # type: ignore[method-assign]
        window._pending_queue_items = [
            QueueItem(url="https://example.test/a", title="First"),
            QueueItem(url="https://example.test/b", title="Second"),
        ]
        home.begin_download_quality_step("High")
        self.app.processEvents()
        confirmed: list[str] = []
        home.download_step_bar.quality_confirmed.connect(confirmed.append)
        window.preview_from_download_step("High")
        self.app.processEvents()
        self.assertEqual(window._current_page_id, "preview")
        self.assertEqual(window.preview_page.item_count, 2)
        window.preview_page.download_button.click()
        self.app.processEvents()
        self.assertEqual(window._current_page_id, "home")
        self.assertEqual(confirmed, ["High"])

    def test_launch_applies_preview_quality_changes_to_those_videos_only(self) -> None:
        window = self.build_window(PREVIEW_UNLOCK_BIT)
        window._pending_queue_items = [
            QueueItem(url="https://example.test/a", title="First"),
            QueueItem(url="https://example.test/b", title="Second"),
        ]
        window._pending_download_quality = "High"
        window._preview_overrides = {"https://example.test/a": "Lowest"}
        window._start_next_queue_item = lambda: None  # type: ignore[method-assign]
        window._launch_pending_queue(Path(self.temporary.name))
        run = window.queue_run
        self.assertEqual([item.quality for item in run.items], ["Lowest", ""])
        self.assertEqual(window._preview_overrides, {})


    def _snatch_result(self, count: int):
        from dataclasses import replace

        from ghostblood.source_resolver import ResolutionState, ResolvedSource, ResolverDiagnostic

        def descriptor(index: int) -> dict:
            return {
                "url": f"https://cdn.example.test/file{index}.mp4",
                "title": f"Clip {index}",
                "method": "direct-media",
                "protocol": "http",
                "request_headers": (("Referer", "https://page.example.test/"),),
                "has_audio": True,
                "has_video": True,
                "metadata": {},
            }

        descriptors = tuple(descriptor(i) for i in range(1, count + 1))

        def source(item: dict) -> ResolvedSource:
            return ResolvedSource(
                success=True,
                state=ResolutionState.DOWNLOADABLE,
                original_url="https://page.example.test/f/clip.mp4",
                resolved_url=item["url"],
                method="direct-media",
                profile_id="yt-dlp",
                profile_name="yt-dlp",
                protocol="http",
                media_title=item["title"],
                media_items=({"url": item["url"], "direct": True, "metadata": {}},),
                request_headers=item["request_headers"],
                has_audio=True,
                has_video=True,
                diagnostics=(ResolverDiagnostic("yt-dlp", ResolutionState.UNSUPPORTED, "Unsupported URL"),),
            )

        # Page discovery hands over every file as a complete source of its own.
        candidates = tuple(source(item) for item in descriptors)
        return replace(
            candidates[0],
            candidates=candidates if count > 1 else (),
            target_candidates=descriptors if count > 1 else (),
            requires_target_selection=count > 1,
        )

    def _snatch_window(self, count: int):
        window = self.build_window(0)  # Preview is not unlocked: this must still work.
        played: list[int] = []
        window._preview_resolved = lambda res, token=None: played.append(res.inputs[0].url)  # type: ignore[method-assign]
        window._inspect_next_download_source = lambda: None  # type: ignore[method-assign]
        window._inspection_urls = ["https://page.example.test/f/clip.mp4"]
        window._inspection_index = 0
        window._source_inspection_finished(
            "https://page.example.test/f/clip.mp4", self._snatch_result(count)
        )
        self.app.processEvents()
        return window, played

    PLAYER = "https://player.locked.test/embed/3"

    def _restricted_window(self, state: str = "authentication_required"):
        from dataclasses import replace

        window = self.build_window(0)
        played: list[str] = []
        window._preview_resolved = lambda res, token=None: played.append(res.inputs[0].url)  # type: ignore[method-assign]
        window._inspect_next_download_source = lambda: None  # type: ignore[method-assign]
        page_url = "https://page.example.test/f/clip.mp4"
        window._inspection_urls = [page_url]
        window._inspection_index = 0
        result = replace(
            self._snatch_result(2),
            restrictions=((state, "player.locked.test"),),
            restricted_players=((state, self.PLAYER),),
        )
        window._source_inspection_finished(page_url, result)
        self.app.processEvents()
        return window, played

    def _settle(self, rounds: int = 40) -> None:
        for _ in range(rounds):
            self.app.processEvents()
            QTest.qWait(20)

    def test_picker_offers_sign_in_only_for_a_player_a_sign_in_can_open(self) -> None:
        window, _played = self._restricted_window()
        label = window.preview_page.prompt_label
        self.assertIn('href="sign-in"', label.text())
        self.assertIn("1 additional player requires sign-in.", label.text())
        self.assertFalse(label.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        window._decline_snatch()
        drm_window, _played = self._restricted_window("drm_protected")
        drm_label = drm_window.preview_page.prompt_label
        self.assertIn("1 additional player is DRM protected.", drm_label.text())
        self.assertNotIn("href=", drm_label.text())

    def test_cancelling_a_player_sign_in_returns_to_the_same_picker(self) -> None:
        window, played = self._restricted_window()
        page = window.preview_page
        page.cycle(1)
        self.assertEqual(page.current_index, 1)
        with patch("ghostblood.download_controller.installed_cookie_browsers", return_value=["edge"]):
            page.snatch_sign_in_requested.emit()
            self._settle(30)
        home = window.pages["home"]
        self.assertEqual(window._current_page_id, "home")
        self.assertTrue(home.sign_in_active())
        self.assertEqual(window._signin_url, self.PLAYER)
        self.assertEqual(home.sign_in.heading.text(), "Sign in to player.locked.test")
        window._sign_in_cancelled()
        self._settle()
        self.assertEqual(window._current_page_id, "preview")
        self.assertEqual(page.item_count, 2)
        self.assertEqual(page.current_index, 1)
        self.assertEqual(played[-1], "https://cdn.example.test/file2.mp4")
        # The inspection that found these files is still waiting for the choice.
        self.assertEqual(window._inspection_urls, ["https://page.example.test/f/clip.mp4"])
        page.download_button.click()
        self.assertEqual(
            [item.resolved_url for item in window._inspection_items], ["https://cdn.example.test/file2.mp4"]
        )

    def _player_found(self, success: bool):
        from dataclasses import replace

        from ghostblood.source_resolver import ResolutionState, ResolvedSource

        if not success:
            return ResolvedSource(
                success=False, state=ResolutionState.AUTHENTICATION_REQUIRED,
                original_url="https://page.example.test/f/clip.mp4", error="still locked",
            )
        base = self._snatch_result(1)
        return replace(
            base,
            resolved_url="https://cdn.locked.test/v3.mp4",
            media_title="Locked video",
            media_items=({"url": "https://cdn.locked.test/v3.mp4", "direct": True, "metadata": {}},),
            selection_key="v3:lockedvideo",
        )

    def _sign_in_to_player(self, window, found):
        from PySide6.QtCore import QObject, QTimer, Signal

        from ghostblood.site_login import LoginResult, Outcome

        started: list[tuple[str, str]] = []

        class FakePlayerInspector(QObject):
            status_changed = Signal(str)
            finished_result = Signal(object)
            finished = Signal()

            def __init__(self, _store, page_url, player_url, _mode, parent=None, session_store=None):
                super().__init__(parent)
                started.append((page_url, player_url))

            def isRunning(self) -> bool:
                return False

            def cancel(self) -> None:
                pass

            def start(self) -> None:
                QTimer.singleShot(0, lambda: (self.finished_result.emit(found), self.finished.emit()))

        cookies = [
            {"name": "sid", "value": "PLAYER", "domain": ".locked.test", "path": "/", "expires": -1},
            {"name": "page", "value": "PAGE", "domain": "page.example.test", "path": "/", "expires": -1},
        ]
        with patch("ghostblood.download_controller.installed_cookie_browsers", return_value=["edge"]), \
                patch("ghostblood.download_controller.PlayerInspector", FakePlayerInspector):
            window.preview_page.snatch_sign_in_requested.emit()
            self._settle(30)
            window._sign_in_finished(LoginResult(Outcome.SIGNED_IN, cookies=cookies))
            self._settle()
        return started

    def test_signing_in_to_a_player_checks_only_that_player_and_adds_its_file(self) -> None:
        window, played = self._restricted_window()
        page = window.preview_page
        page.cycle(1)
        try:
            started = self._sign_in_to_player(window, self._player_found(True))
            self.assertEqual(started, [("https://page.example.test/f/clip.mp4", self.PLAYER)])
            store = window.site_session_store
            self.assertTrue(store.has_session_for(self.PLAYER))
            # The page's own site gets nothing from the player's sign-in.
            self.assertFalse(store.has_session_for("https://page.example.test/f/clip.mp4"))
            self.assertEqual(window._current_page_id, "preview")
            self.assertEqual(page.item_count, 3)
            self.assertEqual(page.current_index, 1)
            self.assertNotIn("sign-in", page.prompt_label.text())
            self.assertIn("3 videos available", page.prompt_label.text())
            page.all_button.click()
            page.download_button.click()
            self.assertEqual(
                [item.resolved_url for item in window._inspection_items],
                ["https://cdn.example.test/file1.mp4", "https://cdn.example.test/file2.mp4",
                 "https://cdn.locked.test/v3.mp4"],
            )
            # Download All takes each distinct file exactly once.
            self.assertEqual(len({item.resolved_url for item in window._inspection_items}), 3)
        finally:
            window.site_session_store.sign_out()

    def test_a_player_that_still_refuses_after_sign_in_says_so_in_the_picker(self) -> None:
        window, _played = self._restricted_window()
        try:
            self._sign_in_to_player(window, self._player_found(False))
            page = window.preview_page
            self.assertEqual(window._current_page_id, "preview")
            self.assertEqual(page.item_count, 2)
            self.assertIn("Signed in, but player.locked.test still would not give access.", page.prompt_label.text())
        finally:
            window.site_session_store.sign_out()

    def test_found_file_is_confirmed_in_preview_even_when_preview_is_locked(self) -> None:
        window, played = self._snatch_window(1)
        self.assertEqual(window._current_page_id, "preview")
        self.assertEqual(played, ["https://cdn.example.test/file1.mp4"])
        page = window.preview_page
        self.assertFalse(page.download_button.isHidden())
        self.assertTrue(page.download_button.isEnabled())
        self.assertTrue(page.all_button.isHidden())
        page.download_button.click()
        self.assertEqual(window._current_page_id, "home")
        self.assertEqual(
            [item.resolved_url for item in window._inspection_items], ["https://cdn.example.test/file1.mp4"]
        )
        self.assertEqual(window._inspection_index, 1)

    def test_several_found_files_can_be_scrolled_and_one_downloaded(self) -> None:
        window, played = self._snatch_window(3)
        page = window.preview_page
        self.assertEqual(page.item_count, 3)
        self.assertFalse(page.all_button.isHidden())
        page.cycle(1)
        page.cycle(1)
        self.assertEqual(page.current_index, 2)
        self.assertEqual(played[-1], "https://cdn.example.test/file3.mp4")
        page.download_button.click()
        self.assertEqual(
            [item.resolved_url for item in window._inspection_items], ["https://cdn.example.test/file3.mp4"]
        )

    def test_download_all_toggle_takes_every_found_file(self) -> None:
        window, _played = self._snatch_window(3)
        page = window.preview_page
        page.all_button.click()
        self.assertTrue(page.download_all)
        self.assertEqual(page.download_button.text(), "Download all")
        page.download_button.click()
        self.assertEqual(
            [item.resolved_url for item in window._inspection_items],
            [f"https://cdn.example.test/file{i}.mp4" for i in (1, 2, 3)],
        )

    def test_declining_a_found_file_gives_its_own_message_and_downloads_nothing(self) -> None:
        window, _played = self._snatch_window(1)
        window.preview_page.close_button.click()
        self.app.processEvents()
        self.assertEqual(window._current_page_id, "home")
        self.assertEqual(window._inspection_items, [])
        self.assertIsNone(window._snatch)
        log = window.message_log_file.read_text(encoding="utf-8")
        self.assertIn("declined the file found", log)

    def test_recognised_sites_and_direct_urls_do_not_ask(self) -> None:
        from dataclasses import replace

        from ghostblood.download_controller import snatch_needs_confirmation

        result = self._snatch_result(1)
        self.assertTrue(snatch_needs_confirmation(result))
        self.assertFalse(snatch_needs_confirmation(replace(result, diagnostics=())))
        self.assertFalse(snatch_needs_confirmation(replace(result, method="gallery-dl")))
        self.assertFalse(snatch_needs_confirmation(replace(result, method="yt-dlp")))
        self.assertTrue(snatch_needs_confirmation(self._snatch_result(2)))

    def test_message_log_is_redacted_rotated_and_named_in_the_failure_dialog(self) -> None:
        window = self.build_window(0)
        window._append_message_log("fetch https://a.test/v.mp4?token=SECRET failed")
        text = window.message_log_file.read_text(encoding="utf-8")
        self.assertNotIn("SECRET", text)
        self.assertIn("https://a.test/v.mp4?<redacted>", text)
        window.message_log_file.write_text("x" * 1_100_000, encoding="utf-8")
        window._append_message_log("after rotation")
        self.assertTrue(window.message_log_file.with_name("message-log.1.txt").exists())
        self.assertIn("after rotation", window.message_log_file.read_text(encoding="utf-8"))
        shown: list[str] = []
        with patch.object(QMessageBox, "critical", side_effect=lambda _p, _t, text: shown.append(text)):
            window.active_request = object()  # type: ignore[assignment]
            from ghostblood.downloader import DownloadResult

            window._validated_download_result = lambda r: r  # type: ignore[method-assign]
            window._history_enabled = lambda: False  # type: ignore[method-assign]
            window._download_finished(DownloadResult(success=False, error="boom"))
        self.assertIn(str(window.message_log_file), shown[0])


    def test_future_features_reveal_as_lightweight_placeholders(self) -> None:
        mask = CONVERSION_UNLOCK_BIT | TRANSFER_UNLOCK_BIT | SEARCH_UNLOCK_BIT
        window = self.build_window(mask)
        home = window.pages["home"]
        self.assertEqual(home.available_modes(), ("download", "convert", "transfer", "search"))

        expected = {
            "convert": "Convert is not yet available.",
            "transfer": "Transfer is not yet available.",
            "search": "Search is not yet available.",
        }
        for mode, message in expected.items():
            self.assertTrue(home.mode_tabs[mode].isHidden())  # switching moved to the sigil rail
            home.set_mode(mode)
            self.app.processEvents()
            self.assertEqual(home.current_mode, mode)
            if mode == "transfer":
                self.assertFalse(home.transfer_panel.isHidden())
                self.assertTrue(home.future_label.isHidden())
            else:
                self.assertFalse(home.future_label.isHidden())
                self.assertEqual(home.future_label.text(), message)
                self.assertTrue(home.transfer_panel.isHidden())
            self.assertTrue(home.download_button.isHidden())
            self.assertTrue(home.url_bar.isHidden())

        home.set_mode("download")
        self.app.processEvents()
        self.assertTrue(home.future_label.isHidden())
        self.assertFalse(home.download_button.isHidden())

    def test_current_music_player_loads_and_reveals(self) -> None:
        window = self.build_window(MUSIC_UNLOCK_BIT)
        home = window.pages["home"]
        player = home.mini_music_player
        self.assertEqual(len(player.tracks), 13)
        self.assertTrue(all(path.suffix.lower() == ".mp3" for path in player.tracks))

        home.set_music_player_visible(False)
        self.assertTrue(player.isHidden())
        window.toggle_home_media_player()
        self.app.processEvents()
        self.assertFalse(player.isHidden())

    def test_preferences_uses_approved_three_section_asset_layout(self) -> None:
        window = self.build_window()
        window.show_page("preferences")
        self.app.processEvents()
        preferences = window.pages["preferences"]

        self.assertEqual(
            tuple(preferences.section_buttons),
            ("general", "downloads", "maintenance"),
        )
        self.assertEqual(preferences.active_section, "general")
        self.assertFalse(preferences.preferences_surface.isHidden())
        self.assertFalse(preferences.general_container.isHidden())
        self.assertTrue(preferences.history_container.isHidden())
        self.assertTrue(preferences.maintenance_container.isHidden())
        self.assertTrue(preferences.sidebar_title.isHidden())
        self.assertTrue(preferences.section_title.isHidden())

        expected_titles = (
            "Background Motion",
            "Default Download Folder",
            "Download Quality",
            "Audio Format",
            "Accelerate Compatible Downloads",
            "Simultaneous Downloads",
            "Start in Minimized Mode",
            "Update on Startup",
            "Validate Downloads",
            "Stricter Task Coordination (Experimental)",
        )
        self.assertEqual(
            tuple(row.title.property("fullText") or row.title.text() for row in preferences.general_rows),
            expected_titles,
        )
        for row in preferences.general_rows:
            self.assertTrue(row.icon.isHidden())
            self.assertTrue(row.description.isHidden())
        # No section headings, no preview options.
        for retired in (
            "display_heading", "download_options_heading", "system_heading",
            "preview_behavior_panel", "preview_playback_panel", "allow_preview_toggle",
            "continue_preview_toggle", "stop_preview_toggle", "resume_preview_toggle",
            "confirm_quality",
        ):
            self.assertFalse(hasattr(preferences, retired), retired)

        # Update on Startup works and is on by default.
        self.assertTrue(preferences.check_updates_toggle.isChecked())
        self.assertTrue(preferences.check_updates_toggle.isEnabled())
        self.assertTrue(self.settings.value("updates/auto_check", False, type=bool))
        # Plan 4.7: the stricter coordination switch is off by default.
        self.assertFalse(preferences.strict_coordination_toggle.isChecked())

        self.assertTrue(preferences.folder_behavior.toggle.isHidden())
        self.assertFalse(preferences.default_folder_button.isHidden())
        # One Download Quality dropdown replaces the switch and its fallback.
        self.assertTrue(preferences.quality_behavior.toggle.isHidden())
        self.assertFalse(preferences.default_quality_combo.isHidden())
        self.assertEqual(
            [preferences.default_quality_combo.itemText(i) for i in range(preferences.default_quality_combo.count())],
            ["Ask every time", "Highest", "High", "Medium", "Low", "Lowest"],
        )
        self.assertEqual(preferences.default_quality_combo.currentText(), "Ask every time")
        preferences.default_quality_combo.setCurrentText("High")
        self.assertEqual(self.settings.value("downloads/default_quality"), "High")
        self.assertFalse(self.settings.value("downloads/ask_quality", True, type=bool))
        preferences.default_quality_combo.setCurrentText("Ask every time")
        self.assertTrue(self.settings.value("downloads/ask_quality", False, type=bool))
        self.assertEqual(self.settings.value("downloads/default_quality"), "High")

        # Rows never overlap, and every row sits inside the General content.
        rows = list(preferences.general_rows)
        geometries = sorted((row.geometry() for row in rows), key=lambda rect: rect.top())
        for upper, lower in zip(geometries, geometries[1:]):
            self.assertLessEqual(upper.bottom(), lower.top())
        for rect in geometries:
            self.assertLessEqual(rect.bottom(), preferences.general_container.height())
        # The side menu is not inside the scrolling content.
        self.assertIs(preferences.preferences_surface.parent(), preferences)
        self.assertIs(preferences.general_container.parent(), preferences.content)
        self.assertIs(preferences.restore_defaults_button.parent(), preferences.preferences_surface)

        preferences.show_section("downloads")
        self.app.processEvents()
        self.assertEqual(preferences.active_section, "downloads")
        self.assertFalse(preferences.history_container.isHidden())
        self.assertFalse(preferences.restore_defaults_button.isHidden())
        self.assertTrue(hasattr(preferences, "history_filter_buttons"))
        self.assertTrue(hasattr(preferences, "quick_redownload_input"))

        preferences.show_section("behavior")
        self.app.processEvents()
        self.assertEqual(preferences.active_section, "general")
        self.assertFalse(preferences.acceleration_behavior.isHidden())

        preferences.show_section("maintenance")
        self.app.processEvents()
        self.assertFalse(preferences.maintenance_container.isHidden())
        self.assertFalse(preferences.history_maintenance.isHidden())
        self.assertFalse(preferences.cache_maintenance.isHidden())

        for widget in (
            preferences.default_folder_button,
            preferences.folder_behavior.label,
            preferences.background_motion_label,
            preferences.guide_intro,
            preferences.current_release_copy,
            window.navigation_panel.preferences_button,
        ):
            self.assertEqual(
                widget.font().capitalization(),
                QFont.Capitalization.SmallCaps,
            )

    def test_preferences_toggle_hit_area_disabled_state_and_bottom_layout(self) -> None:
        window = self.build_window()
        window.show_page("preferences")
        self.app.processEvents()
        preferences = window.pages["preferences"]

        toggle = preferences.background_motion_toggle
        self.assertTrue(toggle.isChecked())
        QTest.mouseClick(
            toggle,
            Qt.MouseButton.LeftButton,
            pos=QPoint(max(1, toggle.width() - 8), toggle.height() // 2),
        )
        self.app.processEvents()
        self.assertFalse(toggle.isChecked())

        updates = preferences.check_updates_toggle
        self.assertTrue(updates.isEnabled())
        self.assertTrue(updates.isChecked())
        QTest.mouseClick(
            updates,
            Qt.MouseButton.LeftButton,
            pos=QPoint(updates.width() // 2, updates.height() // 2),
        )
        self.app.processEvents()
        self.assertFalse(updates.isChecked())
        self.assertFalse(self.settings.value("updates/auto_check", True, type=bool))

        preferences.show_section("downloads")
        self.app.processEvents()
        self.assertGreaterEqual(
            preferences.history_container.height(),
            preferences.custom_redownload_url_button.geometry().bottom() + 1,
        )
        self.assertFalse(preferences.restore_defaults_button.isHidden())

        preferences.show_section("info")
        preferences.show_guide_info_panel("whats_new")
        self.app.processEvents()
        self.assertFalse(hasattr(preferences, "interface_release_title"))
        self.assertFalse(hasattr(preferences, "release_divider_one"))
        self.assertGreaterEqual(preferences.current_release_copy.height(), 120)

    def test_background_motion_defaults_on_and_persists_from_preferences(self) -> None:
        window = self.build_window()
        window.show_page("preferences")
        self.app.processEvents()
        preferences = window.pages["preferences"]

        self.assertTrue(window.body.motion_enabled())
        self.assertTrue(preferences.background_motion_toggle.isChecked())
        self.assertTrue(window.body._motion_timer.isActive())
        self.assertTrue(preferences.preferences_surface.motion_enabled())
        self.assertTrue(preferences.preferences_surface._motion_timer.isActive())

        preferences.background_motion_toggle.setChecked(False)
        self.app.processEvents()
        self.assertFalse(window.body.motion_enabled())
        self.assertFalse(window.body._motion_timer.isActive())
        self.assertFalse(preferences.preferences_surface.motion_enabled())
        self.assertFalse(preferences.preferences_surface._motion_timer.isActive())
        self.assertFalse(
            self.settings.value("appearance/background_motion", True, type=bool)
        )

        preferences.background_motion_toggle.setChecked(True)
        self.app.processEvents()
        self.assertTrue(window.body.motion_enabled())
        self.assertTrue(window.body._motion_timer.isActive())
        self.assertTrue(preferences.preferences_surface.motion_enabled())
        self.assertTrue(preferences.preferences_surface._motion_timer.isActive())
        self.assertTrue(
            self.settings.value("appearance/background_motion", False, type=bool)
        )

        window.body._motion_timer.stop()
        self.assertFalse(window.body._motion_timer.isActive())
        window.set_background_motion(True)
        self.app.processEvents()
        self.assertTrue(window.body._motion_timer.isActive())
        self.assertGreater(window.body._motion_elapsed, 0.0)



    def test_preferences_apply_immediately_and_restore_defaults(self) -> None:
        window = self.build_window()
        window.show_page("preferences")
        self.app.processEvents()
        preferences = window.pages["preferences"]

        preferences.background_motion_toggle.setChecked(False)
        preferences.start_minimized_toggle.setChecked(True)
        preferences.acceleration_combo.setCurrentText("Off")
        preferences.audio_format_combo.setCurrentIndex(preferences.audio_format_combo.findData("mp3"))
        self.app.processEvents()
        self.assertFalse(window.body.motion_enabled())
        self.assertTrue(self.settings.value("startup/start_minimized", False, type=bool))
        self.assertEqual(self.settings.value("downloads/acceleration_level"), "Off")
        self.assertEqual(self.settings.value("downloads/audio_format"), "mp3")

        window.show_home()
        self.app.processEvents()
        self.assertFalse(window.body.motion_enabled())
        self.assertTrue(self.settings.value("startup/start_minimized", False, type=bool))

        window.show_page("preferences")
        self.app.processEvents()
        preferences.restore_defaults_button.click()
        self.app.processEvents()
        self.assertTrue(preferences.background_motion_toggle.isChecked())
        self.assertFalse(preferences.start_minimized_toggle.isChecked())
        self.assertEqual(preferences.acceleration_combo.currentText(), "Balanced")
        self.assertEqual(preferences.audio_format_combo.currentData(), "original")
        self.assertEqual(self.settings.value("downloads/acceleration_level"), "Balanced")
        self.assertEqual(self.settings.value("downloads/audio_format"), "original")
        self.assertEqual(preferences.default_quality_combo.currentText(), "Ask every time")
        self.assertTrue(preferences.check_updates_toggle.isChecked())
        self.assertTrue(preferences.check_updates_toggle.isEnabled())

    def test_completed_download_validation_respects_preference(self) -> None:
        window = self.build_window()
        valid_file = Path(self.temporary.name) / "valid-media.bin"
        valid_file.write_bytes(b"media")
        valid = window._validated_download_result(
            DownloadResult(success=True, output_verified=True, output_path=str(valid_file))
        )
        self.assertTrue(valid.success)

        empty_file = Path(self.temporary.name) / "empty-media.bin"
        empty_file.touch()
        rejected = window._validated_download_result(
            DownloadResult(success=True, output_verified=True, output_path=str(empty_file))
        )
        self.assertFalse(rejected.success)
        self.assertIn("missing or empty", rejected.error)

        self.settings.setValue("downloads/validate_completed", False)
        bypassed = window._validated_download_result(
            DownloadResult(success=True, output_verified=True, output_path=str(empty_file))
        )
        self.assertTrue(bypassed.success)

    def test_known_source_mismatch_stops_before_setup(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        home.video_radio.setChecked(True)
        with patch.object(home, "finish_progress_notice") as notice, patch.object(window, "_download_quality_selected") as setup:
            window._begin_queue_setup([{"url": "https://test.example/audio", "has_audio": True, "has_video": False}], "Queue")
        setup.assert_not_called()
        notice.assert_called_once_with("Video signature absent.")
        self.assertFalse(window._pending_queue_items)

    def test_pass24_legacy_location_setting_cannot_bypass_location_state(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        window._pending_queue_items = [
            QueueItem(
                url="https://test.example/media",
                title="Track",
                artist_name="Known Artist",
            )
        ]
        for legacy_value in (False, True):
            self.settings.setValue("downloads/ask_each_time", legacy_value)
            with patch.object(home, "begin_download_location_step") as location, \
                 patch.object(window, "_complete_inline_download_setup") as complete, \
                 patch.object(window, "_ensure_download_destination") as ensure:
                window._download_quality_selected("Highest")
            location.assert_called_once()
            complete.assert_not_called()
            ensure.assert_not_called()
            args, kwargs = location.call_args
            self.assertFalse(kwargs)
            plan = args[0]
            self.assertIsInstance(plan, DownloadLocationPlan)
            self.assertEqual(plan.destination_directory, Path.home() / "Downloads")
            self.assertEqual(plan.detected_artist, "Known Artist")
            self.assertEqual(plan.artist_name, "Known Artist")
            self.assertEqual(plan.original_filename, "Track")
            self.assertEqual(plan.filename, "Track")
            self.assertTrue(plan.filename_editable)

    def test_queued_items_get_their_own_location_plan_and_name(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        window._pending_download_mode = "video"
        window._pending_queue_items = [
            QueueItem(url="https://test.example/a", title="A"),
            QueueItem(url="https://test.example/b", title="B"),
        ]
        with patch.object(home, "begin_download_location_step") as location:
            window._download_quality_selected("High")
        plans = location.call_args[0][0]
        self.assertEqual([p.original_filename for p in plans], ["A", "B"])
        base = Path(self.temporary.name)
        chosen = [
            plans[0].with_destination(base / "x").with_metadata(
                artist_name="", filename="Renamed A"
            ),
            plans[1].with_destination(base / "y"),
        ]
        with patch.object(window, "_complete_inline_download_setup") as complete:
            window._download_location_selected(chosen)
        complete.assert_called_once()
        first, second = window._pending_queue_items
        self.assertEqual(first.destination, str(base / "x"))
        self.assertEqual(second.destination, str(base / "y"))
        self.assertEqual(first.filename_override, "Renamed A")
        self.assertEqual(second.filename_override, "")

    def test_unknown_source_requires_inline_continue(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        home.video_radio.setChecked(True)
        entry = {"url": "https://test.example/media", "has_audio": None, "has_video": None}
        prompts = []
        with patch.object(home, "request_progress_confirmation", side_effect=lambda message, callback: prompts.append((message, callback))), patch.object(window, "_continue_queue_setup") as setup:
            window._begin_queue_setup([entry], "Queue")
            self.assertEqual(prompts[0][0], "Target found, type unknown.")
            setup.assert_not_called()
            prompts[0][1]()
            setup.assert_called_once()

    def test_confirmed_silent_video_requires_inline_continue(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        home.video_radio.setChecked(True)
        prompts = []
        with patch.object(home, "request_progress_confirmation", side_effect=lambda message, callback: prompts.append((message, callback))):
            window._begin_queue_setup([{"url": "https://test.example/silent", "has_audio": False, "has_video": True}], "Queue")
        self.assertEqual(prompts[0][0], "Audio signature absent.")

    def test_inline_capability_confirmation_uses_progress_message_and_download_button(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        decisions = []

        home.request_progress_confirmation(
            "Target found, type unknown.", lambda: decisions.append(True)
        )
        self.app.processEvents()
        self.assertTrue(home._progress_visible)
        self.assertEqual(home.progress_status.text(), "Target found, type unknown.")
        self.assertEqual(home.download_button.text(), "Continue")
        self.assertTrue(home.download_button.isEnabled())
        self.assertTrue(home.download_button.property("boldActionText"))
        self.assertTrue(home.url_bar.isVisible())
        self.assertTrue(window.app_confirmation.isHidden())

        home.download_button.click()
        self.app.processEvents()
        self.assertEqual(decisions, [True])

    def test_target_not_found_holds_until_cancel(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        acknowledgements = []

        home.request_progress_acknowledgement(
            "Target not found.", lambda: acknowledgements.append(True)
        )
        self.app.processEvents()
        self.assertTrue(home._progress_visible)
        self.assertEqual(home.progress_status.text(), "Target not found.")
        self.assertEqual(home.download_button.text(), "Cancel")
        self.assertTrue(home.download_button.isEnabled())
        self.assertTrue(home.url_bar.isVisible())
        self.assertTrue(home.download_button.property("cancel"))
        self.assertTrue(home.audio_radio.isVisible())
        self.assertFalse(home.video_radio.isVisible())

        home.download_button.click()
        self.app.processEvents()
        self.assertEqual(acknowledgements, [True])

    def test_source_planning_failure_uses_target_not_found_not_popup(self) -> None:
        from ghostblood.source_resolver import ResolvedSource, ResolutionState
        window = self.build_window()
        home = window.pages["home"]
        source = ResolvedSource(
            True, ResolutionState.DOWNLOADABLE, "https://opaque.test/collection",
            method="gallery-dl", profile_id="gallery-dl", profile_name="gallery-dl",
            is_grouped=True,
            media_items=(
                {"url": "https://opaque.test/collection", "handler_backed": True},
                {"url": "https://opaque.test/collection", "handler_backed": True},
            ),
        )
        prompts = []
        with patch.object(home, "request_progress_acknowledgement", side_effect=lambda message, callback: prompts.append((message, callback))), \
             patch("ghostblood.download_controller.QMessageBox.information") as information, \
             patch("ghostblood.download_controller.QMessageBox.critical") as critical:
            window._source_inspection_finished(source.original_url, source)
        self.assertEqual(prompts[0][0], "Target not found.")
        information.assert_not_called()
        critical.assert_not_called()

    def test_prepared_queue_preserves_capability_and_resolution_context(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        entry = {"url": "https://test.example/audio", "resolver_profile_id": "gallery-dl",
                 "resolved_url": "https://cdn.example/audio", "has_audio": True, "has_video": False,
                 "request_headers": (("Referer", "https://test.example"),),
                 "media_items": ({"has_audio": True, "has_video": False},)}
        home.set_download_queue([entry["url"]], "Queue", "gallery-dl", [entry])
        cached = home.queue_entries()[0]
        for key, value in entry.items():
            self.assertEqual(cached[key], value)

    def test_redownload_mismatch_never_launches_worker(self) -> None:
        from ghostblood.downloader import DownloadRequest
        from ghostblood.source_resolver import ResolvedSource, ResolutionState
        window = self.build_window()
        request = DownloadRequest("https://test.example/audio", "video", "Highest", Path(self.temporary.name))
        window._pending_history_request = request
        result = ResolvedSource(True, ResolutionState.DOWNLOADABLE, request.url,
                                media_items=({"has_audio": True, "has_video": False},))
        home = window.pages["home"]
        with patch.object(home, "finish_progress_notice") as notice, patch.object(window, "_launch_download_worker") as launch:
            window._history_source_inspection_finished(request, result)
        launch.assert_not_called()
        notice.assert_called_once_with("Video signature absent.")

    def test_output_contract_cannot_be_disabled(self) -> None:
        window = self.build_window()
        self.settings.setValue("downloads/validate_completed", False)
        result = window._validated_download_result(DownloadResult(success=True))
        self.assertFalse(result.success)
        self.assertIn("not verified", result.error)

    def test_quality_step_centers_open_tab_and_restores_closed_function_bar(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        initial_card = home.download_card.geometry()
        path_geometry = home.url_bar.geometry()
        home.begin_download_quality_step("Highest")
        QTest.qWait(300)
        self.app.processEvents()
        self.assertEqual(home.download_card.geometry(), initial_card)
        self.assertIs(home.download_step_bar.parentWidget(), home.download_card)
        self.assertFalse(home.download_step_bar.isHidden())
        self.assertEqual(home.download_step_bar.geometry(), home.download_card.rect())
        self.assertTrue(home.url_bar.isHidden())
        self.assertEqual(home.download_step_bar.quality_combo.geometry(), path_geometry)
        home.download_step_bar._toggle_options()
        self.app.processEvents()
        options_tab = home.download_step_bar.quality_options_tab
        path_left = home.download_card.x() + path_geometry.x()
        self.assertFalse(options_tab.isHidden())
        self.assertGreater(home.download_card.y(), initial_card.y())
        self.assertEqual(options_tab.x(), path_left)
        self.assertEqual(options_tab.width(), path_geometry.width())
        self.assertEqual(options_tab.geometry().right(), path_left + path_geometry.width() - 1)
        self.assertLess(options_tab.y(), home.download_card.y())
        self.assertGreaterEqual(options_tab.geometry().bottom(), home.download_card.y())
        combined_center = (options_tab.y() + home.download_card.geometry().bottom() + 1) / 2.0
        self.assertLessEqual(abs(combined_center - home.height() / 2.0), 1.0)
        home.download_step_bar.collapse_options()
        self.app.processEvents()
        self.assertEqual(home.download_card.geometry(), initial_card)
        self.assertEqual(home.progress_status.text(), "Choose download quality")
        self.assertFalse(home.progress_status.isHidden())
        self.assertFalse(home.audio_radio.isHidden())
        self.assertEqual(home.audio_radio.text(), "")
        self.assertTrue(home.video_radio.isHidden())
        self.assertTrue(home.download_button.isHidden())
        self.assertTrue(home.download_step_bar.quality_combo.isEnabled())
        self.assertTrue(home.download_step_bar.confirm_button.isEnabled())
        self.assertTrue(home.download_step_bar.cancel_button.isEnabled())
        self.assertFalse(home.download_card.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        home._sync_download_validation()
        self.app.processEvents()
        self.assertFalse(home.audio_radio.isHidden())
        self.assertTrue(home.video_radio.isHidden())

        home.finish_download_step()
        QTest.qWait(260)
        self.app.processEvents()
        self.assertEqual(home.download_card.geometry(), initial_card)
        self.assertTrue(home.download_step_bar.isHidden())
        self.assertFalse(home.url_bar.isHidden())
        self.assertFalse(home.audio_radio.isHidden())
        self.assertFalse(home.video_radio.isHidden())
        self.assertFalse(home.download_button.isHidden())

    def test_message_display_swaps_only_video_for_the_message(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        window.show()
        self.app.processEvents()
        self.assertFalse(home.audio_radio.isHidden())
        self.assertFalse(home.video_radio.isHidden())
        self.assertEqual(home.audio_radio.text(), "Audio")
        home.video_radio.setChecked(True)
        home.begin_progress("Downloading")
        self.app.processEvents()
        self.assertFalse(home.audio_radio.isHidden())
        self.assertEqual(home.audio_radio.text(), "")
        self.assertTrue(home.video_radio.isHidden())
        self.assertFalse(home.progress_status.isHidden())
        self.assertTrue(home.video_radio.isChecked())
        home.end_progress("Ready")
        self.app.processEvents()
        self.assertFalse(home.audio_radio.isHidden())
        self.assertEqual(home.audio_radio.text(), "Audio")
        self.assertFalse(home.video_radio.isHidden())
        self.assertTrue(home.progress_status.isHidden())
        self.assertTrue(home.video_radio.isChecked())

    def _focus_name(self, window) -> str:
        home = window.pages["home"]
        focus = self.app.focusWidget()
        names = {
            "path-bar": home.url_bar,
            "audio": home.audio_radio,
            "video": home.video_radio,
            "download": home.download_button,
            "menu": window.title_bar.menu_button,
        }
        for name, widget in names.items():
            if focus is widget or (widget is not None and widget.isAncestorOf(focus)):
                return name
        return ""

    def test_setup_notice_offers_retry_or_continue_without_blocking_home(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import patch

        window = self.build_window()
        failure = SimpleNamespace(component="ffmpeg", label="FFmpeg and FFprobe", message="offline", core=False)
        result = SimpleNamespace(
            failures=(failure,),
            core_ready=True,
            ready_handlers=("yt-dlp",),
            notice=lambda: "Downloads are ready. Not installed: FFmpeg and FFprobe.",
        )
        window.offer_setup_retry(result)
        self.app.processEvents()
        self.assertEqual(window._profile_update_phase, "setup-offer")
        self.assertEqual(window._setup_missing, ("ffmpeg",))

        # Continue dismisses it and leaves Home usable.
        window._profile_update_action_selected("cancel")
        self.assertEqual(window._profile_update_phase, "setup-offer")  # reset runs after the hide animation

        # Retry starts only the missing components.
        window._reset_profile_update_flow()
        window._profile_update_phase = "setup-offer"
        with patch("ghostblood.window.SetupRetryWorker") as worker_cls:
            window._profile_update_action_selected("confirm")
        self.assertEqual(worker_cls.call_args.args[2], ("ffmpeg",))
        self.assertEqual(window._profile_update_phase, "setup-installing")

    def test_queue_bar_replaces_music_slot_and_lists_queue(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        self.assertFalse(home.queue_bar.isVisible())
        for url in ("https://example.com/a", "https://example.org/b", "https://example.net/c"):
            home.url_bar.setText(url)
            home.add_download_url()
        self.app.processEvents()
        self.assertTrue(home.queue_bar.isVisible())
        self.assertFalse(home.mini_music_player.isVisible())
        self.assertIn("3 of 3", home.queue_bar.track_marquee.text)
        self.assertIn("example.net/c", home.queue_bar.track_marquee.text)

        # Duplicate adds do not change the queue.
        home.url_bar.setText("https://example.com/a")
        home.add_download_url()
        self.assertEqual(len(home._queued_source_urls), 3)
        home.end_progress("Ready")
        home.url_bar.clear()
        self.app.processEvents()

        # Previous/Next browse; the title removes the shown waiting item.
        home.queue_bar.previous_button.click()
        self.assertIn("2 of 3", home.queue_bar.track_marquee.text)
        home.queue_bar.title_button.click()
        self.assertEqual(
            home._queued_source_urls, ["https://example.com/a", "https://example.net/c"]
        )

        # Nothing is removable while a run is in progress.
        home.begin_progress("Downloading")
        self.app.processEvents()
        self.assertFalse(home.queue_bar.title_button.isEnabled())
        home.end_progress("Ready")

        # After a partial run only unfinished items stay, with their status.
        home.keep_unfinished_sources([("https://example.net/c", "failed")])
        self.assertEqual(home._queued_source_urls, ["https://example.net/c"])
        self.assertIn("Failed", home.queue_bar.track_marquee.text)
        home.clear_download_urls()
        self.app.processEvents()
        self.assertFalse(home.queue_bar.isVisible())

    def test_tab_cycle_has_a_none_stop_at_the_end(self) -> None:
        window = self.build_window()
        window.activateWindow()
        window.focus_home_start()
        self.app.processEvents()
        steps = window._tab_focus_steps()
        self.assertIsNone(QApplication.focusWidget())
        for _ in range(len(steps)):
            window._advance_tab_focus_cycle()
        self.assertEqual(self._focus_name(window), "menu")
        window._advance_tab_focus_cycle()
        self.assertIsNone(QApplication.focusWidget())
        window._advance_tab_focus_cycle()
        self.assertEqual(self._focus_name(window), "path-bar")
        window._advance_tab_focus_cycle(backward=True)
        self.assertIsNone(QApplication.focusWidget())
        window._advance_tab_focus_cycle(backward=True)
        self.assertEqual(self._focus_name(window), "menu")

    def test_title_control_focus_is_colour_only(self) -> None:
        window = self.build_window()
        button = window.title_bar.menu_button
        source = (PROJECT_ROOT / "ghostblood" / "chrome.py").read_text(encoding="utf-8")
        self.assertNotIn("drawRoundedRect(\n                self.rect().adjusted(inset", source)
        button.setFocus(Qt.FocusReason.TabFocusReason)
        self.app.processEvents()
        focused = button.icon_color().name()
        button.clearFocus()
        self.assertNotEqual(focused, button.icon_color().name())
        self.assertNotEqual(focused, "#6f211f")

    def test_launch_escape_warning_replaces_flavor_text_then_returns(self) -> None:
        window = self.build_window()
        window.prepare_launch_overlay()
        launch = LaunchScreen(self.paths.packaged_data, 1.0, host_window=window)
        launch.sync_to_host()
        launch.show()
        self.app.processEvents()
        window.launch_screen = launch
        window._quit_on_second_escape()
        button = launch.launch_button
        self.assertEqual(button._current_phrase(), "Press Esc again to quit")
        button.clear_notice()
        self.assertIn(button._current_phrase(), button._FLAVORS)

        # Tab on the launch screen: close icon, then none, then the close icon again.
        launch.advance_tab()
        self.assertIs(QApplication.focusWidget(), launch.launch_bar.title_bar.close_button)
        launch.advance_tab()
        # "None": no control is selected; the launch screen keeps the keyboard.
        self.assertIn(QApplication.focusWidget(), (None, launch))
        launch.advance_tab()
        self.assertIs(QApplication.focusWidget(), launch.launch_bar.title_bar.close_button)
        launch.close()

    def test_tab_cycle_is_ordered_contextual_and_reversible(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        window.activateWindow()
        home.url_bar.setText("https://example.com/watch")
        self.app.processEvents()

        window.focus_home_start()
        self.app.processEvents()
        self.assertEqual(self._focus_name(window), "")
        window._advance_tab_focus_cycle()
        self.app.processEvents()
        self.assertEqual(self._focus_name(window), "path-bar")
        steps = [name for name, _w in window._tab_focus_steps()]
        # No mini player is unlocked, so it is not a stop.
        self.assertEqual(steps, ["path-bar", "media-choice", "primary-action", "navigation"])

        seen = []
        for _ in range(4):
            window._advance_tab_focus_cycle()
            self.app.processEvents()
            seen.append(self._focus_name(window))
        self.assertEqual(seen, ["audio", "download", "menu", ""])
        self.assertFalse(window.navigation_panel._open)

        window._advance_tab_focus_cycle(backward=True)
        self.app.processEvents()
        self.assertEqual(self._focus_name(window), "menu")
        window._advance_tab_focus_cycle(backward=True)
        self.app.processEvents()
        self.assertEqual(self._focus_name(window), "download")

    def test_navigation_only_highlights_until_enter(self) -> None:
        window = self.build_window()
        window.activateWindow()
        window.title_bar.menu_button.setFocus()
        self.app.processEvents()
        self.assertFalse(window.navigation_panel._open)
        QTest.keyClick(window.title_bar.menu_button, Qt.Key.Key_Return)
        QTest.qWait(260)
        self.app.processEvents()
        self.assertTrue(window.navigation_panel._open)
        self.assertTrue(window._focus_in_navigation_panel())
        # Escape backs out of the open menu onto its button instead of quitting.
        window.navigation_panel.close_panel()

    def test_other_pages_keep_normal_focus_order(self) -> None:
        window = self.build_window()
        window.show_page("preferences")
        self.app.processEvents()
        self.assertIsNone(window._tab_focus_steps())

    def test_preview_is_core_without_any_unlock(self) -> None:
        window = self.build_window(unlock_mask=0)
        home = window.pages["home"]
        self.assertTrue(window.preview_unlocked())
        self.assertTrue(window.preview_enabled())
        home._show_download_step("High")
        QTest.qWait(300)
        self.app.processEvents()
        self.assertTrue(home.download_step_bar.preview_available())
        self.assertIn("preview", [name for name, _w in window._tab_focus_steps()])

    def test_location_step_names_and_places_each_queued_item(self) -> None:
        window = self.build_window()
        bar = window.pages["home"].folder_picker.location_bar \
            if hasattr(window.pages["home"].folder_picker, "location_bar") \
            else window.pages["home"].folder_picker
        base = Path(self.temporary.name)
        plans = [
            DownloadLocationPlan(
                source_url=f"https://example.test/{n}", media_mode="video",
                destination_directory=base / "one", item_count=1,
                original_filename=f"name{n}",
            )
            for n in range(3)
        ]
        bar.configure_items(plans)
        self.assertEqual((bar.item_count(), bar.item_index()), (3, 0))
        bar.filename_edit.setText("first")
        bar.item_next_button.click()
        self.assertEqual(bar.item_index(), 1)
        bar.filename_edit.setText("second")
        bar.item_prev_button.click()
        self.assertEqual(bar.filename_edit.text(), "first")
        emitted = []
        bar.item_next_button.click()
        bar._commit_item()
        self.assertEqual(
            [p.filename for p in bar._item_plans[:2]], ["first", "second"]
        )

    def test_queue_starts_only_after_every_item_is_confirmed(self) -> None:
        window = self.build_window()
        bar = window.pages["home"].folder_picker
        base = Path(self.temporary.name)
        plans = [
            DownloadLocationPlan(
                source_url=f"https://example.test/{n}", media_mode="video",
                destination_directory=base, item_count=1, original_filename=f"n{n}",
            )
            for n in range(3)
        ]
        bar.configure_items(plans)
        emitted = []
        bar.selection_confirmed.connect(emitted.append)
        self.assertEqual(bar.confirm_button.text(), "Next")
        bar.confirm_button.click()
        self.assertEqual((emitted, bar.item_index()), ([], 1))
        bar.confirm_button.click()
        self.assertEqual((emitted, bar.item_index()), ([], 2))
        self.assertEqual(bar.confirm_button.text(), "Confirm")
        bar.confirm_button.click()
        self.assertEqual(len(emitted), 1)
        self.assertEqual(len(emitted[0]), 3)

    def test_finished_queue_uses_the_completion_card_not_a_dialog(self) -> None:
        from ghostblood.download_queue import QueueRun

        window = self.build_window()
        home = window.pages["home"]
        base = Path(self.temporary.name)
        files = []
        items = []
        for n in range(2):
            f = base / f"q{n}.mp4"
            f.write_bytes(b"x")
            files.append(f)
            item = QueueItem(url=f"https://test.example/{n}", title=f"q{n}")
            item.output_path = str(f)
            item.status = "completed"
            items.append(item)
        window.queue_run = QueueRun(
            items=items, destination=base, name="q", quality="High", media_mode="video",
            counts={"completed": 2, "failed": 0, "cancelled": 0},
        )
        with patch("ghostblood.download_controller.QMessageBox") as box:
            window._finish_queue()
            QTest.qWait(600)
            self.app.processEvents()
        box.information.assert_not_called()
        self.assertTrue(home._completion_active)
        self.assertEqual(home.download_complete.heading.text(), "Downloads complete")
        self.assertEqual(home.download_complete.file_label.text(), "2 downloads")

    def test_artist_carries_over_between_queued_items_as_editable_text(self) -> None:
        window = self.build_window()
        bar = window.pages["home"].folder_picker
        base = Path(self.temporary.name)
        plans = [
            DownloadLocationPlan(
                source_url=f"https://example.test/{n}", media_mode="video",
                destination_directory=base, item_count=1, original_filename=f"n{n}",
                artist_name="Own Artist" if n == 2 else "",
            )
            for n in range(3)
        ]
        bar.configure_items(plans)
        bar.artist_edit.setText("Band")
        bar.item_next_button.click()
        self.assertEqual(bar.artist_edit.text(), "Band")
        bar.artist_edit.setText("Other")
        bar.item_next_button.click()
        self.assertEqual(bar.artist_edit.text(), "Own Artist")
        bar.item_prev_button.click()
        self.assertEqual(bar.artist_edit.text(), "Other")
        bar.item_prev_button.click()
        self.assertEqual(bar.artist_edit.text(), "Band")

    def test_completion_card_is_plain_and_hides_the_queue_bar(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        home._queued_source_urls = ["https://a.example/x", "https://b.example/y"]
        home._queue_changed()
        f = Path(self.temporary.name) / "done2.mp4"
        f.write_bytes(b"x")
        home.show_download_complete(f)
        QTest.qWait(700)
        self.app.processEvents()
        self.assertTrue(home.queue_bar.isHidden())
        self.assertEqual(home.download_complete._body_left(), 0)
        self.assertEqual(home.download_complete.width(), home.download_card.width())
        self.assertEqual(home.download_complete.x(), home.download_card.x())

    def test_completion_buttons_shrink_to_fit_a_narrow_card(self) -> None:
        # Georgia on Windows is wider than the Linux fallback font; a narrow
        # card reproduces the same overflow on any platform.
        window = self.build_window()
        home = window.pages["home"]
        f = Path(self.temporary.name) / "narrow.mp4"
        f.write_bytes(b"x")
        home.show_download_complete(f)
        QTest.qWait(700)
        self.app.processEvents()
        panel = home.download_complete
        panel.resize(300, panel.height())
        panel.apply_scale(home._scale_factor)
        for available in (False, True):
            panel.set_send_available(available)
            panel.apply_scale(home._scale_factor)
            buttons = [panel.internal_button, panel.folder_button, panel.close_button]
            if available:
                buttons.append(panel.send_button)
            for button in buttons:
                self.assertGreaterEqual(button.geometry().left(), panel._body_left())
                self.assertLessEqual(button.geometry().right(), panel.width())

    def test_completion_panel_matches_function_bar_width(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        f = Path(self.temporary.name) / "done.mp4"
        f.write_bytes(b"x")
        home.show_download_complete(f)
        QTest.qWait(700)
        self.app.processEvents()
        panel = home.download_complete
        scale = home._scale_factor
        body = panel.width() - panel._body_left()
        self.assertAlmostEqual(body, home.download_card.width(), delta=2)
        self.assertFalse(panel.external_button.isVisible())
        self.assertEqual(
            [panel.internal_button.text(), panel.folder_button.text(), panel.close_button.text()],
            ["Open in Reliquary", "Open Folder", "Close"],
        )
        for button in (panel.internal_button, panel.folder_button, panel.close_button):
            self.assertLessEqual(button.geometry().right(), panel.width())
        panel.close_button.click()
        QTest.qWait(600)
        self.assertFalse(home._completion_active)

    def test_home_starts_with_nothing_focused(self) -> None:
        window = self.build_window()
        window.show_page("home")
        window.focus_home_start()
        self.app.processEvents()
        self.assertEqual(window._tab_focus_step, "")

    def test_preview_is_an_optional_step_of_the_quality_prompt(self) -> None:
        window = self.build_window(unlock_mask=PREVIEW_UNLOCK_BIT)
        home = window.pages["home"]
        self.assertTrue(window.preview_unlocked())
        self.assertTrue(window.preview_enabled())
        self.assertFalse(home.download_step_bar.isVisible())
        home._show_download_step("High")
        QTest.qWait(300)
        self.app.processEvents()
        bar = home.download_step_bar
        self.assertTrue(bar.preview_available())
        steps = [name for name, _w in window._tab_focus_steps()]
        self.assertEqual(steps, ["quality", "preview", "cancel", "confirm", "navigation"])
        asked = []
        home.download_step_preview_requested.connect(asked.append)
        bar.preview_button.click()
        self.assertEqual(asked, ["High"])
        # The step hands off to the Preview page; closing it returns to the step.
        self.assertEqual(window._current_page_id, "preview")
        window._close_preview_page()
        self.app.processEvents()
        self.assertEqual(window._current_page_id, "home")
        self.assertEqual(home._download_step_mode, "quality")

        # Preview can no longer be switched off: an old saved "off" is ignored.
        self.settings.setValue("preview/enabled", "false")
        window._sync_preview_availability()
        self.app.processEvents()
        self.assertTrue(bar.preview_available())

    def test_url_attempt_history_navigates_only_submitted_urls(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        home.url_bar.setText("https://typed.example/not-submitted")
        self.app.processEvents()
        self.assertEqual(home._attempted_url_history, [])
        home._record_attempted_urls([
            "https://one.example/media",
            "https://two.example/media",
        ])
        home.url_bar.clear()
        self.app.processEvents()
        self.assertTrue(home.url_history_up_button.isEnabled())
        self.assertFalse(home.url_history_down_button.isEnabled())
        home._url_history_previous()
        self.assertEqual(home.url_bar.text(), "https://two.example/media")
        self.assertTrue(home.url_history_down_button.isEnabled())
        home._url_history_previous()
        self.assertEqual(home.url_bar.text(), "https://one.example/media")
        self.assertFalse(home.url_history_up_button.isEnabled())
        home._url_history_next()
        self.assertEqual(home.url_bar.text(), "https://two.example/media")
        home._url_history_next()
        self.assertEqual(home.url_bar.text(), "")
        self.assertFalse(home.url_history_down_button.isEnabled())

    def test_default_folder_preference_exposes_custom_folder_picker(self) -> None:
        window = self.build_window()
        window.show_page("preferences")
        self.app.processEvents()
        preferences = window.pages["preferences"]
        self.assertTrue(preferences.folder_behavior.toggle.isHidden())
        self.assertFalse(preferences.default_folder_button.isHidden())
        preferences.default_folder_button.click()
        QTest.qWait(340)
        self.app.processEvents()
        self.assertFalse(preferences.preference_folder_picker.isHidden())
        selected = Path(self.temporary.name) / "chosen-downloads"
        selected.mkdir()
        preferences._preference_folder_confirmed(str(selected))
        QTest.qWait(260)
        self.app.processEvents()
        self.assertEqual(
            str(self.settings.value("downloads/default_folder")),
            str(selected),
        )
        self.assertEqual(preferences.default_folder_button.text(), selected.name)
        self.assertTrue(preferences.preference_folder_picker.isHidden())

    def test_preferences_cache_status_and_safe_clear_action(self) -> None:
        window = self.build_window()
        preferences = window.pages["preferences"]
        cache_file = self.paths.temporary / "preview-fragment.tmp"
        cache_file.write_bytes(b"temporary-data")
        cache_dir = self.paths.app_data / "cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / "index.bin").write_bytes(b"cache")

        with patch("ghostblood.maintenance.tempfile.gettempdir", return_value=str(self.paths.app_data / "system-temp")):
            preferences.refresh_cache_status()
            self.assertTrue(preferences.cache_maintenance.button.isEnabled())
            self.assertIn("temporary", preferences.cache_maintenance.description.text().lower())
            with (
                patch("ghostblood.window.QMessageBox.question", return_value=QMessageBox.StandardButton.Yes),
                patch("ghostblood.window.QMessageBox.information"),
                patch("ghostblood.window.QMessageBox.warning"),
            ):
                window.handle_history_action("clear_cache")

        self.assertFalse(cache_file.exists())
        self.assertFalse(cache_dir.exists())
        self.assertTrue(self.paths.temporary.is_dir())
        with patch("ghostblood.maintenance.tempfile.gettempdir", return_value=str(self.paths.app_data / "system-temp")):
            preferences.refresh_cache_status()
        self.assertFalse(preferences.cache_maintenance.button.isEnabled())

    def test_preferences_uses_navigation_home_and_internal_sidebar(self) -> None:
        window = self.build_window(MUSIC_UNLOCK_BIT)
        navigation = window.navigation_panel
        self.assertEqual(navigation.right_action_button.text(), "Media Player")

        window.show_page("preferences")
        self.app.processEvents()
        preferences = window.pages["preferences"]
        self.assertEqual(navigation.right_action_button.text(), "Home")
        self.assertFalse(navigation.right_action_button.isHidden())
        self.assertTrue(hasattr(preferences, "section_buttons"))
        self.assertEqual(set(preferences.section_buttons), {
            "general", "downloads", "maintenance"
        })
        self.assertTrue(preferences.section_buttons["general"].isChecked())

        preferences.section_buttons["downloads"].click()
        self.app.processEvents()
        self.assertEqual(preferences.active_section, "downloads")
        self.assertTrue(preferences.section_buttons["downloads"].isChecked())

        navigation.open_panel()
        QTest.qWait(220)
        self.app.processEvents()
        navigation.right_action_button.click()
        self.app.processEvents()
        self.assertEqual(window._current_page_id, "home")
        self.assertEqual(navigation.right_action_button.text(), "Media Player")
        minimum_text_width = (
            navigation.right_action_button.fontMetrics().horizontalAdvance("Media Player")
            + round(20 * window.scale_factor)
        )
        self.assertGreaterEqual(navigation.right_action_button.width(), minimum_text_width)

    def test_custom_folder_picker_selects_without_system_dialog(self) -> None:
        picker = FolderPickerExtender()
        self.addCleanup(picker.deleteLater)
        selected_values: list[str] = []
        picker.folder_confirmed.connect(selected_values.append)
        with tempfile.TemporaryDirectory() as temp_name:
            picker.configure(temp_name)
            picker.confirm_button.click()
            self.assertEqual(selected_values, [temp_name])
            self.assertEqual(picker.path_edit.text(), temp_name)

    def test_location_picker_is_function_bar_state_and_retracts(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        selected_values: list[DownloadLocationPlan] = []
        home.download_location_selected.connect(selected_values.append)
        with tempfile.TemporaryDirectory() as temp_name:
            plan = DownloadLocationPlan(
                source_url="https://test.example/media",
                media_mode="audio",
                destination_directory=Path(temp_name),
            )
            home.begin_download_location_step(plan)
            QTest.qWait(420)
            self.app.processEvents()
            self.assertFalse(home.folder_picker.isHidden())
            self.assertFalse(home.download_card.isHidden())
            self.assertIs(home.folder_picker.parentWidget(), home.download_card)
            self.assertTrue(home.audio_radio.isHidden())
            self.assertEqual(home.folder_picker.selected_path(), temp_name)

            home.folder_picker.confirm_button.click()
            QTest.qWait(360)
            self.app.processEvents()
            self.assertTrue(home.folder_picker.isHidden())
            self.assertFalse(home.audio_radio.isHidden())
            self.assertEqual(len(selected_values), 1)
            self.assertEqual(selected_values[0].destination_directory, Path(temp_name))
            self.assertEqual(selected_values[0].artist_name, "")
            self.assertEqual(selected_values[0].filename, "")

    def test_unknown_artist_location_picker_collects_artist_and_filename(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        selected_values: list[DownloadLocationPlan] = []
        home.download_location_selected.connect(selected_values.append)
        with tempfile.TemporaryDirectory() as temp_name:
            plan = DownloadLocationPlan(
                source_url="https://test.example/media",
                media_mode="audio",
                destination_directory=Path(temp_name),
                resolved_title="Current title",
                original_filename="Current title",
                filename="Current title",
            )
            home.begin_download_location_step(plan)
            QTest.qWait(420)
            self.app.processEvents()
            self.assertFalse(home.folder_picker.artist_edit.isHidden())
            self.assertFalse(home.folder_picker.filename_edit.isHidden())
            home.folder_picker.artist_edit.setText("Named Artist")
            home.folder_picker.filename_edit.setText("Renamed File")
            self.assertEqual(
                home.folder_picker.current_plan().output_preview_path,
                Path(temp_name) / "Named Artist" / "Renamed File",
            )
            home.folder_picker.confirm_button.click()
            QTest.qWait(360)
            self.app.processEvents()
            self.assertEqual(len(selected_values), 1)
            self.assertEqual(selected_values[0].artist_name, "Named Artist")
            self.assertEqual(selected_values[0].filename, "Renamed File")
            self.assertEqual(
                selected_values[0].output_preview_path,
                Path(temp_name) / "Named Artist" / "Renamed File",
            )

    def test_internal_queue_and_progress_survive_without_old_home_display(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        urls = ["https://example.com/one", "https://example.com/two"]
        entries = [
            {"url": urls[0], "title": "One", "source_url": urls[0]},
            {"url": urls[1], "title": "Two", "source_url": urls[1]},
        ]
        home.url_bar.setText(urls[-1])
        home._queued_source_urls = [urls[0]]
        home.set_download_queue(urls, "Download Queue", "yt-dlp", entries)
        self.app.processEvents()
        self.assertTrue(home.queue_is_prepared())
        self.assertEqual(len(home.queue_entries()), 2)
        for removed_widget in (
            "message_board",
            "message_board_toggle",
            "queue_info",
            "queue_list",
            "ready_label",
        ):
            self.assertFalse(hasattr(home, removed_widget))

        home.begin_progress("Downloading")
        self.app.processEvents()
        self.assertFalse(home.progress_bar.isHidden())
        self.assertEqual(home.download_button.text(), "Cancel")
        home.end_progress("Ready")
        self.app.processEvents()
        self.assertTrue(home.progress_bar.isHidden())

    def test_interface_scale_is_gone_and_old_saved_value_is_dropped(self) -> None:
        self.settings.setValue("window/scale", 1.5)
        self.settings.sync()
        window = self.build_window()
        self.assertEqual(window.scale_factor, 1.0)
        self.assertFalse(self.settings.contains("window/scale"))
        preferences = window.pages["preferences"]
        self.assertFalse(hasattr(preferences, "interface_scale_buttons"))
        self.assertFalse(hasattr(window, "set_interface_scale"))
        preferences._restore_defaults()
        self.assertFalse(self.settings.contains("window/scale"))

    def test_window_resizes_from_its_edges_with_a_minimum_size(self) -> None:
        window = self.build_window()
        self.assertEqual(window.minimumSize().toTuple(), (720, 450))
        self.assertGreater(window.maximumWidth(), 4000)
        window.resize(1000, 640)
        self.app.processEvents()
        self.assertEqual(window.size().toTuple(), (1000, 640))
        border = 7
        self.assertEqual(window.resize_edges_at(QPoint(2, 300)), Qt.Edge.LeftEdge)
        self.assertEqual(window.resize_edges_at(QPoint(997, 300)), Qt.Edge.RightEdge)
        self.assertEqual(window.resize_edges_at(QPoint(500, 2)), Qt.Edge.TopEdge)
        self.assertEqual(window.resize_edges_at(QPoint(500, 637)), Qt.Edge.BottomEdge)
        self.assertEqual(
            window.resize_edges_at(QPoint(1, 1)), Qt.Edge.LeftEdge | Qt.Edge.TopEdge
        )
        self.assertEqual(
            window.resize_edges_at(QPoint(998, 638)), Qt.Edge.RightEdge | Qt.Edge.BottomEdge
        )
        self.assertEqual(window.resize_edges_at(QPoint(500, 300)), Qt.Edge(0))
        # The interface fills the window; nothing is a stretched snapshot.
        self.assertEqual(window.frame.geometry().getRect(), (border, border, 1000 - 2 * border, 640 - 2 * border))
        self.assertEqual(window.page_stack.width(), 1000 - 2 * border)
        self.assertEqual(window.title_bar.width(), 1000 - 2 * border)
        window.resize(400, 300)
        self.app.processEvents()
        self.assertEqual(window.size().toTuple(), (720, 450))

    def test_window_does_not_resize_from_edges_while_launch_is_showing(self) -> None:
        window = self.build_window()
        window.prepare_launch_overlay()
        launch = LaunchScreen(self.paths.packaged_data, 1.0, host_window=window)
        window.launch_screen = launch
        launch.sync_to_host()
        launch.show()
        self.app.processEvents()
        self.assertEqual(window.resize_edges_at(QPoint(2, 200)), Qt.Edge(0))
        launch.hide()
        self.assertEqual(window.resize_edges_at(QPoint(2, 200)), Qt.Edge.LeftEdge)

    def test_maximized_window_has_no_resize_margin_and_square_corners(self) -> None:
        window = self.build_window()
        window.showMaximized()
        self.app.processEvents()
        if not window.isMaximized():
            self.skipTest("platform does not maximize windows")
        self.assertEqual(window.frame.geometry().topLeft(), QPoint(0, 0))
        self.assertEqual(window.body.corner_radius(), 0)
        self.assertEqual(window.resize_edges_at(QPoint(1, 1)), Qt.Edge(0))
        window.showNormal()
        self.app.processEvents()
        self.assertEqual(window.body.corner_radius(), 14)
        # Double-clicking the title bar maximizes and restores.
        QTest.mouseDClick(window.title_bar, Qt.MouseButton.LeftButton, pos=QPoint(300, 20))
        self.app.processEvents()
        self.assertTrue(window.isMaximized())
        QTest.mouseDClick(window.title_bar, Qt.MouseButton.LeftButton, pos=QPoint(300, 20))
        self.app.processEvents()
        self.assertFalse(window.isMaximized())

    def test_settings_fill_a_wider_window(self) -> None:
        window = self.build_window()
        window.show_page("preferences")
        preferences = window.pages["preferences"]
        preferences.show_section("general")
        self.app.processEvents()
        base_row_width = preferences.background_motion_row.width()
        window.resize(1100, 700)
        self.app.processEvents()
        self.assertEqual(preferences.preferences_surface.width(), preferences.width())
        self.assertGreater(preferences.background_motion_row.width(), base_row_width)
        row = preferences.background_motion_row
        self.assertLessEqual(row.toggle.geometry().right(), row.width())
        self.assertGreater(row.toggle.x(), base_row_width)
        preferences.show_section("info")
        self.app.processEvents()
        # Guide keeps its design size and sits in the middle.
        guide = preferences.info_container.geometry()
        self.assertEqual(guide.size().toTuple(), (706, 384))
        self.assertAlmostEqual(guide.center().x(), preferences.width() / 2, delta=2)

    def test_settings_keeps_the_windows_rounded_bottom_corners(self) -> None:
        window = self.build_window()
        window.show_page("preferences")
        preferences = window.pages["preferences"]
        self.app.processEvents()
        surface = preferences.preferences_surface
        self.assertEqual(surface.bottom_corner_radius(), window.body.corner_radius())
        image = window.grab().toImage()
        border = 7
        bottom = window.height() - border - 2
        # The very corner pixel is outside the rounded body, so the parchment
        # must not cover it; a pixel just inside the curve is opaque.
        for x in (border + 1, window.width() - border - 2):
            self.assertLess(image.pixelColor(x, bottom).alpha(), 128)
        self.assertEqual(image.pixelColor(window.width() // 2, bottom).alpha(), 255)
        window.showMaximized()
        self.app.processEvents()
        if window.isMaximized():
            self.assertEqual(surface.bottom_corner_radius(), 0)

    def test_main_window_flags_keep_windows_frame_off(self) -> None:
        # The minimize/maximize hints bring Windows' own title bar back.
        window = self.build_window()
        flags = window.windowFlags()
        self.assertTrue(flags & Qt.WindowType.FramelessWindowHint)
        self.assertFalse(flags & Qt.WindowType.WindowMinimizeButtonHint)
        self.assertFalse(flags & Qt.WindowType.WindowMaximizeButtonHint)

    def test_full_screen_report_counts_as_maximized_and_is_not_undone(self) -> None:
        # Windows reports a maximized frameless window as full screen when the
        # taskbar hides. Undoing that state made Maximize snap straight back.
        window = self.build_window()
        window.setWindowState(Qt.WindowState.WindowFullScreen)
        QTest.qWait(80)
        self.assertTrue(window.windowState() & Qt.WindowState.WindowFullScreen)
        self.assertTrue(window.fills_screen())
        self.assertEqual(window._window_border(), 0)
        self.assertEqual(window.title_bar.maximize_button.toolTip(), "Restore")
        window.title_bar.maximize_button.click()
        QTest.qWait(80)
        self.assertFalse(window.fills_screen())

    def test_preferences_check_for_updates_button(self) -> None:
        window = self.build_window()
        preferences = window.pages["preferences"]
        button = preferences.check_updates_button
        self.assertEqual(button.text(), "Check for Updates")
        self.assertIs(button.parentWidget(), preferences.check_updates_row)
        preferences.check_updates_toggle.setChecked(False)
        self.assertFalse(button.isHidden())
        preferences.check_updates_toggle.setChecked(True)
        self.assertFalse(button.isHidden())

        checks: list[bool] = []
        installs: list[bool] = []
        preferences.app_update_check_requested.connect(lambda: checks.append(True))
        preferences.app_update_install_requested.connect(lambda: installs.append(True))
        button.click()
        self.assertEqual(checks, [True])
        preferences.set_app_update_state("checking")
        self.assertFalse(button.isEnabled())
        preferences.set_app_update_state("staged", "1.2.13-alpha")
        self.assertEqual(button.text(), "Restart to Update")
        button.click()
        self.assertEqual(installs, [True])
        self.assertEqual(checks, [True])
        preferences.set_app_update_state("current", "1.2.12-alpha")
        self.assertEqual(button.text(), "Up to Date")

    def test_check_for_updates_from_source_reports_not_available(self) -> None:
        window = self.build_window()
        preferences = window.pages["preferences"]
        self.assertTrue(window.check_for_app_update())
        deadline = time.monotonic() + 10
        while window._manual_update_worker is not None and time.monotonic() < deadline:
            QTest.qWait(30)
        self.assertEqual(preferences.check_updates_button.text(), "Not Available")

    def test_title_bar_has_a_maximize_button_between_minimize_and_close(self) -> None:
        window = self.build_window()
        bar = window.title_bar
        self.assertLess(bar.minimize_button.x(), bar.maximize_button.x())
        self.assertLess(bar.maximize_button.x(), bar.close_button.x())
        self.assertLess(bar.divider.x(), bar.minimize_button.x())
        self.assertLess(bar.menu_button.x(), bar.divider.x())
        self.assertEqual(bar.maximize_button.size(), bar.close_button.size())
        self.assertEqual(bar.maximize_button.objectName(), bar.close_button.objectName())
        self.assertEqual(bar.maximize_button.toolTip(), "Maximize")
        bar.maximize_button.click()
        self.app.processEvents()
        if not window.isMaximized():
            self.skipTest("platform does not maximize windows")
        self.assertEqual(bar.maximize_button.toolTip(), "Restore")
        bar.maximize_button.click()
        self.app.processEvents()
        self.assertFalse(window.isMaximized())
        self.assertEqual(bar.maximize_button.toolTip(), "Maximize")

    def test_no_title_bar_control_looks_selected_when_a_window_opens(self) -> None:
        window = self.build_window()
        window.activateWindow()
        QTest.qWait(50)
        bar = window.title_bar
        for button in (bar.menu_button, bar.minimize_button, bar.maximize_button, bar.close_button):
            self.assertFalse(button.hasFocus())
        window.prepare_launch_overlay()
        launch = LaunchScreen(self.paths.packaged_data, 1.0, host_window=window)
        window.launch_screen = launch
        launch.sync_to_host()
        launch.show()
        launch.activateWindow()
        QTest.qWait(50)
        # The launch screen itself holds the keyboard; no control is selected.
        self.assertFalse(launch.launch_bar.title_bar.close_button.hasFocus())
        self.assertFalse(launch.launch_button.hasFocus())
        focus = QApplication.focusWidget()
        self.assertTrue(focus is None or focus is launch)

    def test_home_function_bar_stays_centred_in_a_wider_window(self) -> None:
        window = self.build_window()
        home = window.pages["home"]
        base = home.download_card.geometry()
        self.assertEqual(base.x(), 91)
        window.resize(1100, 700)
        self.app.processEvents()
        card = home.download_card.geometry()
        self.assertEqual(card.size(), base.size())
        self.assertEqual(card.x(), 91 + (home.width() - 706) // 2)
        self.assertAlmostEqual(card.center().y(), home.height() / 2, delta=3)
        self.assertEqual(home.height() - home.bottom_version.y(), 37)

    def test_long_preference_titles_end_in_an_ellipsis_with_a_tooltip(self) -> None:
        window = self.build_window()
        window.show_page("preferences")
        self.app.processEvents()
        preferences = window.pages["preferences"]
        row = preferences.strict_coordination_row
        preferences.set_row_title(row.title, "Stricter Task Coordination (Experimental) " * 4)
        preferences.apply_scale(preferences.scale_factor)
        self.assertTrue(row.title.text().endswith("…"))
        self.assertEqual(row.title.toolTip(), "Stricter Task Coordination (Experimental) " * 4)
        preferences.set_row_title(row.title, "Stricter Task Coordination (Experimental)")
        preferences.apply_scale(preferences.scale_factor)
        self.assertEqual(row.title.text(), "Stricter Task Coordination (Experimental)")
        self.assertEqual(row.title.toolTip(), "")

    def test_all_current_pages_resize_without_runtime_errors(self) -> None:
        window = self.build_window(PREVIEW_UNLOCK_BIT | MUSIC_UNLOCK_BIT)
        for size in ((720, 450), (1100, 700), (1600, 1000), (720, 450)):
            window.resize(*size)
            self.app.processEvents()
            for page_id in ("home", "preferences", "downloads", "guide"):
                window.show_page(page_id)
                self.app.processEvents()
            window.open_preview_page()
            self.app.processEvents()
            window.show_home()
        self.assertGreater(window.width(), 0)
        self.assertGreater(window.height(), 0)


if __name__ == "__main__":
    unittest.main()
