from __future__ import annotations

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class RadioExtenderCenteringContractTests(unittest.TestCase):
    def test_plus_gap_is_single_mirrored_contract(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        self.assertIn("FUNCTION_BAR_AUXILIARY_GAP = 6", pages)
        self.assertIn("card_x + card_width + FUNCTION_BAR_AUXILIARY_GAP", pages)
        self.assertIn("14 - radio_shift", pages)
        self.assertIn("98 - radio_shift", pages)
        self.assertIn("30 - radio_shift", pages)
        self.assertIn("card_x + 16 - self._radio_extender_shift_logical()", pages)

    def test_only_radio_derived_states_request_the_mirrored_shift(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        start = pages.index("    def _radio_extender_active(self) -> bool:")
        end = pages.index("    def _radio_extender_shift_logical", start)
        block = pages[start:end]
        for state in (
            "_external_radio_extender_active",
            "_application_confirmation_visible",
            "_invalid_url_active",
            "_invalid_url_retracting",
            "_password_status_active",
            "_password_status_retracting",
            "_progress_visible",
            "_download_step_mode",
            "_download_step_transitioning",
            "_completion_active",
            "_completion_transitioning",
        ):
            self.assertIn(state, block)
        self.assertNotIn("_music_player_requested", block)
        self.assertNotIn("_folder_picker_active", block)
        self.assertNotIn("_folder_picker_transitioning", block)

    def test_launch_handoff_targets_exact_idle_audio_anchor(self) -> None:
        app = (ROOT / "ghostblood" / "app.py").read_text(encoding="utf-8")
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        window = (ROOT / "ghostblood" / "window.py").read_text(encoding="utf-8")
        self.assertIn("home.prepare_launch_handoff()", window)
        self.assertIn("window.prepare_launch_overlay()", app)
        self.assertIn("home.launch_audio_radio_center_in(window)", app)
        self.assertIn("home.begin_launch_function_bar_expansion(finish_transition)", app)
        self.assertNotIn("home.set_external_radio_extender_active(True)", app)
        self.assertIn("return radio.mapTo(ancestor, local_center)", pages)

    def test_application_confirmation_reflows_home_anchor_when_opened_and_closed(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        start = pages.index("    def set_application_confirmation_visible")
        end = pages.index("    def function_radio_center_in", start)
        block = pages[start:end]
        self.assertIn("self.apply_scale(self._scale_factor)", block)


if __name__ == "__main__":
    unittest.main()
