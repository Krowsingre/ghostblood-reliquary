from pathlib import Path
import unittest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LAUNCH = PROJECT_ROOT / "ghostblood" / "launch.py"
APP = PROJECT_ROOT / "ghostblood" / "app.py"
PAGES = PROJECT_ROOT / "ghostblood" / "pages.py"


class LaunchFooterAndFilterTests(unittest.TestCase):
    def test_footer_disintegrates_then_reforms_as_home_version(self) -> None:
        text = LAUNCH.read_text(encoding="utf-8")
        self.assertIn("class FooterDisintegrationLabel(QLabel)", text)
        self.assertIn("def begin_footer_version_morph", text)
        self.assertIn("self.launch_bar.tagline.setParent(self)", text)
        self.assertIn("self.tagline.start_morph(FOOTER_VERSION", text)
        self.assertIn("disintegration_end = 0.48", text)
        self.assertIn("reformation_start = 0.50", text)
        self.assertIn("source_start = seed * 0.08", text)
        self.assertIn("target_start = reformation_start + seed * 0.09", text)
        self.assertIn("animation.setEasingCurve(QEasingCurve.Type.Linear)", text)
        self.assertNotIn("target_start = 0.30 + seed * 0.25", text)
        self.assertIn("self.launch_bar.tagline.complete_morph(", text)

    def test_footer_morph_begins_before_home_chrome_is_revealed(self) -> None:
        app = APP.read_text(encoding="utf-8")
        start = app.index("launch.begin_footer_version_morph()")
        reveal = app.index("window.reveal_launch_handoff_chrome()", start)
        self.assertLess(start, reveal)

        pages = PAGES.read_text(encoding="utf-8")
        self.assertIn("self.bottom_version.hide()", pages)
        self.assertIn("def reveal_launch_footer_version(self) -> None:", pages)
        reveal_home = app.index("home.reveal_launch_footer_version()")
        expand_home = app.index("home.begin_launch_function_bar_expansion", reveal_home)
        self.assertLess(reveal_home, expand_home)

    def test_progress_has_clipped_home_urlbar_filter_as_bottom_layer(self) -> None:
        text = LAUNCH.read_text(encoding="utf-8")
        marker = text.index("# Bottom-most launch-progress filter")
        empty_track = text.index("p.drawPixmap(0, 0, self._empty_track)", marker)
        block = text[marker:empty_track]
        self.assertLess(marker, empty_track)
        self.assertIn("QRectF(48.0, 18.0, 645.0, 69.0)", block)
        self.assertIn("p.setClipPath(filter_path)", block)
        self.assertIn("QColor(236, 233, 231, 252)", block)
        self.assertIn("QColor(223, 220, 218, 252)", block)
        self.assertNotIn('QColor("#985653")', block)


if __name__ == "__main__":
    unittest.main()
