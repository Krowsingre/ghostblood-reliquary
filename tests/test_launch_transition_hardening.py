from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class LaunchTransitionHardeningTests(unittest.TestCase):
    def test_launch_is_child_overlay_on_live_main_background(self) -> None:
        app = (ROOT / "ghostblood" / "app.py").read_text(encoding="utf-8")
        launch = (ROOT / "ghostblood" / "launch.py").read_text(encoding="utf-8")
        window = (ROOT / "ghostblood" / "window.py").read_text(encoding="utf-8")
        self.assertIn("window = GhostbloodWindow(paths, settings, ready_handlers=set())", app)
        self.assertIn("window.prepare_launch_overlay()", app)
        self.assertIn("host_window=window", app)
        self.assertIn("window.reveal_launch_handoff_chrome()", app)
        self.assertNotIn("window.setGeometry(launch.geometry())", app)
        self.assertIn("super().__init__(host_window)", launch)
        self.assertIn("self._shared_host_background", launch)
        self.assertIn("self.setGeometry(self._host_window.rect())", launch)
        self.assertIn("shared_background=self._shared_host_background", launch)
        self.assertIn("if not self._shared_host_background:", launch)
        window_show = app.index("window.show()")
        sync_host = app.index("launch.sync_to_host()", window_show)
        launch_show = app.index("launch.show()", sync_host)
        self.assertLess(window_show, sync_host)
        self.assertLess(sync_host, launch_show)
        activation = app.index("launch.activateWindow()", launch_show)
        self.assertGreater(activation, launch_show)
        self.assertNotIn("window.activateWindow()", app[launch_show:activation + len("launch.activateWindow()")])
        self.assertIn("def prepare_launch_overlay(self) -> None:", window)
        self.assertIn("self.body.show()", window)
        self.assertLess(
            app.index("window.reveal_launch_handoff_chrome()"),
            app.index("home.launch_audio_radio_center_in(window)"),
        )

    def test_launch_hover_is_clipped_to_native_button_path(self) -> None:
        launch = (ROOT / "ghostblood" / "launch.py").read_text(encoding="utf-8")
        self.assertIn("painter.setClipPath(self._surface_path())", launch)
        self.assertIn("CompositionMode_Screen", launch)
        self.assertNotIn(
            'painter.fillRect(self.rect().adjusted(8, 8, -8, -8), QColor("#A82F2A"))',
            launch,
        )

    def test_launch_tagline_maps_to_home_footer_in_small_caps(self) -> None:
        launch = (ROOT / "ghostblood" / "launch.py").read_text(encoding="utf-8")
        self.assertIn('self.tagline.setObjectName("LaunchTagline")', launch)
        self.assertIn("small_caps=True", launch)
        self.assertIn("def _home_footer_geometry", launch)
        self.assertIn("version_label.mapTo(self._host_window", launch)
        self.assertIn("self.tagline.setGeometry(self._home_footer_geometry())", launch)
        self.assertNotIn("self._scaled_rect(160, 221, 400, 18)", launch)

    def test_reliquary_subtitle_uses_cleaned_q_mask(self) -> None:
        launch = (ROOT / "ghostblood" / "launch.py").read_text(encoding="utf-8")
        self.assertIn('self.asset_root / "subtitle_mask_v4.png"', launch)
        self.assertTrue((ROOT / "data" / "launch" / "v2" / "subtitle_mask_v4.png").is_file())

    def test_home_remeasures_live_targets_after_first_show_and_before_expansion(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        self.assertIn("def _capture_launch_handoff_targets(self) -> None:", pages)
        self.assertIn("def refresh_launch_handoff_targets(self) -> None:", pages)
        block_start = pages.index("    def begin_launch_function_bar_expansion(")
        block_end = pages.index("    def set_functional_secret_bits", block_start)
        block = pages[block_start:block_end]
        self.assertIn("self._capture_launch_handoff_targets()", block)
        self.assertIn('expansion = QPropertyAnimation(self.download_card, b"geometry", self)', block)

    def test_launch_and_home_use_same_selected_radio_renderer(self) -> None:
        function_bar = (ROOT / "ghostblood" / "function_bar.py").read_text(encoding="utf-8")
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        launch = (ROOT / "ghostblood" / "launch.py").read_text(encoding="utf-8")
        self.assertIn("def paint_media_choice_radio_node(", function_bar)
        self.assertIn("def media_choice_radio_metrics(", function_bar)
        self.assertIn("paint_media_choice_radio_node(", pages)
        self.assertIn("paint_media_choice_radio_node(", launch)
        self.assertIn("media_choice_radio_metrics(self._scale_factor)", pages)
        self.assertIn("media_choice_radio_metrics(self._scale)", launch)

    def test_first_collapse_keeps_background_stationary_and_collapses_components_into_button(self) -> None:
        launch = (ROOT / "ghostblood" / "launch.py").read_text(encoding="utf-8")
        self.assertIn("shellOpacity = Property(float, shell_opacity, set_shell_opacity)", launch)
        self.assertIn('shell_fade = QPropertyAnimation(self.launch_bar, b"shellOpacity", collapse)', launch)
        self.assertIn("self.launch_bar.collapsible_widgets()", launch)
        self.assertIn("geometry.setEndValue(button_target_in_bar)", launch)
        self.assertNotIn('shell_collapse = QPropertyAnimation(self.launch_bar, b"geometry", collapse)', launch)
        collapsible_start = launch.index("    def collapsible_widgets(self)")
        collapsible_end = launch.index("    def transition_effects", collapsible_start)
        self.assertIn("self.progress_bar", launch[collapsible_start:collapsible_end])

    def test_button_becomes_radio_only_after_contracting_to_radio_geometry(self) -> None:
        launch = (ROOT / "ghostblood" / "launch.py").read_text(encoding="utf-8")
        self.assertIn("contract.finished.connect(become_selected_radio)", launch)
        self.assertNotIn("collapse_hold.finished.connect(become_selected_radio)", launch)

    def test_launch_flavor_ellipsis_is_mirrored_and_footer_is_runtime_mapped(self) -> None:
        source = (ROOT / "ghostblood" / "launch.py").read_text(encoding="utf-8")
        self.assertIn("Matching right- and left-side groups", source)
        self.assertIn("Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter", source)
        self.assertIn("def _home_footer_geometry", source)
        self.assertIn("version_label.mapTo(self._host_window", source)
        self.assertIn("self.tagline.setGeometry(self._home_footer_geometry())", source)

    def test_launch_button_surface_is_native_antialiased_geometry(self) -> None:
        source = (ROOT / "ghostblood" / "launch.py").read_text(encoding="utf-8")
        self.assertIn("def _surface_path", source)
        self.assertIn("def _paint_native_surface", source)
        self.assertIn("painter.setClipPath(self._surface_path())", source)
        self.assertNotIn("painter.drawPixmap(self.rect(), self._surface)", source)


if __name__ == "__main__":
    unittest.main()
