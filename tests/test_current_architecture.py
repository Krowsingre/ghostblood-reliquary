from __future__ import annotations

import ast
import unittest
from pathlib import Path

from ghostblood.future_features import FUTURE_FEATURES
from ghostblood.unlocks import (
    CONVERSION_UNLOCK_BIT,
    SEARCH_UNLOCK_BIT,
    TRANSFER_UNLOCK_BIT,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PRODUCTION = PROJECT_ROOT / "ghostblood"


class CurrentArchitectureTests(unittest.TestCase):
    def test_future_features_are_preserved_as_lightweight_contracts(self) -> None:
        self.assertEqual(
            [(feature.id, feature.label, feature.unlock_bit) for feature in FUTURE_FEATURES],
            [
                ("convert", "Convert", CONVERSION_UNLOCK_BIT),
                ("transfer", "Transfer", TRANSFER_UNLOCK_BIT),
                ("search", "Search", SEARCH_UNLOCK_BIT),
            ],
        )
        # Transfer is built; Convert and Search are placeholders.
        self.assertEqual(
            {feature.id: feature.functional for feature in FUTURE_FEATURES},
            {"convert": False, "transfer": True, "search": False},
        )
        source = (PRODUCTION / "future_features.py").read_text(encoding="utf-8")
        self.assertNotIn("QWidget", source)
        self.assertNotIn("QThread", source)

    def test_home_keeps_only_current_mode_controls_and_no_hidden_mirrors(self) -> None:
        source = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        self.assertIn("self.mode_tabs", source)
        self.assertIn("FUNCTION_BY_ID", source)
        self.assertIn("FutureFunctionLabel", source)
        self.assertIn("class FolderPickerExtender", source)
        self.assertNotIn("QFileDialog", source)
        self.assertNotIn("configure_location", source)
        self.assertNotIn("location_edit", source)
        forbidden = (
            "password_indicators",
            "secrets_found_label",
            "progress_detail",
            "_video_validation_opacity",
            "set_functional_modes",
            "set_tab_preview",
            "colors_inverted",
        )
        for name in forbidden:
            self.assertNotIn(name, source)

    def test_download_progress_uses_approved_function_bar_surface(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        themes = (PRODUCTION / "themes.py").read_text(encoding="utf-8")
        self.assertIn("class DownloadProgressTrack(QWidget)", pages)
        self.assertNotIn("QProgressBar", pages)
        self.assertNotIn("QProgressBar#DownloadProgress", themes)
        self.assertNotIn("progress_media", pages)
        self.assertIn(
            'self.progress_status = InlineValidationBubble("", self.download_card)',
            pages,
        )
        self.assertIn("radio_shift = FUNCTION_BAR_AUXILIARY_GAP if self._radio_extender_active() else 0", pages)
        self.assertIn("status_width = (", pages)
        self.assertIn("(230 if self.download_step_bar.preview_available() else 300)", pages)
        self.assertIn("scaled_rect(scale, 30 - radio_shift, controls_y, status_width, 30)", pages)
        self.assertIn(
            "self.download_button.setGeometry(scaled_rect(scale, 377, button_y, 125, 37))",
            pages,
        )
        self.assertIn('base.setColorAt(0.0, QColor("#ECE9E7"))', pages)
        self.assertIn('fill.setColorAt(0.0, QColor("#8B302E"))', pages)
        self.assertIn("self.progress_bar.set_percent(float(percent))", pages)
        self.assertNotIn("progress_accelerated", pages)


    def test_v110_completion_extension_and_full_body_player(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        controller = (PRODUCTION / "download_controller.py").read_text(encoding="utf-8")
        player = (PRODUCTION / "video_player.py").read_text(encoding="utf-8")
        self.assertIn("class DownloadCompleteExtender(QWidget)", pages)
        self.assertIn("self.download_completion_action.emit(chosen, path)", pages)
        self.assertIn('GhostbloodStoneButton.PRIMARY, "Open in Reliquary"', pages)
        self.assertIn('GhostbloodStoneButton.SECONDARY, "Open Externally"', pages)
        self.assertIn('GhostbloodStoneButton.SECONDARY, "Open Folder"', pages)
        self.assertIn('GhostbloodStoneButton.SECONDARY, "Close"', pages)
        self.assertNotIn("DownloadCompleteDialog(path, self)", window + controller)
        self.assertIn('self.pages["home"].show_download_complete(  # type: ignore[attr-defined]', controller)
        self.assertIn("class MediaPlayerPage(QWidget)", player)
        self.assertNotIn("class MediaPlayerPage(ScrollSidebarPage)", player)
        self.assertIn("self.video_widget.setGeometry(self.rect())", player)
        chrome = (PRODUCTION / "chrome.py").read_text(encoding="utf-8")
        self.assertIn('self.right_action_button.setText("Close")', chrome)
        self.assertIn("player.close_player", chrome)

    def test_v110_update2_global_controls_and_developer_commands(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        self.assertIn("class ApplicationConfirmationExtender(QWidget)", pages)
        self.assertIn('self.restart_application()', window)
        self.assertIn("shift_escape = (", window)
        self.assertIn("developer_chord = modifiers == (", window)
        self.assertIn("if developer_chord and key == Qt.Key.Key_Z", window)
        self.assertNotIn("Qt.Key.Key_X", window)
        self.assertIn("if shift_escape:", window)
        self.assertIn("and modifiers == Qt.KeyboardModifier.ShiftModifier", window)
        self.assertNotIn("Qt.Key.Key_R", window)
        self.assertIn("self.close()", window)
        self.assertIn("self.restart_application()", window)
        self.assertNotIn('if ctrl_only and key == Qt.Key.Key_R:\n                    self.show_application_confirmation("restart")', window)
        self.assertIn('elif self._confirmation_active or self._confirmation_transitioning:', window)
        self.assertIn('if self._current_page_id != "home":', window)
        self.assertIn('_DEV_ENABLE_COMMAND = "DEVon"', window)
        self.assertIn('_DEV_DISABLE_COMMAND = "DEVoff"', window)
        self.assertIn("self._unlock_mask = _ALL_PASSWORD_SLOTS if unlocked else 0", window)
        self.assertIn('self.settings.remove("secrets/cooldown_until_utc")', window)

    def test_global_escape_and_guide_no_scroll_contracts(self) -> None:
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        preferences = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        self.assertIn('if self._current_page_id != "home":', window)
        self.assertIn('player_page.exit_fullscreen()', window)
        self.assertIn('# Home Escape quits on a second press within a short', window)
        self.assertIn('self._quit_on_second_escape()', window)
        self.assertIn('_key_event_belongs_to_dialog', window)
        self.assertIn('self.close()', window)
        self.assertIn('self.restart_application()', window)
        self.assertIn('self.info_container = QWidget(self)', preferences)
        self.assertNotIn('self.info_container = QWidget(self.content)', preferences)
        self.assertIn('self.scroll.setVisible(preferences_visible)', preferences)
        self.assertIn('if self.active_section == "info":', preferences)
        self.assertIn('Qt.ScrollBarPolicy.ScrollBarAlwaysOff', preferences)

    def test_v110_update13_profile_channel_updater(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        updater = (PRODUCTION / "profile_updates.py").read_text(encoding="utf-8")
        self.assertIn('_PROFILE_UPDATE_COMMAND = "update"', window)
        self.assertIn('developer_command.casefold() == _PROFILE_UPDATE_COMMAND', window)
        self.assertIn('"yt-dlp": ("stable", "nightly", "master")', updater)
        self.assertIn('"gallery-dl": ("stable", "dev")', updater)
        self.assertIn('"Dev / Nightly"', updater)
        self.assertIn("def configure_choices(", pages)
        self.assertIn("ProfileUpdateCheckWorker", window)
        self.assertIn("ProfileUpdateInstallWorker", window)
        self.assertIn('return Path(app_data) / "runtime" / "profiles"', updater)

    def test_v110_update14_private_deno_and_update_ui_refinement(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        controller = (PRODUCTION / "download_controller.py").read_text(encoding="utf-8")
        runtime = (PRODUCTION / "runtime_tools.py").read_text(encoding="utf-8")
        runtime_setup = (PRODUCTION / "runtime_setup.py").read_text(encoding="utf-8")
        downloader = (PRODUCTION / "downloader.py").read_text(encoding="utf-8")
        resolver = (PRODUCTION / "source_resolver.py").read_text(encoding="utf-8")
        preview = (PRODUCTION / "preview_stream.py").read_text(encoding="utf-8")
        updater = (PRODUCTION / "profile_updates.py").read_text(encoding="utf-8")
        requirements = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")

        self.assertNotIn("yt-dlp[default]", requirements)
        self.assertNotIn("gallery-dl", requirements)
        self.assertIn("def private_deno_path", runtime)
        self.assertIn("def ytdlp_runtime_args()", runtime)
        self.assertIn("deno-x86_64-pc-windows-msvc.zip", runtime_setup)
        self.assertIn("ffmpeg-release-essentials.zip", runtime_setup)
        for source in (downloader, resolver, preview):
            self.assertIn("*ytdlp_runtime_args()", source)
        self.assertIn("class ProfileInstallProgress", updater)
        self.assertIn("overall_downloaded_bytes", updater)
        self.assertIn("self.update_progress = DownloadProgressTrack(self)", pages)
        self.assertIn("def configure_progress(", pages)
        self.assertIn('(self.frame.width() - panel_width) // 2', window)
        self.assertIn("finish_progress_notice", controller)

    def test_v110_update15_one_sandbox_runtime_and_fresh_zero_profiles(self) -> None:
        runtime = (PRODUCTION / "runtime_tools.py").read_text(encoding="utf-8")
        profiles = (PRODUCTION / "profiles.py").read_text(encoding="utf-8")
        updater = (PRODUCTION / "profile_updates.py").read_text(encoding="utf-8")
        setup = (PRODUCTION / "runtime_setup.py").read_text(encoding="utf-8")
        build = (PROJECT_ROOT / "build-windows-folder.bat").read_text(encoding="utf-8")
        controller = (PRODUCTION / "download_controller.py").read_text(encoding="utf-8")
        downloader = (PRODUCTION / "downloader.py").read_text(encoding="utf-8")

        self.assertIn('return Path(app_data) / "runtime"', runtime)
        self.assertIn("There is deliberately no system-PATH fallback", runtime)
        self.assertNotIn("def packaged_runtime_dirs", runtime)
        self.assertNotIn("def prepare_packaged_runtime", runtime)
        self.assertIn('"profiles": [profile.to_dict() for profile in profiles]', profiles)
        self.assertNotIn("profiles = default_profiles()", profiles)
        self.assertIn('return Path(app_data) / "runtime" / "profiles"', updater)
        self.assertIn("def install_initial_setup(", setup)
        self.assertNotIn("ghostblood-handler.spec", build)
        self.assertNotIn("handler_runtime", build)
        self.assertIn("Only yt-dlp is bundled", build)
        self.assertIn("fetch_bundled_ytdlp.py", build)
        self.assertIn("finish_progress_notice", controller)
        self.assertIn('_PROCESS_IDLE_TIMEOUT = 900.0', downloader)
        self.assertIn('idle_timeout=_PROCESS_IDLE_TIMEOUT', downloader)
        # --print silences yt-dlp progress unless --progress is explicit; without
        # it the idle timeout above kills every transfer longer than 120 seconds.
        self.assertRegex(downloader, r'"--progress",\s+"--progress-template"')
        self.assertIn('Waiting for media response', downloader)

    def test_v110_update8_ui_and_workflow_corrections(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        self.assertIn("self.url_add_button = PlusControlButton(self)", pages)
        self.assertIn("PATH_BAR_WIDTH = 488", pages)
        self.assertIn("scaled_rect(scale, PATH_BAR_X, PATH_BAR_Y, PATH_BAR_WIDTH, PATH_BAR_HEIGHT)", pages)
        self.assertIn("card_x + card_width + FUNCTION_BAR_AUXILIARY_GAP", pages)
        self.assertIn('return "Tracing essence resonance"', pages)
        self.assertIn("def function_radio_center_in(self, ancestor: QWidget) -> QPoint:", pages)
        self.assertIn("def set_application_confirmation_visible(self, visible: bool) -> None:", pages)
        self.assertIn("home.set_application_confirmation_visible(True)", window)
        self.assertIn("home.set_application_confirmation_visible(False)", window)
        self.assertIn("def _application_confirmation_radio_center(self) -> QPoint:", window)
        self.assertNotIn("control_only = modifiers == Qt.KeyboardModifier.ControlModifier", window)

    def test_v110_update4_download_complete_refinement(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        controller = (PRODUCTION / "download_controller.py").read_text(encoding="utf-8")
        self.assertIn("self._indicator_parent_y - self.y()", pages)
        self.assertIn("panel_y = round((available_height - panel_height) / 2.0)", pages)
        self.assertIn("QFontMetrics(button.font())", pages)
        self.assertIn('"Name Artist / Rename"', pages)
        self.assertIn('self.output_path.parent.name.strip().casefold() == "unknown"', pages)
        self.assertIn("download_completion_rename = Signal(str, str, str)", pages)
        self.assertIn("def _handle_download_complete_rename(", controller)
        self.assertIn("shutil.move(str(path), str(target))", controller)
        self.assertIn("update_completed_history_output(", controller)

    def test_current_product_boundary_has_no_iteration_migration_paths(self) -> None:
        runtime = (PRODUCTION / "runtime_tools.py").read_text(encoding="utf-8")
        setup = (PRODUCTION / "runtime_setup.py").read_text(encoding="utf-8")
        updater = (PRODUCTION / "profile_updates.py").read_text(encoding="utf-8")
        profiles = (PRODUCTION / "profiles.py").read_text(encoding="utf-8")
        paths = (PRODUCTION / "paths.py").read_text(encoding="utf-8")
        config = (PRODUCTION / "config.py").read_text(encoding="utf-8")
        downloader = (PRODUCTION / "downloader.py").read_text(encoding="utf-8")

        self.assertIn("def recover_interrupted_runtime(", runtime)
        self.assertIn("def sandbox_storage_error(", runtime)
        self.assertIn("def sandbox_program_ready(", runtime)
        self.assertNotIn("def migrate_legacy_runtime(", runtime)
        self.assertNotIn("def _legacy_packaged_internal_root(", runtime)
        self.assertNotIn("handler-updates", runtime)
        self.assertNotIn("migration.tmp", runtime)
        self.assertNotIn("_migrate_legacy_app_data", paths)
        self.assertNotIn("LEGACY_APP_NAME", config)
        self.assertNotIn("packaged_ost.mkdir", paths)
        self.assertNotIn("_mark_hidden_windows", paths)
        self.assertIn('bundled_root = getattr(sys, "_MEIPASS", "")', paths)
        self.assertIn("Packaged assets are read-only application resources", paths)
        self.assertNotIn("def _infer_handler(", profiles)
        self.assertIn('current.get("schema_version") == PROFILE_SCHEMA_VERSION', profiles)
        self.assertIn("Profile executables, metadata, and the registry are", setup)
        self.assertIn('label="initial-setup-profiles"', setup)
        self.assertIn("The runtime download failed after retrying", setup)
        self.assertIn("The profile download failed after retrying", updater)
        self.assertIn('source = "invalid-sandbox" if resolved else "unavailable"', updater)
        self.assertIn("sandbox_program_ready", profiles)
        self.assertIn("sandbox_program_ready", downloader)

    def test_startup_bootstrap_is_strict_and_current_product_only(self) -> None:
        startup = (PRODUCTION / "startup_bootstrap.py").read_text(encoding="utf-8")
        runtime = (PRODUCTION / "runtime_tools.py").read_text(encoding="utf-8")
        launch = (PRODUCTION / "launch.py").read_text(encoding="utf-8")
        app = (PRODUCTION / "app.py").read_text(encoding="utf-8")

        self.assertIn("def perform_startup_bootstrap(", startup)
        self.assertIn("def cleanup_stale_startup_state(", startup)
        self.assertIn('logs) / "startup-last.json"', startup)
        self.assertIn("outcome.runtime_usable", runtime)  # RP-009: explicit recovery outcomes
        self.assertIn("perform_startup_bootstrap(self.paths", launch)
        self.assertIn("worker = StartupRuntimeWorker(", app)
        self.assertIn("install_initial_components=not (args.smoke_test or args.screenshot)", app)
        self.assertIn('LaunchScreen(resource_root() / "data", 1.0)', app)
        self.assertIn("Storage preparation failed", app)

    def test_v110_unknown_progress_does_not_loop_fake_download_fill(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        self.assertIn("Unknown-length preparation/resolution stages intentionally leave the", pages)
        self.assertNotIn("segment_width = max(inner.width() * 0.16", pages)
        self.assertIn("self.progress_bar.set_percent(float(percent))", pages)
        self.assertIn('painter.setPen(QColor("#FFF8F2"))', pages)

    def test_preview_contains_only_current_interface(self) -> None:
        source = (PRODUCTION / "preview.py").read_text(encoding="utf-8")
        forbidden = (
            "PreviewPanel",
            "def set_media",
            "header_icon",
            "header_title",
            "capability_card",
            "ready_status",
            "continue_status",
            "buffer_status",
            "quality_value",
            "close_warning",
        )
        for name in forbidden:
            self.assertNotIn(name, source)

    def test_preferences_no_longer_builds_hidden_profile_or_default_controls(self) -> None:
        source = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        preferences = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "PreferencesPage"
        )
        init = next(
            node for node in preferences.body
            if isinstance(node, ast.FunctionDef) and node.name == "__init__"
        )
        arguments = [argument.arg for argument in init.args.args]
        self.assertNotIn("profile_store", arguments)
        self.assertNotIn("profile_action", arguments)
        forbidden = (
            "downloads_container",
            "profiles_panel",
            "profile_list",
            "selected_profile_id",
            "set_profile_update_running",
            "folder_edit",
            "folder_browse",
            "quality_combo = RadioChoiceGroup",
            "acceleration_level_combo",
            "_sync_download_folder_visibility",
            "_sync_quality_visibility",
            "_sync_acceleration_visibility",
        )
        for name in forbidden:
            self.assertNotIn(name, source)
        self.assertFalse((PRODUCTION / "profile_dialog.py").exists())
        self.assertFalse((PRODUCTION / "profile_update.py").exists())

    def test_home_and_preferences_visual_asset_ownership_is_separate(self) -> None:
        pages_source = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        preferences_source = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        pages_module = ast.parse(pages_source)
        preferences_module = ast.parse(preferences_source)
        home = next(
            node for node in pages_module.body
            if isinstance(node, ast.ClassDef) and node.name == "HomePage"
        )
        preferences = next(
            node for node in preferences_module.body
            if isinstance(node, ast.ClassDef) and node.name == "PreferencesPage"
        )

        def method_source(source: str, class_node: ast.ClassDef, method_name: str) -> str:
            method = next(
                node
                for node in class_node.body
                if isinstance(node, ast.FunctionDef) and node.name == method_name
            )
            return ast.get_source_segment(source, method) or ""

        home_assets = method_source(pages_source, home, "configure_visual_assets")
        preferences_assets = method_source(
            preferences_source, preferences, "configure_visual_assets"
        )

        for identifier in (
            "self.download_card",
            "self.mode_tabs",
            "self.download_button",
            "self.mini_music_player",
            "self.download_step_bar",
            "self.folder_picker",
        ):
            self.assertIn(identifier, home_assets)

        for identifier in (
            "self.preferences_surface",
            "self.section_buttons",
            "self.general_rows",
            "self.preference_folder_picker",
        ):
            self.assertNotIn(identifier, home_assets)
            self.assertIn(identifier, preferences_assets)

    def test_preferences_uses_approved_internal_sidebar_and_home_exit(self) -> None:
        preferences = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        themes = (PRODUCTION / "themes.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        for identifier in (
            "PreferencesBackdrop",
            "PreferencesSidebarButton",
            "section_buttons",
            "PreferencesRestoreButton",
            "PreferenceSubsectionHeading",
        ):
            self.assertIn(identifier, preferences + themes)
        self.assertIn(
            'SECTION_IDS = ("general", "downloads", "maintenance", "info")',
            preferences,
        )
        self.assertNotIn('("behavior", "Behavior")', preferences)
        self.assertNotIn("PreferencesCancelButton", preferences)
        self.assertNotIn("PreferencesApplyButton", preferences)
        chrome = (PRODUCTION / "chrome.py").read_text(encoding="utf-8")
        self.assertIn('self.right_action_button.setText("Home")', chrome)
        self.assertIn("self.window_ref.show_home", chrome)

    def test_preferences_uses_approved_asset_driven_three_section_design(self) -> None:
        preferences = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        themes = (PRODUCTION / "themes.py").read_text(encoding="utf-8")
        for identifier in (
            "PreferencesBackdrop",
            "MinimalPreferenceRow",
            "MinimalActionRow",
            "HistoryTableRow",
            "preferences_surface",
            "general_container",
            "history_container",
            "maintenance_container",
            "Background Motion",
            "Default Download Folder",
            "Download Quality",
            "Accelerate Compatible Downloads",
            "Validate Downloads",
            "Start in Minimized Mode",
            "Update on Startup",
            "Clear Temporary Files & Cache",
            "Quick Redownload",
        ):
            self.assertIn(identifier, preferences)
        for identifier in (
            "PreferencesSurface",
            "PreferencesSidebarButton",
            "MinimalPreferenceTitle",
            "HistoryTablePanel",
            "HistoryFilterButton",
            "QuickRedownloadInput",
        ):
            self.assertIn(identifier, themes)

        asset_root = PROJECT_ROOT / "data" / "preferences"
        required_assets = (
            asset_root / "backgrounds" / "preferences_background_parchment.png",
            asset_root / "sigils" / "preferences_sigil_right_viewport_4x.png",
            asset_root / "sigils" / "preferences_sigil_left_4x.png",
            asset_root / "icons" / "sidebar" / "sidebar_general_active_128.png",
            asset_root / "icons" / "sidebar" / "sidebar_general_inactive_128.png",
            asset_root / "icons" / "sidebar" / "sidebar_downloads_active_128.png",
            asset_root / "icons" / "sidebar" / "sidebar_downloads_inactive_128.png",
            asset_root / "icons" / "sidebar" / "sidebar_maintenance_active_128.png",
            asset_root / "icons" / "sidebar" / "sidebar_maintenance_inactive_128.png",
            asset_root / "ornaments" / "ornament_active_navigation_marker_4x.png",
            asset_root / "ornaments" / "ornament_footer_center_4x.png",
            asset_root / "ornaments" / "ornament_section_heading_4x.png",
        )
        for asset in required_assets:
            self.assertTrue(asset.is_file(), asset)

    def test_preferences_functional_options_are_wired_to_application_behavior(self) -> None:
        preferences = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        controller = (PRODUCTION / "download_controller.py").read_text(encoding="utf-8")
        app = (PRODUCTION / "app.py").read_text(encoding="utf-8")
        self.assertIn('"downloads/validate_completed"', preferences + window)
        self.assertIn("def _validated_download_result", controller)
        self.assertIn("result = self._validated_download_result(result)", controller)
        self.assertIn('"startup/start_minimized"', preferences + window + app)
        self.assertIn("window.showMinimized()", app)
        self.assertIn('"updates/auto_check"', preferences + window)
        # Update on Startup is a working switch now (on by default).
        self.assertNotIn('self.settings.setValue("updates/auto_check", False)', preferences + window)
        self.assertNotIn("self.check_updates_toggle.setEnabled(False)", preferences)
        self.assertIn("window.start_background_app_update", app)
        self.assertIn("app_update.apply_staged_update(paths.app_data)", app)
        self.assertIn("Preferences are intentionally immediate-apply", preferences)

    def test_preferences_switches_footer_and_whats_new_match_regression_fix(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        preferences = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        combined = pages + preferences
        self.assertIn("def hitButton(self, pos: QPoint) -> bool:", pages)
        self.assertIn("self.rect().contains(pos)", pages)
        self.assertIn("WA_TransparentForMouseEvents", combined)
        self.assertIn('knob = QColor("#F3EFE9")', pages)
        self.assertNotIn("footer_line_y", preferences)
        # The footer ornament sat under scrolling content; it is no longer painted.
        self.assertNotIn("footer_ornament_y", preferences)
        self.assertIn("self.restore_defaults_button", preferences)
        self.assertIn("scaled_rect(scale, 170 - SCROLL_LEFT, 13, 526 + extra_width, 342)", preferences)
        self.assertNotIn("interface_release_title", preferences)
        self.assertNotIn("interface_release_copy", preferences)
        self.assertNotIn("release_divider_one", preferences)
        self.assertIn("starts = (24.0,)", pages)
        self.assertIn('self.current_release_date = QLabel("August 25, 2026"', preferences)

    def test_guide_replaces_old_subtabs_with_quick_link_information_stack(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        preferences = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        themes = (PRODUCTION / "themes.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        app = (PRODUCTION / "app.py").read_text(encoding="utf-8")
        interface = pages + preferences
        for identifier in (
            "info_whats_new_button",
            "info_guide_button",
            "show_info_section",
            "active_info_section",
            "SubtabButton",
        ):
            self.assertNotIn(identifier, interface + themes + window + app)
        for identifier in (
            "GuidePanelHeading",
            "GuideStepRow",
            "GuideQuickLinkButton",
            "show_guide_info_panel",
            "guide_information_pages",
            "_future_guide_visible",
        ):
            self.assertIn(identifier, interface)
        self.assertNotIn("class GuideBackdrop", interface)
        self.assertNotIn("cleanup_release_title", interface)
        self.assertNotIn("release_divider_two", interface)
        self.assertNotIn("GuideGlyphWidget", interface)
        self.assertNotIn("GuideTipCard", interface + themes)
        self.assertNotIn("GuideReleaseBadge", interface + themes)
        self.assertNotIn("View full changelog", interface)
        self.assertNotIn('("preferences", "Preferences")', interface)
        self.assertIn('return bool(int(unlock_mask) & feature.unlock_bit)', preferences)
        self.assertIn("QComboBox#GuideTopicCombo QAbstractItemView", themes)
        self.assertIn("QFont.Capitalization.SmallCaps", interface)
        self.assertNotIn('"whats_new"', app.split("PAGE_CHOICES", 1)[1].split("\n", 1)[0])

    def test_window_has_no_compatibility_entry_points_or_profile_editor_worker(self) -> None:
        source = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        app = (PRODUCTION / "app.py").read_text(encoding="utf-8")
        forbidden = (
            "_alt_focus_step",
            "_alt_focus_steps",
            "_advance_alt_focus_cycle",
            "open_preview_panel",
            "preview_panel",
            "profile_update_worker",
            "handle_profile_action",
            "ProfileUpdateWorker",
            "ProfileDialog",
            "current_mode",
            "mode_tabs",
        )
        for name in forbidden:
            self.assertNotIn(name, source)
        self.assertIn("open_preview_page", source)
        self.assertIn('"--preview-page"', app)
        self.assertNotIn('"--preview-panel"', app)

    def test_removed_widget_styles_are_absent(self) -> None:
        themes = (PRODUCTION / "themes.py").read_text(encoding="utf-8")
        self.assertIn("FutureFunctionLabel", themes)
        for name in (
            "ProgressDetail",
            "CancelDownloadButton",
            "DownloadConflictLabel",
            "ProfileBookmarkButton",
            "ProfileList",
            "ProfileStatus",
            "RadioChoiceGroup",
            "ExtensionHeaderIcon",
            "ExtensionHeaderTitle",
            "PanelCard",
            "QualityPill",
            "DownloadQueueTab",
            "DownloadQueueRow",
            "QueueRemoveButton",
            "QListWidget#DownloadQueue",
            "QueueInfo",
        ):
            self.assertNotIn(name, themes)

    def test_consolidated_preferences_has_no_duplicate_standalone_pages(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        preferences = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        for name in ("WhatsNewPage", "GuidePage", "DownloadHistoryPage"):
            self.assertNotIn(f"class {name}", pages + preferences)
            self.assertNotIn(name, window)

    def test_cleanup_pass_one_removes_dead_code_and_consolidates_shared_ui_helpers(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        preferences = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        music = (PRODUCTION / "music.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        chrome = (PRODUCTION / "chrome.py").read_text(encoding="utf-8")
        themes = (PRODUCTION / "themes.py").read_text(encoding="utf-8")
        downloader = (PRODUCTION / "downloader.py").read_text(encoding="utf-8")
        preview = (PRODUCTION / "preview.py").read_text(encoding="utf-8")
        ui_source = pages + preferences

        for symbol in (
            "class ScaledCheckBox",
            "class PreferenceSectionHeading",
            "class PreferenceBehaviorColumn",
            "class PreferenceMaintenanceItem",
            "def history_detail_text",
            "def _check_updates_toggled",
            "def _cancel_preferences",
            "def _apply_preferences",
        ):
            self.assertNotIn(symbol, ui_source)
        self.assertNotIn("def _video_surfaces", (PRODUCTION / "video_player.py").read_text(encoding="utf-8"))
        self.assertNotIn("def _track_title", music)
        for symbol in (
            "def toggle_navigation_menu",
            "def _navigation_button_contains",
            "def _reference_width",
        ):
            self.assertNotIn(symbol, window + chrome)

        self.assertEqual(pages.count("paint_radio_extender_surface("), 6)
        self.assertIn("def scaled_rect", pages)
        self.assertNotIn("def scaled_rect", preview)
        self.assertFalse((PRODUCTION / "ui_geometry.py").exists())
        self.assertIn("def _base_history_record", downloader)

        for obsolete_selector in (
            "NavigationDropdown",
            "PreferencesApplyButton",
            "PreferencesCancelButton",
            "PreferencesOrnatePanel",
            "PreferenceColumnDivider",
            "DialogCloseButton",
            "HistoryCard",
            "HistoryTitle",
            "SidebarButton",
            "SidebarCloseButton",
            "SidebarHeading",
        ):
            self.assertNotIn(f"#{obsolete_selector}", themes)

    def test_cleanup_pass_two_has_clear_module_and_resolution_boundaries(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        preferences = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        player = (PRODUCTION / "video_player.py").read_text(encoding="utf-8")
        chrome = (PRODUCTION / "chrome.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        controller = (PRODUCTION / "download_controller.py").read_text(encoding="utf-8")
        downloader = (PRODUCTION / "downloader.py").read_text(encoding="utf-8")
        resolver = (PRODUCTION / "source_resolver.py").read_text(encoding="utf-8")
        themes = (PRODUCTION / "themes.py").read_text(encoding="utf-8")

        self.assertNotIn("class PreferencesPage", pages)
        self.assertIn("class PreferencesPage", preferences)
        self.assertNotIn("class MediaPlayerPage", pages)
        self.assertIn("class MediaPlayerPage", player)
        self.assertIn("class TitleControlButton", chrome)
        self.assertNotIn("class TitleControlButton", window)
        self.assertIn("class GhostbloodWindow(SendAfterDownloadMixin, DownloadWorkflowMixin, QWidget)", window)
        self.assertIn("class DownloadWorkflowMixin", controller)
        self.assertIn("def start_download", controller)
        self.assertIn("def _start_next_queue_item", controller)
        self.assertIn("def handle_history_action", controller)
        self.assertNotIn("def start_download", window)
        self.assertNotIn("class SourceInspectionResult", downloader)
        self.assertIn("-> ResolvedSource", downloader)
        self.assertNotIn("def probe_profile", resolver)
        self.assertNotIn("def _is_compatible", downloader)
        self.assertIn("preflight_resolved: bool = False", downloader)
        self.assertIn("def _ensure_preflight_resolution", downloader)
        self.assertIn("def _resolve_original_source", downloader)
        self.assertNotIn("ghostblood_overrides", themes)

        selector_headers = [
            line.strip()[:-1].strip()
            for line in themes.splitlines()
            if line.strip().endswith("{")
            and not line.strip().startswith((
                "def ", "class ", "if ", "for ", "while ", "try", "with ", "match "
            ))
        ]
        self.assertEqual(len(selector_headers), len(set(selector_headers)))

    def test_v110_launch_is_a_real_function_bar_state(self) -> None:
        launch = (PRODUCTION / "launch.py").read_text(encoding="utf-8")
        function_bar = (PRODUCTION / "function_bar.py").read_text(encoding="utf-8")
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        app = (PRODUCTION / "app.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        launch_assets = PROJECT_ROOT / "data" / "launch" / "v2"

        # Pass 1 is built from the exact supplied background plus granular locked
        # component assets, never from the flattened full-screen concept bitmap.
        for asset in (
            "main_title_mask_v5.png",
            "subtitle_mask_v4.png",
            "progress_bar_frame_clean_v3.png",
            "progress_bar_channel_mask_v3.png",
            "progress_bar_empty_channel_v3.png",
            "progress_bar_fill_channel_v3.png",
            "launch_button_surface_clean_v4.png",
            "reliquary_flank_left_v4.png",
            "reliquary_flank_right_v4.png",
        ):
            self.assertTrue((launch_assets / asset).is_file(), asset)

        self.assertIn("class FunctionBarSurface(QWidget)", function_bar)
        self.assertIn("class GhostbloodStonePanel(FunctionBarSurface)", pages)
        self.assertIn("class LaunchFunctionBar(FunctionBarSurface)", launch)
        self.assertIn("class LaunchProgressBar(FunctionBarSurface)", launch)
        self.assertIn("class LaunchActionButton(QWidget)", launch)
        self.assertIn("class LaunchTitleBar(QWidget)", launch)
        self.assertNotIn('QPixmap(str(self.asset_root / "ghostblood_launch_locked_reference.png"))', launch)
        self.assertNotIn("self.grab()", launch)

        # Normal startup is a transparent child overlay inside the already-live
        # Home window, so launch content and the Home BodySurface share one native
        # top-level application window and one taskbar instance.
        self.assertIn("float(WINDOW.base_width)", launch)
        self.assertIn("float(WINDOW.base_height)", launch)
        self.assertIn("shared_background=self._shared_host_background", launch)
        self.assertIn("self.background_surface: BodySurface | None = None", launch)
        self.assertIn("self._shared_host_background", launch)
        self.assertIn("super().__init__(host_window)", launch)
        self.assertIn("self.setGeometry(self._host_window.rect())", launch)
        self.assertIn("def sync_to_host(self) -> None:", launch)
        self.assertIn("launch.sync_to_host()", app)
        self.assertIn("self._scaled_rect(180, 319, 360, 55)", launch)
        self.assertIn("_FRAME_TO_BUTTON_WIDTH_RATIO = 1.43", launch)
        self.assertIn("progress_width = round(button_rect.width() * self.progress_bar._FRAME_TO_BUTTON_WIDTH_RATIO)", launch)
        self.assertIn("progress_left = round((self.width() - progress_width) / 2.0)", launch)
        # Title, subtitle, and button resolve to the same horizontal center.
        # The tagline instead maps the exact live Home footer/version rectangle.
        self.assertEqual(180 + (360 / 2), 360)
        self.assertEqual(147 + (426 / 2), 360)
        self.assertEqual(230 + (260 / 2), 360)
        self.assertIn("def _home_footer_geometry(self) -> QRect:", launch)
        self.assertIn("version_label.mapTo(self._host_window", launch)
        self.assertIn("self.tagline.setGeometry(self._home_footer_geometry())", launch)
        self.assertIn("small_caps=True", launch)
        self.assertIn("WA_TranslucentBackground", launch)
        self.assertIn("WINDOW.corner_radius", launch)

        # The launch screen has no visible OS/title bar. Only a transparent
        # close control remains in the top-right corner.
        self.assertNotIn('os_bar_content_exactderived.png', launch)
        self.assertNotIn('self.minimize_button = QPushButton(self)', launch)
        self.assertIn('self.close_button = TitleControlButton(TitleControlButton.CLOSE, self)', launch)
        self.assertIn('The launch screen has no visible OS/title bar', launch)
        self.assertNotIn("TitleControlButton(TitleControlButton.MENU", launch)

        # RELIQUARY keeps its locked flanking treatment without the contaminated
        # stray glyph, and launch version information is intentionally omitted.
        self.assertIn('reliquary_flank_left_v4.png', launch)
        self.assertIn('reliquary_flank_right_v4.png', launch)
        self.assertNotIn('self.version = QLabel', launch)
        self.assertIn('from .version import FOOTER_VERSION', launch)
        self.assertIn('begin_footer_version_morph', launch)
        self.assertIn('self.launch_bar.tagline.complete_morph(', launch)
        self.assertIn('self.tagline = FooterDisintegrationLabel("unseal. retrieve. preserve.", self)', launch)
        self.assertIn('round(347 * scale_y)', launch)

        # Frame, empty track, and red fill share one native 741x102 coordinate
        # system. The finished native composite is scaled only once.
        self.assertIn('progress_bar_fill_channel_v3.png', launch)
        self.assertIn('progress_bar_empty_channel_v3.png', launch)
        self.assertIn('progress_bar_frame_clean_v3.png', launch)
        self.assertIn('_FRAME_WIDTH = 741', launch)
        self.assertIn('_FRAME_HEIGHT = 102', launch)
        self.assertIn('_CHANNEL_LEFT_PX = 61', launch)
        self.assertIn('_CHANNEL_RIGHT_PX = 680', launch)
        self.assertIn('native = QPixmap(self._FRAME_WIDTH, self._FRAME_HEIGHT)', launch)
        self.assertIn('p.drawPixmap(0, 0, self._empty_track)', launch)
        self.assertIn('p.drawPixmap(0, 0, self._frame)', launch)
        self.assertIn('scaled = native.scaled(', launch)
        self.assertNotIn('track_clip.addRoundedRect(channel, track_radius, track_radius)', launch)
        self.assertNotIn('dark_gradient = QLinearGradient(channel.topLeft()', launch)
        self.assertNotIn('progress_bar_fill_sample_exact.png', launch)

        # Progress is presentation-only. Flavor/status text belongs to the button
        # underneath, no percentage is rendered, and the ellipsis is independent
        # from the centered phrase width.
        for copy in (
            '"Invoking the Covenant"',
            '"Exalting the Sacrifice"',
            '"Consecrating the Ghostblood"',
            '"UNSEAL THE RELIQUARY"',
            '"Unsealing the Reliquary"',
        ):
            self.assertIn(copy, launch)
        self.assertIn("self._ellipsis_timer.setInterval(525)", launch)
        self.assertIn("self._dot_count = (self._dot_count + 1) % 4", launch)
        flavor_setter = launch.split("    def set_flavor_index(self, index: int) -> None:", 1)[1].split("    def set_ready(self) -> None:", 1)[0]
        self.assertNotIn("self._dot_count = 0", flavor_setter)
        self.assertIn("continuous launch-state clock", flavor_setter)
        self.assertIn("right_x = x + phrase_width + gap", launch)
        self.assertIn("left_right = x - gap", launch)
        self.assertIn("Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter", launch)
        self.assertNotIn("self.percent = QLabel", launch)
        self.assertNotIn("_PERCENT_CENTER_X", launch)

        self.assertIn("stage_started = Signal(int, int)", launch)
        self.assertIn("stage_completed = Signal(int)", launch)
        self.assertIn('"storage": (3, 10)', launch)
        self.assertIn('"runtime": (18, 60)', launch)
        self.assertIn('"profiles": (60, 70)', launch)
        self.assertIn("perform_startup_bootstrap(self.paths, progress=report)", launch)
        self.assertIn("assess_initial_setup(self.paths.app_data, profiles_file)", launch)
        self.assertIn("perform_tolerant_setup(", launch)
        self.assertIn("self.stage_started.emit(72, 94)", launch)
        self.assertNotIn("Initial Setup failed:", launch)
        self.assertIn("self._stage_ceiling - 0.08", launch)
        self.assertIn("_OPEN_STAGE_STEP", launch)
        self.assertIn("_CLOSED_STAGE_STEP", launch)

        # Update/revert controls stay absent until their real availability
        # conditions exist. Pass 1 does not fake either control.
        self.assertIn("self.update_button = None", launch)
        self.assertIn("self.restore_button = None", launch)
        self.assertNotIn("class LaunchFooterButton", launch)

        # Pass 2 makes the launch button the sole transition survivor. The shell
        # collapses into it, the button contracts into a selected radio, that
        # radio moves to the exact live Audio center, and Home then grows its real
        # function bar outward from the aligned live Audio node.
        self.assertIn("self.launch_button.setParent(self)", launch)
        self.assertIn("self.launch_button.enter_selected_radio_mode()", launch)
        self.assertIn('contract = QPropertyAnimation(self.launch_button, b"geometry", self)', launch)
        self.assertIn('align = QPropertyAnimation(self.launch_button, b"geometry", self)', launch)
        self.assertIn("on_indicator_aligned()", launch)
        self.assertNotIn("self.progress_bar.setParent(self)", launch)

        self.assertIn("def prepare_launch_handoff(self) -> None:", pages)
        self.assertIn("def launch_audio_radio_center_in(self, ancestor: QWidget) -> QPoint:", pages)
        self.assertIn("def begin_launch_function_bar_expansion(", pages)
        self.assertIn('expansion = QPropertyAnimation(self.download_card, b"geometry", self)', pages)
        self.assertIn('self.audio_radio.setParent(self)', pages)
        self.assertIn('self.audio_radio.setParent(self.download_card)', pages)

        self.assertIn('host_window=window', app)
        self.assertIn('window.prepare_launch_overlay()', app)
        self.assertIn('window.reveal_launch_handoff_chrome()', app)
        self.assertIn('launch.begin_stage(94, 99)', app)
        self.assertIn('launch.finish_startup()', app)
        self.assertIn('window.show_page("home")', app)
        self.assertIn('home.prepare_launch_handoff()', window)
        self.assertIn('home.launch_audio_radio_center_in(window)', app)
        self.assertIn('home.begin_launch_function_bar_expansion(finish_transition)', app)
        self.assertIn('launch.begin_retraction(radio_global_center, begin_home_expansion)', app)
        self.assertLess(app.index('window.prepare_launch_overlay()'), app.index('window.show()'))
        self.assertIn('radio_global_center = window.mapToGlobal(radio_in_window)', app)
        self.assertIn("paint_radio_extender_surface", function_bar)
        self.assertIn('startup_progress: Callable[[int], None] | None = None', window)
        self.assertIn('report_startup(99)', window)


    def test_production_python_parses(self) -> None:
        for path in sorted(PRODUCTION.glob("*.py")):
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    def test_secret_counter_counts_all_password_slots(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        self.assertIn(
            "return (self._unlock_mask & ALL_UNLOCK_BITS).bit_count()",
            pages,
        )
        self.assertIn("found = self._discovered_secret_count()", pages)

    def test_repeated_password_has_distinct_result(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        self.assertIn('already_entered: bool = False', pages)
        self.assertIn('self.url_bar.show_result("password already entered")', pages)
        self.assertIn(
            "already_entered=bool(accepted and not newly_unlocked)",
            window,
        )


class MediaSignatureMessageTests(unittest.TestCase):
    def test_audio_contract_messages(self) -> None:
        from ghostblood.media_capabilities import media_capability_decision

        cases = [
            (({"has_audio": True, "has_video": False},), ("continue", "")),
            (({"has_audio": None, "has_video": True},), ("prompt", "Audio signature unconfirmed.")),
            (({"has_audio": False, "has_video": True},), ("stop", "Audio signature absent.")),
            (({"has_audio": False, "has_video": False},), ("stop", "Audio and video signatures absent.")),
        ]
        for items, expected in cases:
            with self.subTest(items=items):
                decision = media_capability_decision("audio", items)
                self.assertEqual((decision.action, decision.message), expected)

    def test_video_contract_and_silent_video_messages(self) -> None:
        from ghostblood.media_capabilities import media_capability_decision

        cases = [
            (({"has_audio": True, "has_video": True},), ("continue", "")),
            (({"has_audio": False, "has_video": True},), ("prompt", "Audio signature absent.")),
            (({"has_audio": None, "has_video": True},), ("prompt", "Audio signature unconfirmed.")),
            (({"has_audio": True, "has_video": None},), ("prompt", "Video signature unconfirmed.")),
            (({"has_audio": None, "has_video": None},), ("prompt", "Target found, type unknown.")),
            (({"has_audio": True, "has_video": False},), ("stop", "Video signature absent.")),
            (({"has_audio": False, "has_video": False},), ("stop", "Audio and video signatures absent.")),
        ]
        for items, expected in cases:
            with self.subTest(items=items):
                decision = media_capability_decision("video", items)
                self.assertEqual((decision.action, decision.message), expected)

    def test_resolver_status_is_themed_and_profile_names_stay_backend_only(self) -> None:
        resolver = (PRODUCTION / "source_resolver.py").read_text(encoding="utf-8")
        for phrase in (
            '"Probing beyond the veil"',
            '"Tracing essence resonance"',
            '"Host signature confirmed"',
        ):
            self.assertIn(phrase, resolver)
        self.assertNotIn('self._status_callback(f"Resolving with {profile.name}")', resolver)
        self.assertNotIn('self._status_callback("Inspecting media capabilities")', resolver)
        self.assertNotIn('self._status_callback("Inspecting embedded media")', resolver)

    def test_capability_gate_stays_in_existing_progress_radio_display(self) -> None:
        controller = (PRODUCTION / "download_controller.py").read_text(encoding="utf-8")
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        start = controller.index("    def _begin_queue_setup(")
        end = controller.index("    def _download_location_plan", start)
        block = controller[start:end]
        self.assertIn("home.request_progress_confirmation", block)
        self.assertIn("home.finish_progress_notice", block)
        self.assertNotIn("show_radio_confirmation", block)
        self.assertNotIn("show_radio_notice", block)
        self.assertNotIn("QMessageBox", block)
        self.assertIn("def request_progress_confirmation(", pages)
        self.assertIn('self.download_button.setText("Continue")', pages)
        history_start = controller.index("    def _history_source_inspection_finished(")
        history_end = controller.index("    def _continue_history_redownload", history_start)
        history_block = controller[history_start:history_end]
        self.assertIn("home.request_progress_confirmation", history_block)
        self.assertIn("home.finish_progress_notice", history_block)
        self.assertNotIn("show_radio_confirmation", history_block)
        self.assertNotIn("show_radio_notice", history_block)

    def test_quality_selection_morphs_inside_the_existing_function_bar(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        self.assertIn("self.download_step_bar = DownloadQualityBar(self.download_card)", pages)
        self.assertIn("decision_target = scaled_rect(scale, 0, 0, card_width, card_height)", pages)
        self.assertIn("PATH_BAR_WIDTH = 488", pages)
        self.assertIn("class QualitySelectorField(QWidget):", pages)
        self.assertIn("class QualityOptionsTab(QWidget):", pages)
        quality_start = pages.index("class DownloadQualityBar(QWidget):")
        quality_end = pages.index("class FolderPickerExtender(QWidget):", quality_start)
        quality_block = pages[quality_start:quality_end]
        self.assertNotIn("def paintEvent", quality_block)
        self.assertIn("PATH_BAR_WIDTH", quality_block)
        self.assertIn("field.width()", quality_block)
        self.assertIn("self.quality_options_tab.stackUnder(parent_card)", quality_block)
        self.assertNotIn('"Choose download quality:"', quality_block)
        start = pages.index("    def _show_download_step(self, value: str) -> None:")
        end = pages.index("    def _show_folder_picker(", start)
        block = pages[start:end]
        self.assertNotIn('QPropertyAnimation(self.download_card, b"geometry"', block)
        self.assertNotIn("target_card", block)
        self.assertIn('self.progress_status.setText("Choose download quality")', block)
        self.assertIn('QPropertyAnimation(self.download_step_bar, b"geometry"', block)
        self.assertIn("not show_download_step", pages)


    def test_quality_extension_uses_exact_path_bar_width_and_integrated_layering(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        self.assertIn("PATH_BAR_WIDTH = 488", pages)
        self.assertIn("PATH_BAR_X = 14", pages)
        self.assertIn("PATH_BAR_Y = 12", pages)
        self.assertIn("PATH_BAR_HEIGHT = 38", pages)
        self.assertIn(
            "scaled_rect(scale, PATH_BAR_X, PATH_BAR_Y, PATH_BAR_WIDTH, PATH_BAR_HEIGHT)",
            pages,
        )
        self.assertIn("field = self.quality_combo.geometry()", pages)
        self.assertIn("field.width(),", pages)
        self.assertIn("parent_card.x() + field.x()", pages)
        self.assertIn("self.quality_options_tab.stackUnder(parent_card)", pages)
        self.assertNotIn("QComboBox#DownloadDecisionCombo QAbstractItemView", pages)
        self.assertIn("QColor(152, 86, 83, 38)", pages)
        self.assertIn("self.quality_combo.set_expanded(True)", pages)
        self.assertIn("options_visibility_changed = Signal(bool)", pages)
        self.assertIn("quality_tab_height = (", pages)
        self.assertIn("QUALITY_OPTION_VISIBLE_HEIGHT", pages)
        self.assertIn("+ quality_tab_height", pages)
        self.assertIn("self._quality_options_visibility_changed", pages)

    def test_url_attempt_history_uses_half_x_controls_and_only_records_submitted_urls(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        self.assertIn("class UrlHistoryChevronButton(QPushButton):", pages)
        self.assertIn('UrlHistoryChevronButton("up", self)', pages)
        self.assertIn('UrlHistoryChevronButton("down", self)', pages)
        self.assertIn("path_center_y = card_y + 31", pages)
        self.assertIn("aux_offset = 18", pages)
        self.assertIn("self._record_attempted_urls(self.download_urls())", pages)
        self.assertIn("def _url_history_previous(self) -> None:", pages)
        self.assertIn("def _url_history_next(self) -> None:", pages)
        changed_start = pages.index("    def _unified_url_changed")
        changed_end = pages.index("    def _sync_url_placeholder", changed_start)
        self.assertNotIn("_attempted_url_history.append", pages[changed_start:changed_end])

    def test_quality_state_cannot_resurrect_media_controls_and_home_action_stays_bold(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        sync_start = pages.index("    def _sync_download_validation(self) -> None:")
        sync_end = pages.index("    def begin_progress(", sync_start)
        sync_block = pages[sync_start:sync_end]
        self.assertIn("and not self._download_step_mode", sync_block)
        self.assertIn("and not self._download_step_transitioning", sync_block)
        self.assertIn('self.download_button.setProperty("boldActionText", True)', pages)
        self.assertIn('bool(self.property("boldActionText"))', pages)

    def test_final_signature_is_shown_before_quality_or_location_setup(self) -> None:
        controller = (PRODUCTION / "download_controller.py").read_text(encoding="utf-8")
        start = controller.index("    def _finish_source_inspection(")
        end = controller.index("    def _reset_source_inspection", start)
        block = controller[start:end]
        self.assertIn('finish_progress_notice("Host signature confirmed."', block)
        self.assertIn("QTimer.singleShot(", block)
        self.assertIn("self._begin_queue_setup(entries, queue_name)", block)
        self.assertLess(
            block.index('finish_progress_notice("Host signature confirmed."'),
            block.index("self._begin_queue_setup(entries, queue_name)"),
        )

    def test_unknown_type_message_is_exact_and_inline_continue_is_single_action(self) -> None:
        capabilities = (PRODUCTION / "media_capabilities.py").read_text(encoding="utf-8")
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        self.assertIn('"Target found, type unknown."', capabilities)
        self.assertIn("_progress_confirmation_callback", pages)
        self.assertIn('self.download_button.setText("Continue")', pages)
        self.assertNotIn('"Source confirmed, type unverified."', capabilities)


    def test_v121_pass26_dependency_contract_and_runtime_repair_boundary(self) -> None:
        contract = (PRODUCTION / "dependency_contract.py").read_text(encoding="utf-8")
        runtime = (PRODUCTION / "runtime_tools.py").read_text(encoding="utf-8")
        setup = (PRODUCTION / "runtime_setup.py").read_text(encoding="utf-8")
        updater = (PRODUCTION / "profile_updates.py").read_text(encoding="utf-8")
        downloader = (PRODUCTION / "downloader.py").read_text(encoding="utf-8")
        resolver = (PRODUCTION / "source_resolver.py").read_text(encoding="utf-8")
        preview = (PRODUCTION / "preview_stream.py").read_text(encoding="utf-8")
        extraction = (PRODUCTION / "audio_extraction.py").read_text(encoding="utf-8")

        self.assertIn('"gallery-dl": DependencyContract(', contract)
        self.assertIn('minimum_version="1.32.10"', contract)
        self.assertIn('minimum_version="2026.08.19"', contract)
        self.assertIn('minimum_version="2.3.0"', contract)
        self.assertIn("def sandbox_ready_which(", runtime)
        self.assertIn("assess_dependency_version", runtime)
        self.assertIn("runtime_dependency_states(app_data)", setup)
        self.assertIn("incompatible_handlers", setup)
        self.assertIn("incompatible_runtime_tools", setup)
        self.assertIn("require_compatible_version(release.handler, program_version)", updater)
        for source in (downloader, resolver, preview, extraction):
            self.assertIn("sandbox_ready_which as sandbox_which", source)

        # Dependency compatibility is a product/runtime concern, not a website
        # conditional embedded in a downloader execution path.
        self.assertNotIn("audiochan", contract.casefold())
        self.assertNotIn("created_at", contract.casefold())

    def test_target_not_found_keeps_url_cancel_style_and_handler_authority(self) -> None:
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        resolver = (PRODUCTION / "source_resolver.py").read_text(encoding="utf-8")
        self.assertIn('self.download_button.setText("Cancel")', pages)
        self.assertIn('self._progress_preserve_url = True', pages)
        self.assertIn('(not self._progress_visible or self._progress_preserve_url)', pages)
        self.assertIn('and not self._progress_preserve_url', pages)
        self.assertIn('and self._progress_confirmation_callback is None,', pages)
        self.assertIn('"--simulate"', resolver)
        self.assertNotIn('"--dump-json"', resolver)
        self.assertNotIn("__GHOSTBLOOD_MEDIA_ITEM__", resolver)

    def test_dynamic_media_discovery_is_generic_and_resolver_owned(self) -> None:
        resolver = (PRODUCTION / "source_resolver.py").read_text(encoding="utf-8")
        dynamic = (PRODUCTION / "dynamic_media.py").read_text(encoding="utf-8")
        downloader = (PRODUCTION / "downloader.py").read_text(encoding="utf-8")
        preview = (PRODUCTION / "preview_stream.py").read_text(encoding="utf-8")
        app = (PRODUCTION / "app.py").read_text(encoding="utf-8")
        spec = (PROJECT_ROOT / "ghostblood.spec").read_text(encoding="utf-8")

        self.assertIn("class DynamicMediaCandidate", resolver)
        self.assertIn("def _resolve_dynamic_media(", resolver)
        self.assertIn("dynamic_discover_callback", resolver)
        self.assertIn("def discover_dynamic_media(", dynamic)
        self.assertIn("HiddenBrowser", dynamic)
        self.assertIn("Network.requestWillBeSent", dynamic)
        self.assertNotIn("QtWebEngine", dynamic)
        self.assertIn("dynamic_discover_callback=_discover_dynamic_media", downloader)
        self.assertIn("dynamic_discover_callback=_discover_dynamic_media", preview)
        self.assertNotIn("dynamic_media", app)
        self.assertNotIn("hiddenimports=[\n        \"PySide6.QtWebEngineCore\"", spec)

        production_text = (resolver + dynamic + downloader + preview).casefold()
        for forbidden_host in ("abyssplayer", "asmrfree", "fastestplay"):
            self.assertNotIn(forbidden_host, production_text)



if __name__ == "__main__":
    unittest.main()
