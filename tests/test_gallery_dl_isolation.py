"""gallery-dl isolation and item identity (plan v9 Phase 4, GB-014, GB-015).

GB-014: every gallery-dl command line ignores the user's own config files
(``--config-ignore``, present in gallery-dl 1.32.10, the minimum version).
GB-015: fixtures for item identity. No collision that the existing fallback
misses was found, so the identity code is unchanged (the plan says change
only after a fixture shows one).
"""
from __future__ import annotations

import ast
import unittest
from pathlib import Path

from ghostblood.media_identity import source_item_key

ROOT = Path(__file__).resolve().parents[1] / "ghostblood"


def _gallery_argv_lists(path: Path) -> list[ast.List]:
    """Every list literal that starts a gallery-dl command (has "--no-input")."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.List) and any(
            isinstance(e, ast.Constant) and e.value == "--no-input" for e in node.elts
        ):
            found.append(node)
    return found


class ConfigIgnoreTests(unittest.TestCase):
    def test_every_gallery_dl_command_ignores_user_config(self) -> None:
        total = 0
        for name in ("downloader.py", "source_resolver.py", "preview_stream.py"):
            for argv in _gallery_argv_lists(ROOT / name):
                values = [e.value for e in argv.elts if isinstance(e, ast.Constant)]
                self.assertIn("--config-ignore", values, f"{name}:{argv.lineno}")
                total += 1
        self.assertEqual(total, 4)

    def test_resolver_passes_it(self) -> None:
        from ghostblood.profiles import default_profiles
        from ghostblood.source_resolver import SourceResolver

        calls: list[list[str]] = []

        def capture(args):
            calls.append(list(args))
            return 1, "ERROR: Unsupported URL"

        resolver = SourceResolver(run_capture=capture, which_executable=lambda n, **_k: n,
                                  fetch_callback=lambda *_a: (_ for _ in ()).throw(OSError("offline")))
        resolver.resolve(default_profiles(), "https://gallery.test/post/1", "video")
        gallery = [c for c in calls if c and c[0] == "gallery-dl"]
        self.assertTrue(gallery)
        self.assertTrue(all("--config-ignore" in c for c in gallery))


def key(metadata, url="", single=False):
    return source_item_key(original_url="https://site.test/post/1", resolver_method="gallery-dl",
                           metadata=metadata, resolved_url=url, single_item=single)


class IdentityFixtureTests(unittest.TestCase):
    def test_per_file_id_survives_a_refreshed_signed_url(self) -> None:
        a = key({"post_id": 1, "media_id": 10}, "https://cdn.test/a.jpg?sig=1&expires=2")
        b = key({"post_id": 1, "media_id": 10}, "https://cdn.test/other.jpg?sig=9&expires=5")
        self.assertEqual(a, b)

    def test_several_files_per_post_with_file_ids_differ(self) -> None:
        self.assertNotEqual(key({"post_id": 1, "media_id": 10}), key({"post_id": 1, "media_id": 11}))

    def test_shared_post_id_only_collides_and_needs_the_url_fallback(self) -> None:
        # Same post id, no file id: the metadata key is the same. The resolver
        # then falls back to the direct URL (signing stripped) for exactly
        # these items, which gives distinct, refresh-stable keys.
        self.assertEqual(key({"tweet_id": 1, "num": 1}), key({"tweet_id": 1, "num": 2}))
        a1 = key(None, "https://cdn.test/a.jpg?token=x")
        a2 = key(None, "https://cdn.test/a.jpg?token=y")
        b = key(None, "https://cdn.test/b.jpg?token=x")
        self.assertEqual(a1, a2)
        self.assertNotEqual(a1, b)

    def test_metadata_order_does_not_matter(self) -> None:
        self.assertEqual(key({"post_id": 1, "media_id": 10}), key({"media_id": 10, "post_id": 1}))

    def test_missing_ids_use_the_url(self) -> None:
        self.assertNotEqual(key({}, "https://cdn.test/a.jpg"), key({}, "https://cdn.test/b.jpg"))

    def test_existing_key_format_is_unchanged(self) -> None:
        self.assertTrue(key({"post_id": 1, "media_id": 10}).startswith("v2:"))


if __name__ == "__main__":
    unittest.main()
