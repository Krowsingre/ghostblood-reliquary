from __future__ import annotations

from pathlib import Path
import unittest

from ghostblood.media_identity import (
    media_url_key,
    source_item_key,
    stable_metadata_identity,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class StableMediaIdentityTests(unittest.TestCase):
    def test_nested_media_file_id_survives_complete_direct_url_replacement(self) -> None:
        metadata = {
            "title": "Example",
            "audioFile": {"id": "media-123", "url": "https://old.invalid/a"},
        }
        first = source_item_key(
            original_url="https://gallery.test/a/permanent",
            resolver_method="gallery-dl",
            metadata=metadata,
            resolved_url="https://one.cdn.test/temporary/a.webm?token=old",
        )
        refreshed = source_item_key(
            original_url="https://gallery.test/a/permanent",
            resolver_method="gallery-dl",
            metadata={
                "title": "Renamed title",
                "audioFile": {"id": "media-123", "url": "https://new.invalid/b"},
            },
            resolved_url="https://two.cdn.test/different/path/b.webm?token=new",
        )
        self.assertTrue(first.startswith("v2:"))
        self.assertEqual(first, refreshed)

    def test_changed_media_file_id_changes_logical_identity(self) -> None:
        common = dict(
            original_url="https://gallery.test/a/permanent",
            resolver_method="gallery-dl",
            resolved_url="https://cdn.test/audio.webm?token=current",
        )
        first = source_item_key(metadata={"audioFile": {"id": "media-123"}}, **common)
        other = source_item_key(metadata={"audioFile": {"id": "media-999"}}, **common)
        self.assertNotEqual(first, other)

    def test_unrelated_nested_user_and_tag_ids_do_not_change_identity(self) -> None:
        first = stable_metadata_identity(
            {
                "audioFile": {"id": "media-123"},
                "user": {"id": "user-1"},
                "tags": [{"id": "tag-1"}],
            }
        )
        changed = stable_metadata_identity(
            {
                "audioFile": {"id": "media-123"},
                "user": {"id": "user-2"},
                "tags": [{"id": "tag-9"}],
            }
        )
        self.assertEqual(first, changed)
        self.assertEqual(first, (("audiofile.id", "media-123"),))

    def test_direct_url_hash_remains_only_a_fail_closed_fallback(self) -> None:
        old = media_url_key("https://cdn.test/a.webm?token=old")
        refreshed = media_url_key("https://cdn.test/a.webm?token=new")
        changed_path = media_url_key("https://cdn.test/b.webm?token=new")
        self.assertEqual(old, refreshed)
        self.assertNotEqual(old, changed_path)

    def test_identity_and_planning_production_code_has_no_site_specific_branch(self) -> None:
        production = "\n".join(
            (PROJECT_ROOT / "ghostblood" / name).read_text(encoding="utf-8")
            for name in ("media_identity.py", "source_resolver.py", "execution_plan.py", "downloader.py")
        ).casefold()
        self.assertNotIn("audiochan", production)


if __name__ == "__main__":
    unittest.main()
