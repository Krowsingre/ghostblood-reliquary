from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ghostblood.download_location import DownloadLocationPlan


class DownloadLocationPlanTests(unittest.TestCase):
    def test_single_item_preview_is_derived_from_one_plan(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            root = Path(temp_name)
            plan = DownloadLocationPlan(
                source_url="https://example.test/track",
                media_mode="audio",
                destination_directory=root,
                resolved_title="Original title",
                detected_artist="Detected Artist",
                original_filename="Original title",
                artist_name="Detected Artist",
                filename="Original title",
            )
            self.assertTrue(plan.filename_editable)
            self.assertFalse(plan.artist_missing)
            self.assertEqual(
                plan.output_preview_path,
                root / "Detected Artist" / "Original title",
            )

            edited = plan.with_metadata(
                artist_name="Edited Artist",
                filename="Edited title",
            )
            self.assertEqual(
                edited.output_preview_path,
                root / "Edited Artist" / "Edited title",
            )
            self.assertEqual(plan.artist_name, "Detected Artist")
            self.assertEqual(plan.filename, "Original title")

    def test_destination_update_preserves_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            plan = DownloadLocationPlan(
                source_url="https://example.test/track",
                media_mode="video",
                destination_directory=Path(first),
                artist_name="Artist",
                filename="Clip",
            )
            moved = plan.with_destination(second)
            self.assertEqual(moved.destination_directory, Path(second))
            self.assertEqual(moved.artist_name, "Artist")
            self.assertEqual(moved.filename, "Clip")
            self.assertEqual(moved.output_preview_path, Path(second) / "Artist" / "Clip")

    def test_multi_item_plan_never_accepts_one_filename(self) -> None:
        plan = DownloadLocationPlan(
            source_url="https://example.test/collection",
            media_mode="audio",
            destination_directory=Path.home(),
            item_count=3,
            artist_name="Collection Artist",
            filename="Ignored name",
        )
        self.assertFalse(plan.filename_editable)
        self.assertEqual(
            plan.output_preview_path,
            Path.home() / "Collection Artist",
        )
        edited = plan.with_metadata(filename="Still ignored")
        self.assertEqual(edited.filename, "")


    def test_mixed_known_artists_are_not_reported_as_missing_metadata(self) -> None:
        plan = DownloadLocationPlan(
            source_url="https://example.test/collection",
            media_mode="audio",
            destination_directory=Path.home(),
            item_count=2,
            detected_artist="",
            artist_information_missing=False,
        )
        self.assertFalse(plan.artist_missing)

    def test_preview_and_execution_share_windows_safe_components(self) -> None:
        plan = DownloadLocationPlan(
            source_url="https://example.test/track",
            media_mode="audio",
            destination_directory=Path("C:/Media"),
            artist_name="Artist/Name",
            filename="CON",
        )
        self.assertEqual(
            plan.output_preview_path,
            Path("C:/Media") / "Artist_Name" / "_CON",
        )



if __name__ == "__main__":
    unittest.main()
