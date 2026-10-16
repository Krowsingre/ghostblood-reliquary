from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QPoint, QSettings, Qt
    from PySide6.QtGui import QColor, QFont, QImage
    from PySide6.QtTest import QTest
    from PySide6.QtMultimedia import QVideoFrame
    from PySide6.QtWidgets import QApplication, QMessageBox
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
        self.assertNotIn("preview", locked_topics)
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

    def test_home_escape_quits_and_shift_escape_restarts_without_confirmations(self) -> None:
        window = self.build_window()
        self.assertEqual(window._current_page_id, "home")
        with patch.object(window, "close") as close_mock:
            QTest.keyClick(window, Qt.Key.Key_Escape)
            self.app.processEvents()
            close_mock.assert_called_once_with()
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
        self.assertFalse(preferences.preview_behavior_panel.isHidden())
        self.assertFalse(preferences.preview_playback_panel.isHidden())

        window.open_preview_page()
        self.app.processEvents()
        self.assertEqual(window._current_page_id, "preview")
        self.assertIs(window.page_stack.currentWidget(), window.pages["preview"])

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
            self.assertFalse(home.mode_tabs[mode].isHidden())
            home.set_mode(mode)
            self.app.processEvents()
            self.assertEqual(home.current_mode, mode)
            self.assertFalse(home.future_label.isHidden())
            self.assertEqual(home.future_label.text(), message)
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
            "Confirm Download Quality",
            "Accelerate Compatible Downloads",
            "Validate Downloads",
            "Start in Minimized Mode",
            "Check for Updates",
        )
        self.assertEqual(
            tuple(row.title.text() for row in preferences.general_rows),
            expected_titles,
        )
        for row in preferences.general_rows:
            self.assertTrue(row.icon.isHidden())
            self.assertTrue(row.description.isHidden())

        self.assertFalse(preferences.check_updates_toggle.isChecked())
        self.assertFalse(preferences.check_updates_toggle.isEnabled())
        self.assertFalse(self.settings.value("updates/auto_check", True, type=bool))

        self.assertTrue(preferences.folder_behavior.toggle.isHidden())
        self.assertFalse(preferences.default_folder_button.isHidden())
        preferences.confirm_quality.setChecked(False)
        self.app.processEvents()
        self.assertFalse(preferences.default_folder_button.isHidden())
        self.assertFalse(preferences.default_quality_combo.isHidden())
        preferences.default_quality_combo.setCurrentText("High")
        self.assertEqual(self.settings.value("downloads/default_quality"), "High")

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
        self.assertFalse(preferences.interface_scale_panel.isHidden())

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

        disabled = preferences.check_updates_toggle
        self.assertFalse(disabled.isEnabled())
        self.assertFalse(disabled.isChecked())
        QTest.mouseClick(
            disabled,
            Qt.MouseButton.LeftButton,
            pos=QPoint(disabled.width() // 2, disabled.height() // 2),
        )
        self.app.processEvents()
        self.assertFalse(disabled.isChecked())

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
        preferences.acceleration_toggle.setChecked(False)
        self.app.processEvents()
        self.assertFalse(window.body.motion_enabled())
        self.assertTrue(self.settings.value("startup/start_minimized", False, type=bool))
        self.assertFalse(self.settings.value("downloads/acceleration_enabled", True, type=bool))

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
        self.assertTrue(preferences.acceleration_toggle.isChecked())
        self.assertEqual(preferences.default_quality_combo.currentText(), "Highest")
        self.assertFalse(preferences.check_updates_toggle.isChecked())
        self.assertFalse(preferences.check_updates_toggle.isEnabled())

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
        self.assertFalse(home.audio_radio.isVisible())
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
        self.assertFalse(home.progress_media.isHidden())
        self.assertTrue(home.audio_radio.isHidden())
        self.assertTrue(home.video_radio.isHidden())
        self.assertTrue(home.download_button.isHidden())
        self.assertTrue(home.download_step_bar.quality_combo.isEnabled())
        self.assertTrue(home.download_step_bar.confirm_button.isEnabled())
        self.assertTrue(home.download_step_bar.cancel_button.isEnabled())
        self.assertFalse(home.download_card.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents))
        home._sync_download_validation()
        self.app.processEvents()
        self.assertTrue(home.audio_radio.isHidden())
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

    def test_interface_scale_slider_is_hidden_in_approved_layout(self) -> None:
        window = self.build_window()
        window.show_page("preferences")
        self.app.processEvents()
        preferences = window.pages["preferences"]
        self.assertTrue(preferences.interface_scale_slider.isHidden())
        self.assertTrue(preferences.interface_scale_minus.isHidden())
        self.assertTrue(preferences.interface_scale_plus.isHidden())
        self.assertTrue(preferences.interface_scale_value.isHidden())
        self.assertFalse(preferences.interface_scale_buttons[100].isHidden())

    def test_interface_scale_preset_uses_same_smooth_transition(self) -> None:
        window = self.build_window()
        window.show_page("preferences")
        self.app.processEvents()
        preferences = window.pages["preferences"]
        preferences.show_section("general")
        self.app.processEvents()
        preferences.interface_scale_buttons[125].click()
        self.app.processEvents()
        self.assertTrue(window._scale_animation_active)
        QTest.qWait(390)
        self.app.processEvents()
        self.assertFalse(window._scale_animation_active)
        self.assertAlmostEqual(window.scale_factor, 1.25)
        self.assertEqual(preferences.interface_scale_value.text(), "125%")

    def test_all_current_pages_scale_without_runtime_errors(self) -> None:
        window = self.build_window(PREVIEW_UNLOCK_BIT | MUSIC_UNLOCK_BIT)
        for scale in (0.75, 1.0, 1.75):
            window.set_interface_scale(scale)
            QTest.qWait(390)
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
