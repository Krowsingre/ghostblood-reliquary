from __future__ import annotations

import ast
import unittest
from pathlib import Path

from ghostblood.profiles import DownloadProfile
from ghostblood.source_resolver import ResolutionState, _ytdlp_result


ROOT = Path(__file__).resolve().parents[1]


class DownloadSetupRefinementTests(unittest.TestCase):
    def test_ytdlp_inspection_preserves_uploader_for_predownload_artist_choice(self) -> None:
        profile = DownloadProfile(
            id="yt-dlp",
            name="yt-dlp",
            handler="yt-dlp",
        )
        result = _ytdlp_result(
            profile=profile,
            original_url="https://example.test/watch?v=1",
            payload={
                "title": "Track",
                "uploader": "Known Artist",
                "url": "https://media.example.test/file.mp4",
            },
            checked=("yt-dlp",),
            diagnostics=(),
        )
        self.assertTrue(result.success)
        self.assertEqual(result.state, ResolutionState.DOWNLOADABLE)
        self.assertEqual(result.artist_name, "Known Artist")

    def test_update12_gallery_progress_uses_machine_readable_newline_records(self) -> None:
        source = (ROOT / "ghostblood" / "downloader.py").read_text(encoding="utf-8")
        self.assertIn('"downloader.progress=0.0"', source)
        self.assertIn('def _gallery_output_mode_option() -> str:', source)
        self.assertIn('"progress-total": f"{_GALLERY_PROGRESS_PREFIX}', source)
        self.assertIn('"progress": f"{_GALLERY_PROGRESS_UNKNOWN_PREFIX}', source)
        self.assertIn('f"output.mode={output_mode}"', source)
        self.assertIn('output.stdout={"line_buffering":true,"write_through":true}', source)
        self.assertIn('output.stderr={"line_buffering":true,"write_through":true}', source)
        self.assertNotIn('"output.mode=terminal"', source)
        self.assertNotIn('"output.progress=true"', source)

    def test_update12_gallery_progress_enters_downloading_only_after_transfer(self) -> None:
        source = (ROOT / "ghostblood" / "downloader.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        worker = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "DownloadWorker"
        )
        parser = next(
            node for node in worker.body
            if isinstance(node, ast.FunctionDef) and node.name == "_parse_gallery_progress"
        )
        parser_source = ast.get_source_segment(source, parser) or ""
        self.assertIn('self._emit_progress("Connecting to media"', parser_source)
        self.assertIn('transfer_started = bool((downloaded or 0) > 0', parser_source)
        self.assertIn('emitted_stage = stage if transfer_started else "Connecting to media"', parser_source)
        self.assertIn('downloaded_bytes=downloaded', parser_source)
        self.assertIn('total_bytes=total', parser_source)

    def test_update12_gallery_byte_parser_and_ytdlp_byte_fallback_are_present(self) -> None:
        source = (ROOT / "ghostblood" / "downloader.py").read_text(encoding="utf-8")
        self.assertIn('def _gallery_formatted_bytes(value: str) -> int | None:', source)
        self.assertIn('1000 ** powers[suffix]', source)
        self.assertIn('if percent is None and downloaded is not None and total:', source)
        self.assertIn('percent = (downloaded / total) * 100.0', source)

    def test_update12_downloader_status_is_pretransfer_until_real_progress(self) -> None:
        source = (ROOT / "ghostblood" / "downloader.py").read_text(encoding="utf-8")
        gallery = source.split("def _download_gallery_dl_standard", 1)[1]
        self.assertIn('self._emit_progress("Locating media")', gallery)
        self.assertIn('self._emit_progress("Locating source media")', gallery)
        ytdlp = source.split("def _download_ytdlp", 1)[1].split("def _parse_generic_progress", 1)[0]
        self.assertIn('self._emit_progress("Locating media")', ytdlp)

    def test_pass4_successful_download_reconciles_inside_staging_then_publishes(self) -> None:
        source = (ROOT / "ghostblood" / "downloader.py").read_text(encoding="utf-8")
        self.assertIn("result = self._reconcile_completed_output(result)", source)
        self.assertIn("def _reconcile_completed_output(self, result: DownloadResult)", source)
        self.assertIn("root = self._staging_root", source)
        self.assertIn("result = self._publish_completed_output(result)", source)
        self.assertIn("def _publish_completed_output(self, result: DownloadResult)", source)
        self.assertNotIn("resolved in self._destination_before", source)

    def test_location_plan_carries_unknown_artist_and_filename_state(self) -> None:
        controller = (ROOT / "ghostblood" / "download_controller.py").read_text(encoding="utf-8")
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        location = (ROOT / "ghostblood" / "download_location.py").read_text(encoding="utf-8")
        self.assertIn("def _download_location_plan", controller)
        self.assertIn("detected_artist=detected_artist", controller)
        self.assertIn("artist_information_missing=artist_information_missing", controller)
        self.assertIn("original_filename=original_filename", controller)
        self.assertIn("item.artist_override =", controller)
        self.assertIn("item.filename_override =", controller)
        self.assertIn("artist_missing", location)
        self.assertIn("Artist information not found", pages)
        self.assertIn("Rename file (optional", pages)

    def test_pass24_location_stage_cannot_be_bypassed_by_legacy_setting(self) -> None:
        controller = (ROOT / "ghostblood" / "download_controller.py").read_text(encoding="utf-8")
        tree = ast.parse(controller)
        workflow = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "DownloadWorkflowMixin"
        )
        quality_selected = next(
            node for node in workflow.body
            if isinstance(node, ast.FunctionDef) and node.name == "_download_quality_selected"
        )
        method_source = ast.get_source_segment(controller, quality_selected) or ""
        self.assertIn("home.begin_download_location_step", method_source)
        self.assertNotIn("downloads/ask_each_time", method_source)
        self.assertNotIn("_complete_inline_download_setup", method_source)
        self.assertNotIn("_ensure_download_destination", method_source)

    def test_pass24_legacy_folder_confirmation_toggle_is_removed_from_runtime(self) -> None:
        production = "\n".join(
            (ROOT / relative).read_text(encoding="utf-8")
            for relative in (
                "ghostblood/download_controller.py",
                "ghostblood/preferences.py",
                "ghostblood/window.py",
            )
        )
        self.assertNotIn("downloads/ask_each_time", production)
        self.assertNotIn("Confirm Download Folder", production)
        self.assertIn("Default Download Folder", production)


    def test_pass25_location_confirm_submits_one_plan_object(self) -> None:
        controller = (ROOT / "ghostblood" / "download_controller.py").read_text(encoding="utf-8")
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        self.assertIn("home.begin_download_location_step(plan)", controller)
        self.assertIn("def _download_location_selected(self, plan: object)", controller)
        self.assertIn("download_location_selected = Signal(object)", pages)
        self.assertIn("selection_confirmed = Signal(object)", pages)
        self.assertNotIn("download_location_selected = Signal(str, str, str)", pages)


    def test_pass29_native_gate_exercises_production_window_location_workflow(self) -> None:
        native = (ROOT / "tests" / "test_windows_shell_browser_native.py").read_text(encoding="utf-8")
        self.assertIn("class _NativeWorkflowWindow(GhostbloodWindow)", native)
        self.assertIn("window._continue_queue_setup([entry], \"Single item\")", native)
        self.assertIn("window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)", native)
        self.assertIn("browser.native_view_available", native)
        self.assertIn("_capture_browser_region", native)
        self.assertIn("_pixel_change_ratio", native)
        self.assertIn("home.folder_picker._confirm()", native)


    def test_update5_history_rows_are_explicitly_shown_after_live_refresh(self) -> None:
        preferences = (ROOT / "ghostblood" / "preferences.py").read_text(encoding="utf-8")
        tree = ast.parse(preferences)
        refresh = next(
            node for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "refresh_history"
        )
        refresh_source = ast.get_source_segment(preferences, refresh) or ""
        self.assertIn("row.hide()", refresh_source)
        self.assertIn("row.show()", refresh_source)


if __name__ == "__main__":
    unittest.main()
