"""Browser network events typed "Media" count as media (plan v9 Phase 4, GB-011)."""
from __future__ import annotations

import unittest

from ghostblood.dynamic_media import _candidate_score as score


class ResourceTypeTests(unittest.TestCase):
    def test_devtools_media_type(self) -> None:
        self.assertGreater(score("https://example.invalid/42", "Media"), 0)
        self.assertGreater(score("https://example.invalid/42", "media"), 0)
        self.assertGreater(score("https://example.invalid/42", "ResourceTypeMedia"), 0)

    def test_extensions_and_manifests(self) -> None:
        self.assertEqual(score("https://a.test/v.m3u8"), 120)
        self.assertEqual(score("https://a.test/v.mpd"), 120)
        self.assertGreater(score("https://a.test/v.mp4"), 0)
        self.assertGreater(score("https://a.test/v.webm"), 0)

    def test_static_and_segments_rejected(self) -> None:
        for url in ("https://a.test/x.css", "https://a.test/f.woff2", "https://a.test/i.png", "https://a.test/s.ts"):
            self.assertEqual(score(url, "Media"), 0, url)

    def test_generic_fetch_low_and_invalid_zero(self) -> None:
        self.assertEqual(score("https://a.test/api", "Fetch"), 45)
        self.assertEqual(score("https://a.test/api", "XHR"), 45)
        self.assertEqual(score("ftp://a.test/v.mp4", "Media"), 0)
        self.assertEqual(score("not a url", "Media"), 0)
        self.assertEqual(score("https://a.test/page", "Document"), 0)


if __name__ == "__main__":
    unittest.main()
