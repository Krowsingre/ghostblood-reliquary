from __future__ import annotations

import ast
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
PRODUCTION = PROJECT_ROOT / "ghostblood"


class AppearanceAndMusicTests(unittest.TestCase):
    def test_only_permanent_ghostblood_appearance_remains(self) -> None:
        themes = (PRODUCTION / "themes.py").read_text(encoding="utf-8")
        app = (PRODUCTION / "app.py").read_text(encoding="utf-8")
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        production = themes + app + pages + window
        forbidden = (
            "ThemeChoice",
            "ThemeManager",
            "ThemeChoiceButton",
            "light_tokens",
            "dark_tokens",
            "zen_tokens",
            "KrowsingrePalette",
            "ThemeCard",
            '"--theme"',
            '"appearance/theme"',
        )
        for identifier in forbidden:
            self.assertNotIn(identifier, production)
        self.assertIn("class ThemeTokens", themes)
        self.assertIn("def ghostblood_tokens", themes)
        self.assertIn("self.appearance_tokens = ghostblood_tokens()", window)

    def test_preferences_no_longer_builds_hidden_theme_controls(self) -> None:
        preferences_source = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        tree = ast.parse(preferences_source)
        preferences = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "PreferencesPage"
        )
        init = next(
            node for node in preferences.body
            if isinstance(node, ast.FunctionDef) and node.name == "__init__"
        )
        arguments = [arg.arg for arg in init.args.args]
        self.assertNotIn("theme_choice", arguments)
        self.assertNotIn("theme_callback", arguments)
        for name in ("ghostblood_radio", "light_radio", "dark_radio", "zen_radio"):
            self.assertNotIn(name, preferences_source)

    def test_current_compact_music_player_is_the_only_music_ui(self) -> None:
        music = (PRODUCTION / "music.py").read_text(encoding="utf-8")
        pages = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        themes = (PRODUCTION / "themes.py").read_text(encoding="utf-8")
        production = music + pages + themes
        self.assertIn("class MusicControlButton", music)
        self.assertIn("class MusicTitleMarquee", music)
        self.assertIn("class MusicMiniPlayer", music)
        self.assertIn("MusicMiniPlayer(parent=self)", pages)
        forbidden = (
            "OstControlButton",
            "OstMarquee",
            "OstMiniPlayer",
            "MusicPanel",
            "AlbumCard",
            "MusicScroll",
            "MusicTrackScroll",
            "MusicPositionSlider",
            "MusicVolumeSlider",
            "musicOpen",
            "extensionOpen",
            "retract-to-pause",
        )
        for identifier in forbidden:
            self.assertNotIn(identifier, production)


    def test_music_progress_uses_continuous_clock_and_fractional_clipping(self) -> None:
        music = (PRODUCTION / "music.py").read_text(encoding="utf-8")
        self.assertIn("self._progress_timer.setInterval(16)", music)
        self.assertIn("Qt.TimerType.PreciseTimer", music)
        self.assertIn("monotonic()", music)
        self.assertIn("QRectF(float(text_x), 0.0, float(progress_width)", music)
        self.assertIn("QRectF(0.0, 0.0, float(progress_width)", music)
        self.assertNotIn("round(text_width * self._progress)", music)
        self.assertNotIn("round(self.width() * self._progress)", music)

    def test_packaged_music_library_is_preserved(self) -> None:
        ost = PROJECT_ROOT / "data" / "ost"
        tracks = sorted(ost.glob("*.mp3"))
        self.assertEqual(len(tracks), 13)
        self.assertTrue((ost / "the ghostblood reliquary - album cover.png").is_file())

    def test_window_and_application_use_static_appearance_contract(self) -> None:
        window_source = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        app_source = (PRODUCTION / "app.py").read_text(encoding="utf-8")
        tree = ast.parse(window_source)
        window_class = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "GhostbloodWindow"
        )
        init = next(
            node for node in window_class.body
            if isinstance(node, ast.FunctionDef) and node.name == "__init__"
        )
        self.assertEqual(
            [arg.arg for arg in init.args.args],
            ["self", "paths", "settings", "ready_handlers", "startup_progress"],
        )
        self.assertIn("window = GhostbloodWindow(paths, settings, ready_handlers=set())", app_source)
        self.assertIn("window.sync_ready_handlers(ready)", app_source)
        self.assertIn("window.prepare_launch_overlay()", app_source)
        self.assertNotIn("set_theme", window_source)
        self.assertNotIn("apply_theme", window_source)
        self.assertIn("def _apply_appearance", window_source)

    def test_background_motion_preserves_static_artwork_and_uses_overlays(self) -> None:
        window_source = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        chrome_source = (PRODUCTION / "chrome.py").read_text(encoding="utf-8")
        preferences_source = (PRODUCTION / "preferences.py").read_text(encoding="utf-8")
        self.assertIn("MOTION_CYCLE_SECONDS = 96.0", chrome_source)
        self.assertIn("def _paint_background_motion", chrome_source)
        self.assertIn("self._paint_background_motion(painter)", chrome_source)
        self.assertIn("ghostblood-home-background.png", window_source)
        self.assertIn("appearance/background_motion", window_source + preferences_source)
        self.assertIn("Background Motion", preferences_source)
        self.assertIn("self.background_motion_row = MinimalPreferenceRow", preferences_source)
        self.assertIn("self.background_motion_toggle = self.background_motion_row.toggle", preferences_source)
        self.assertIn("if not self._motion_timer.isActive()", chrome_source)
        self.assertIn("self.body.repaint()", window_source)
        self.assertIn("class PreferencesBackdrop", preferences_source)
        self.assertIn("def _paint_motion", preferences_source)
        self.assertIn("self.preferences_surface.set_motion_enabled(enabled)", preferences_source)
        self.assertIn("self.preferences_surface.repaint()", preferences_source)
        self.assertNotIn("self._background.transformed", chrome_source + window_source)

    def test_preferences_uses_approved_marble_including_title_bar(self) -> None:
        window_source = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        pages_source = (PRODUCTION / "pages.py").read_text(encoding="utf-8")
        self.assertIn("_ghostblood_preferences_background_path", window_source)
        self.assertIn("def _body_background_for_page", window_source)
        self.assertIn("def _sync_body_background_for_page", window_source)
        self.assertIn('if active_page == "preferences"', window_source)
        self.assertIn("self._sync_body_background_for_page(page_id)", window_source)
        self.assertIn("preferences_background_parchment.png", window_source + pages_source)

    def test_production_python_parses(self) -> None:
        for path in sorted(PRODUCTION.glob("*.py")):
            ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


if __name__ == "__main__":
    unittest.main()
