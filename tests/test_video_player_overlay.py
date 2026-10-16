from __future__ import annotations

import ast
import hashlib
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PRODUCTION = ROOT / "ghostblood"


class VideoPlayerOverlayTests(unittest.TestCase):
    def test_player_uses_qgraphics_video_item_and_transient_overlay(self) -> None:
        source = (PRODUCTION / "video_player.py").read_text(encoding="utf-8")
        self.assertIn("class GraphicsVideoCanvas(QWidget)", source)
        self.assertIn("QGraphicsVideoItem()", source)
        self.assertIn("self.player.setVideoOutput(self.video_widget.video_item)", source)
        self.assertNotIn("QVideoWidget", source)
        self.assertNotIn("QVideoSink(self)", source)
        self.assertIn("CONTROL_HIDE_DELAY_MS = 2500", source)
        self.assertIn("self.controls = MediaControlsOverlay(self.video_widget)", source)
        self.assertIn("surface.pointer_moved.connect(self._show_controls_from_motion)", source)
        self.assertIn("self.controls.video_clicked.connect(self.toggle_playback)", source)
        self.assertIn("self._controls_hide_timer.timeout.connect(self._hide_controls_if_idle)", source)

    def test_selected_control_concept_is_structurally_represented(self) -> None:
        source = (PRODUCTION / "video_player.py").read_text(encoding="utf-8")
        self.assertIn('self.control_capsule.setObjectName("MediaControlCapsule")', source)
        self.assertIn('self.position_slider.setObjectName("MediaPositionSlider")', source)
        self.assertIn('self.elapsed_label = QLabel("0:00", self.controls)', source)
        self.assertIn('self.duration_label = QLabel("0:00", self.controls)', source)
        self.assertNotIn('MediaPlayerEmblem', source)
        self.assertNotIn('self.emblem_label', source)
        self.assertIn('self.previous_button.clicked.connect(lambda: self._seek_relative(-10_000))', source)
        self.assertIn('self.next_button.clicked.connect(lambda: self._seek_relative(10_000))', source)
        self.assertIn('self.volume_button.clicked.connect(self.toggle_mute)', source)
        self.assertIn('self.mini_button.clicked.connect(self.toggle_mini_player)', source)
        self.assertIn('self.fullscreen_button.clicked.connect(self.toggle_fullscreen)', source)

    def test_locked_player_assets_are_packaged_and_loaded(self) -> None:
        source = (PRODUCTION / "video_player.py").read_text(encoding="utf-8")
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        asset_root = ROOT / "data" / "player"
        expected = {
            "media_play.png",
            "media_pause.png",
            "media_previous.png",
            "media_next.png",
            "media_volume.png",
            "media_mute.png",
            "media_mini.png",
            "media_fullscreen.png",
        }
        self.assertTrue(expected.issubset({p.name for p in asset_root.glob("*.png")}))
        self.assertTrue((asset_root / "locked_player_reference.png").is_file())
        self.assertTrue((asset_root / "locked_control_reference.png").is_file())
        self.assertTrue((asset_root / "locked_player_assets.json").is_file())
        self.assertIn('root = Path(asset_root) / "player"', source)
        for name in expected:
            self.assertIn(name, source)
        self.assertIn('self.pages["player"].configure_visual_assets(self.paths.packaged_data)', window)



    def test_locked_asset_manifest_matches_packaged_artwork(self) -> None:
        asset_root = ROOT / "data" / "player"
        manifest = json.loads((asset_root / "locked_player_assets.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["reference_surface"], {"width": 1468, "height": 795})
        for name, metadata in manifest["assets"].items():
            payload = (asset_root / name).read_bytes()
            self.assertEqual(hashlib.sha256(payload).hexdigest(), metadata["sha256"])

    def test_locked_concept_geometry_drives_player_layout(self) -> None:
        source = (PRODUCTION / "video_player.py").read_text(encoding="utf-8")
        self.assertIn("CONCEPT_SURFACE_WIDTH = 1468.0", source)
        self.assertIn("CONCEPT_SURFACE_HEIGHT = 795.0", source)
        self.assertIn("self.media_title.setGeometry(*rect(40, 38, 650, 92))", source)
        self.assertIn("capsule_rect = rect(392, 570, 684, 98)", source)
        self.assertIn("self.position_slider.setGeometry(*rect(55, 704, 1358, 24))", source)
        self.assertNotIn("emblem_rect", source)
        self.assertNotIn("media_emblem.png", source)
        layout = source.split("def _layout_controls_for_surface", 1)[1].split("def _layout_mini_player_controls", 1)[0]
        self.assertNotIn("visual_scale = self._scale", layout)
        self.assertIn("width / self.CONCEPT_SURFACE_WIDTH", layout)
        self.assertIn("height / self.CONCEPT_SURFACE_HEIGHT", layout)

    def test_player_never_substitutes_standard_qt_media_icons(self) -> None:
        source = (PRODUCTION / "video_player.py").read_text(encoding="utf-8")
        self.assertNotIn("QStyle.StandardPixmap.SP_Media", source)
        self.assertNotIn("standardIcon(", source)

    def test_video_click_is_playback_not_control_reveal(self) -> None:
        source = (PRODUCTION / "video_player.py").read_text(encoding="utf-8")
        view_block = source.split("class InteractiveVideoView", 1)[1].split("class GraphicsVideoCanvas", 1)[0]
        overlay_block = source.split("class MediaControlsOverlay", 1)[1].split("class MediaFullscreenWindow", 1)[0]
        self.assertIn("self.video_clicked.emit()", view_block)
        self.assertNotIn("_show_controls", view_block)
        self.assertIn("self.video_clicked.emit()", overlay_block)
        self.assertNotIn("_show_controls", overlay_block)

    def test_navigation_stays_hover_only_and_graphics_video_needs_no_cutout(self) -> None:
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        chrome = (PRODUCTION / "chrome.py").read_text(encoding="utf-8")
        player = (PRODUCTION / "video_player.py").read_text(encoding="utf-8")
        self.assertIn("self.window_ref._set_player_navigation_clearance(target.height())", chrome)
        self.assertIn("self.window_ref._set_player_navigation_clearance(0)", chrome)
        self.assertIn("player.set_navigation_clearance(height)", window)
        self.assertIn("graphics video composes normally under navigation", player)
        menu_press = chrome.split("class TitleControlButton", 1)[1]
        menu_press = menu_press.split("def mouseReleaseEvent", 1)[0]
        menu_press = menu_press.rsplit("def mousePressEvent(self, event: QMouseEvent) -> None:", 1)[1]
        self.assertIn("if self.control_type == self.MENU:", menu_press)
        self.assertIn("event.accept()", menu_press)
        self.assertNotIn("toggle_navigation_menu", menu_press)

    def test_fullscreen_and_mini_switch_video_output_without_restarting_player(self) -> None:
        source = (PRODUCTION / "video_player.py").read_text(encoding="utf-8")
        self.assertIn("def _switch_video_output(self, surface: GraphicsVideoCanvas) -> None:", source)
        self.assertIn("player.setVideoOutput(surface.video_item)", source)
        self.assertIn("self._switch_video_output(self.mini_window.video_widget)", source)
        self.assertIn("self._switch_video_output(self.fullscreen_window.video_widget)", source)
        self.assertIn("QTimer.singleShot(0, host.hide)", source)
        self.assertIn("self._restore_host_window()", source)
        self.assertNotIn("host.showMinimized()", source)

    def test_mini_player_keeps_opacity_pin_drag_and_return(self) -> None:
        source = (PRODUCTION / "video_player.py").read_text(encoding="utf-8")
        self.assertIn("class MediaMiniPlayerWindow(QWidget)", source)
        self.assertIn("self.opacity_slider.setRange(35, 100)", source)
        self.assertIn("self.mini_window.setWindowOpacity(value / 100.0)", source)
        self.assertIn("Qt.WindowType.WindowStaysOnTopHint", source)
        self.assertIn("self.move(self._drag_origin + delta)", source)
        self.assertIn('"Return to Reliquary" if self._presentation_mode == self.MODE_MINI', source)

    def test_detached_video_survives_main_gui_navigation(self) -> None:
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        self.assertIn("if not player_page.is_detached()", window)
        self.assertIn("player_page.unload()", window)
        self.assertIn('lambda: self.show_page("player")', window)

    def test_f11_controls_fullscreen_while_escape_returns_player_home(self) -> None:
        window = (PRODUCTION / "window.py").read_text(encoding="utf-8")
        self.assertIn("and player_page.fullscreen_open", window)
        self.assertIn("key == Qt.Key.Key_F11", window)
        self.assertIn("player_page.exit_fullscreen()", window)
        self.assertIn("player_page.toggle_fullscreen()", window)
        self.assertIn('if self._current_page_id != "home":', window)
        self.assertIn("self.show_home()", window)

    def test_production_python_parses(self) -> None:
        ast.parse((PRODUCTION / "video_player.py").read_text(encoding="utf-8"))
        ast.parse((PRODUCTION / "window.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
