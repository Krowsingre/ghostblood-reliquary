"""The real error, not the last line, and no secrets in it (plan v9 Phase 4, GB-013)."""
from __future__ import annotations

import unittest

from ghostblood.downloader import DownloadFailureKind, classify_download_failure
from ghostblood.failure_evidence import error_records, http_status, primary_error, redact
from ghostblood.source_resolver import ResolutionState, classify_resolution_failure


class PrimaryErrorTests(unittest.TestCase):
    def test_last_line_is_progress(self) -> None:
        out = ["[youtube] abc: Downloading webpage",
               "ERROR: [youtube] abc: Video unavailable",
               "[download]  42.0% of 10.00MiB"]
        self.assertEqual(primary_error(out, "x"), "[youtube] abc: Video unavailable")

    def test_last_line_is_a_warning(self) -> None:
        out = "ERROR: unable to download video data: HTTP Error 403: Forbidden\nWARNING: something minor\n"
        self.assertIn("HTTP Error 403", primary_error(out, "x"))

    def test_gallery_dl_error_record(self) -> None:
        out = ["[instagram][info] Start", "[instagram][error] HttpError: '429 Too Many Requests'", "done"]
        self.assertEqual(error_records(out), ["HttpError: '429 Too Many Requests'"])

    def test_no_records_skips_progress_and_warnings(self) -> None:
        out = ["Something broke badly", "WARNING: later warning", "[download] 100%"]
        self.assertEqual(primary_error(out, "fallback"), "Something broke badly")
        self.assertEqual(primary_error([], "fallback"), "fallback")


class ClassificationTests(unittest.TestCase):
    def test_http_statuses(self) -> None:
        self.assertEqual(http_status("HTTP Error 429: Too Many Requests"), 429)
        self.assertEqual(classify_resolution_failure("HTTP Error 429: Too Many Requests"), ResolutionState.NETWORK_FAILURE)
        self.assertEqual(classify_resolution_failure("HTTP Error 404: Not Found"), ResolutionState.MEDIA_UNAVAILABLE)
        self.assertEqual(classify_resolution_failure("HTTP Error 410: Gone"), ResolutionState.MEDIA_UNAVAILABLE)
        self.assertEqual(classify_resolution_failure("HTTP Error 401: Unauthorized"), ResolutionState.AUTHENTICATION_REQUIRED)

    def test_sign_in_and_storage(self) -> None:
        self.assertEqual(classify_download_failure("Sign in to confirm you're not a bot"), DownloadFailureKind.AUTHENTICATION)
        self.assertEqual(classify_download_failure("[Errno 28] No space left on device"), DownloadFailureKind.FILESYSTEM)

    def test_416_is_not_a_generic_failure_to_restart_on_unless_resumed(self) -> None:
        from ghostblood.downloader import resume_incompatible
        self.assertTrue(resume_incompatible("HTTP Error 416: Requested Range Not Satisfiable"))


class RedactionTests(unittest.TestCase):
    def test_tokens_cookies_and_passwords(self) -> None:
        text = ("ERROR: https://cdn.test/v.mp4?token=abc123&expire=9&sig=ffee "
                "Cookie: sid=secret; Authorization: Bearer xyz https://u:pw@h.test/a")
        out = redact(text)
        for secret in ("abc123", "ffee", "sid=secret", "Bearer xyz", "u:pw"):
            self.assertNotIn(secret, out)
        self.assertIn("expire=9", out)

    def test_primary_error_is_redacted(self) -> None:
        out = ["ERROR: HTTP Error 403 for https://x.test/a?X-Amz-Signature=deadbeef"]
        self.assertNotIn("deadbeef", primary_error(out, "x"))


if __name__ == "__main__":
    unittest.main()
