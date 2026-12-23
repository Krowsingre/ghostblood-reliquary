"""Deno is optional (plan v9 Phase 4, GB-010).

yt-dlp runs without Deno for resolution, inspection and preview; when yt-dlp
says a site needs a JavaScript runtime, the message points to the optional
install instead of a "repair the sandbox" error.
"""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from ghostblood.capabilities import JS_RUNTIME_MESSAGE, javascript_runtime_hint, with_runtime_hint
from ghostblood.profiles import default_profiles
from ghostblood.source_resolver import SourceResolver

ROOT = Path(__file__).resolve().parents[1] / "ghostblood"


def _which_without_deno(name, **_kw):
    return None if name == "deno" else name


class ResolverWithoutDenoTests(unittest.TestCase):
    def test_ytdlp_runs_when_deno_is_missing(self) -> None:
        calls: list[list[str]] = []

        def capture(args):
            calls.append(list(args))
            return 1, "ERROR: Unsupported URL"

        resolver = SourceResolver(run_capture=capture, which_executable=_which_without_deno,
                                  fetch_callback=lambda *_a: (_ for _ in ()).throw(OSError("offline")))
        resolver.resolve(default_profiles(), "https://video.test/watch?v=1", "video")
        self.assertTrue(any(call and call[0] == "yt-dlp" for call in calls), calls)

    def test_js_runtime_failure_gets_the_specific_message(self) -> None:
        def capture(_args):
            return 1, "WARNING: No supported JavaScript runtime could be found\nERROR: n challenge solving failed"

        resolver = SourceResolver(run_capture=capture, which_executable=_which_without_deno,
                                  fetch_callback=lambda *_a: (_ for _ in ()).throw(OSError("offline")))
        with mock.patch("ghostblood.source_resolver.sandbox_which", side_effect=_which_without_deno):
            result = resolver.resolve(default_profiles(), "https://video.test/watch?v=1", "video")
        self.assertFalse(result.success)
        self.assertIn(JS_RUNTIME_MESSAGE, result.error)
        self.assertNotIn("repair the sandbox", result.error)


class HintTests(unittest.TestCase):
    def test_hint_only_when_needed_and_missing(self) -> None:
        text = "ERROR: Signature solving failed: Some formats may be missing"
        self.assertEqual(javascript_runtime_hint(text, deno_available=False), JS_RUNTIME_MESSAGE)
        self.assertEqual(javascript_runtime_hint(text, deno_available=True), "")
        self.assertEqual(javascript_runtime_hint("HTTP Error 404", deno_available=False), "")
        self.assertEqual(with_runtime_hint("HTTP Error 404", deno_available=False), "HTTP Error 404")
        once = with_runtime_hint(text, deno_available=False)
        self.assertEqual(with_runtime_hint(once, deno_available=False), once)


class NoDenoGateTests(unittest.TestCase):
    """The three gates that skipped yt-dlp without Deno are gone."""

    def test_no_gate_left(self) -> None:
        for name in ("source_resolver.py", "preview_stream.py"):
            source = (ROOT / name).read_text(encoding="utf-8")
            self.assertNotIn("private Deno runtime is missing. Run update", source, name)
        resolver = (ROOT / "source_resolver.py").read_text(encoding="utf-8")
        self.assertNotIn('self._which("deno") is None', resolver)

    def test_runtime_args_are_empty_without_deno(self) -> None:
        from ghostblood import runtime_tools

        with mock.patch.object(runtime_tools, "private_deno_path", return_value=None):
            self.assertEqual(runtime_tools.ytdlp_js_runtime_args(), [])


if __name__ == "__main__":
    unittest.main()


class FeatureStatusTests(unittest.TestCase):
    """GB-029: one place answers whether a feature can run."""

    def test_answers(self) -> None:
        from ghostblood.capabilities import feature_status

        only_ytdlp = lambda name: name if name == "yt-dlp" else None  # noqa: E731
        self.assertEqual(feature_status("download", only_ytdlp), (True, ""))
        ok, why = feature_status("preview", only_ytdlp)
        self.assertFalse(ok)
        self.assertIn("FFmpeg", why)
        ok, why = feature_status("javascript", only_ytdlp)
        self.assertFalse(ok)
        self.assertEqual(why, JS_RUNTIME_MESSAGE)
        ok, _ = feature_status("audio-extraction", lambda n: n if n != "ffprobe" else None)
        self.assertFalse(ok)
        with self.assertRaises(KeyError):
            feature_status("nonsense", only_ytdlp)
