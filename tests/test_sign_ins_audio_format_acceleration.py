"""Partly-built features plan (docs/plans/PARTLY_BUILT_FEATURES_PLAN.md).

Cookies-file import and Clear Sign-ins (3), sign-in hardening (4), Audio
Format (6) and the acceleration dropdown (7). The GUI parts are in
test_gui_runtime.py.
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from ghostblood import audio_extraction, hidden_browser, site_sessions
from ghostblood.acceleration import ACCELERATION_LEVELS, acceleration_connections
from ghostblood.audio_extraction import (
    audio_bitrate,
    audio_format_supported,
    available_encoders,
    extract_audio,
    normalize_audio_format,
)
from ghostblood.site_sessions import (
    COOKIE_FILE_MAX_BYTES,
    CookieImportError,
    SiteSessionStore,
    browser_cookie_source,
    parse_cookie_text,
    set_browser_cookie_source,
)

FUTURE = 2147483647
PAST = 1000000000


def _line(domain: str, name: str, value: str, expires: int = FUTURE, path: str = "/") -> str:
    flag = "TRUE" if domain.startswith(".") else "FALSE"
    return "\t".join((domain, flag, path, "FALSE", str(expires), name, value))


class CookieFileReaderTests(unittest.TestCase):
    def test_header_line_may_be_missing(self) -> None:
        parsed = parse_cookie_text(_line(".example.com", "sid", "a") + "\n")
        self.assertTrue(parsed.header_missing)
        self.assertEqual([c.name for c in parsed.cookies], ["sid"])

    def test_bom_and_windows_line_endings_are_accepted(self) -> None:
        text = "\ufeff# Netscape HTTP Cookie File\r\n" + _line(".example.com", "sid", "a") + "\r\n"
        parsed = parse_cookie_text(text)
        self.assertFalse(parsed.header_missing)
        self.assertEqual(parsed.cookies[0].value, "a")

    def test_malformed_lines_are_skipped(self) -> None:
        text = "\n".join((
            "# Netscape HTTP Cookie File",
            "not a cookie line",
            "example.com\tMAYBE\t/\tFALSE\t0\tx\ty",
            _line(".example.com", "sid", "a"),
        ))
        parsed = parse_cookie_text(text)
        self.assertEqual(len(parsed.cookies), 1)
        self.assertEqual(parsed.malformed, 2)

    def test_expired_cookies_are_set_aside_and_session_cookies_kept(self) -> None:
        text = "\n".join((
            _line(".example.com", "old", "x", PAST),
            _line(".example.com", "session", "y", 0),
        ))
        parsed = parse_cookie_text(text)
        self.assertEqual([c.name for c in parsed.expired], ["old"])
        self.assertEqual([c.name for c in parsed.cookies], ["session"])

    def test_httponly_mark_is_kept(self) -> None:
        parsed = parse_cookie_text("#HttpOnly_" + _line(".example.com", "sid", "a"))
        self.assertTrue(parsed.cookies[0].has_nonstandard_attr("HttpOnly"))

    def test_empty_value_with_trimmed_tab(self) -> None:
        parsed = parse_cookie_text(".example.com\tTRUE\t/\tFALSE\t0\tflag")
        self.assertEqual(parsed.cookies[0].value, "")


class CookieImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.store = SiteSessionStore(self.root / "site-sessions")
        self.store.sign_out()

    def tearDown(self) -> None:
        self.store.sign_out()
        self.temporary.cleanup()

    def _file(self, *lines: str, header: bool = True) -> Path:
        path = self.root / "cookies.txt"
        body = (["# Netscape HTTP Cookie File"] if header else []) + list(lines)
        path.write_text("\n".join(body) + "\n", encoding="utf-8")
        return path

    def test_only_cookies_for_the_site_that_asked_are_kept(self) -> None:
        path = self._file(
            _line(".example.com", "sid", "keep"),
            _line("video.example.com", "v", "keep2"),
            _line(".bank.test", "secret", "drop"),
            _line(".mail.test", "secret", "drop"),
        )
        result = self.store.import_cookie_file(path, ["https://www.example.com/watch?v=1"])
        self.assertEqual(result.kept, 1)
        self.assertEqual(result.ignored_other_sites, 3)
        self.assertEqual(result.sites, ["example.com"])
        self.assertFalse(self.store.has_session_for("https://bank.test/"))
        self.assertTrue(self.store.has_session_for("https://www.example.com/"))
        # The person's own file is never changed.
        self.assertIn("drop", path.read_text(encoding="utf-8"))

    def test_without_urls_the_whole_file_is_kept(self) -> None:
        path = self._file(_line(".a.test", "x", "1"), _line(".b.test", "y", "2"))
        self.assertEqual(self.store.import_cookie_file(path).kept, 2)

    def test_error_reasons(self) -> None:
        not_cookies = self.root / "notes.txt"
        not_cookies.write_text("shopping list\nmilk\n", encoding="utf-8")
        cases = {
            "format": (not_cookies, ["https://example.com/"]),
            "no_match": (self._file(_line(".other.test", "x", "1")), ["https://example.com/"]),
        }
        for reason, (path, urls) in cases.items():
            with self.subTest(reason=reason):
                with self.assertRaises(CookieImportError) as caught:
                    self.store.import_cookie_file(path, urls)
                self.assertEqual(caught.exception.reason, reason)
        expired = self._file(_line(".example.com", "sid", "x", PAST))
        with self.assertRaises(CookieImportError) as caught:
            self.store.import_cookie_file(expired, ["https://example.com/"])
        self.assertEqual(caught.exception.reason, "expired")
        with self.assertRaises(CookieImportError) as caught:
            self.store.import_cookie_file(self.root / "missing.txt", ["https://example.com/"])
        self.assertEqual(caught.exception.reason, "unreadable")

    def test_files_over_the_size_cap_are_not_read(self) -> None:
        path = self.root / "huge.txt"
        path.write_bytes(b"#" * (COOKIE_FILE_MAX_BYTES + 1))
        with self.assertRaises(CookieImportError) as caught:
            self.store.import_cookie_file(path)
        self.assertEqual(caught.exception.reason, "unreadable")

    def test_a_later_import_replaces_the_same_cookie(self) -> None:
        self.store.import_cookie_file(self._file(_line(".example.com", "sid", "one")))
        self.store.import_cookie_file(self._file(_line(".example.com", "sid", "two")))
        text = self.store.usable_cookie_file("https://example.com/").read_text(encoding="utf-8")
        self.assertIn("\tsid\ttwo", text)
        self.assertNotIn("\tsid\tone", text)

    def test_signed_in_sites_and_sign_out_clear_browser_choices_too(self) -> None:
        self.store.import_cookie_file(self._file(_line(".example.com", "sid", "1")))
        set_browser_cookie_source("firefox", ["https://www.other.test/x"])
        self.assertEqual(self.store.signed_in_sites(), ["example.com", "other.test"])
        self.store.sign_out()
        self.assertEqual(self.store.signed_in_sites(), [])
        self.assertEqual(browser_cookie_source("https://other.test/x"), "")

    def test_one_engine_file_per_site_rewritten_only_when_cookies_change(self) -> None:
        self.store.import_cookie_file(self._file(_line(".example.com", "sid", "1", 0)))
        first = self.store.usable_cookie_file("https://example.com/a")
        second = self.store.usable_cookie_file("https://example.com/b")
        self.assertEqual(first, second)
        self.assertEqual(len(list((self.root / "site-sessions").glob("session-*.txt"))), 1)
        self.store.import_cookie_file(self._file(_line(".example.com", "sid", "2", 0)))
        third = self.store.usable_cookie_file("https://example.com/c")
        self.assertIn("\tsid\t2", third.read_text(encoding="utf-8"))
        self.assertEqual(len(list((self.root / "site-sessions").glob("session-*.txt"))), 1)
        self.store.sign_out()
        self.assertFalse(third.exists())

    def test_purge_removes_leftover_temporary_files(self) -> None:
        folder = self.root / "site-sessions"
        (folder / "session-abc.txt.1234.tmp").write_text("x", encoding="utf-8")
        self.store.purge_stored_files()
        self.assertEqual(list(folder.glob("session-*")), [])


class BrowserChoiceTests(unittest.TestCase):
    def test_find_browser_prefers_the_chosen_chromium_browser(self) -> None:
        installed = {"edge": "/b/edge", "chrome": "/b/chrome", "brave": "/b/brave"}
        with mock.patch.object(hidden_browser, "_browser_candidates", side_effect=lambda n: [installed[n]] if n in installed else []), \
                mock.patch.object(hidden_browser.Path, "is_file", return_value=True), \
                mock.patch.dict(os.environ, {"GHOSTBLOOD_BROWSER": ""}):
            self.assertEqual(hidden_browser.find_browser("brave"), "/b/brave")
            self.assertEqual(hidden_browser.find_browser("chrome"), "/b/chrome")
            # Firefox and Opera cannot be driven: the usual order applies.
            self.assertEqual(hidden_browser.find_browser("firefox"), "/b/edge")
            self.assertEqual(hidden_browser.find_browser("opera"), "/b/edge")
            self.assertEqual(hidden_browser.find_browser(""), "/b/edge")

    def test_windows_table_finds_per_user_opera_and_chromium(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            local = Path(folder) / "Local"
            for relative in ("Programs/Opera/opera.exe", "Chromium/Application/chrome.exe"):
                target = local / relative
                target.parent.mkdir(parents=True)
                target.write_text("", encoding="utf-8")
            roots = [Path(folder) / "ProgramFiles", local]
            self.assertTrue(hidden_browser.windows_browser_path("opera", roots).endswith("opera.exe"))
            self.assertTrue(hidden_browser.windows_browser_path("chromium", roots).endswith("chrome.exe"))
            self.assertIsNone(hidden_browser.windows_browser_path("edge", roots))

    def test_typed_sign_in_passes_the_card_choice_to_the_hidden_browser(self) -> None:
        from ghostblood import site_login

        seen = []

        def fake_find(preferred=""):
            seen.append(preferred)
            return None

        with mock.patch.object(hidden_browser, "find_browser", side_effect=fake_find):
            result = site_login.run_login(
                "https://example.test/", "me", "pw", ask_code=lambda _p: None, browser="brave"
            )
        self.assertEqual(seen, ["brave"])
        self.assertIs(result.outcome, site_login.Outcome.NO_BROWSER)


class DevToolsPipeTests(unittest.TestCase):
    def test_launch_uses_pipes_and_never_a_port(self) -> None:
        args, kwargs, ours, childs = hidden_browser._pipe_launch(["browser", "--headless=new"], {})
        try:
            joined = " ".join(args)
            self.assertIn("--remote-debugging-pipe", args)
            self.assertNotIn("--remote-debugging-port", joined)
            if sys.platform == "win32":
                self.assertIn("--remote-debugging-io-pipes=", joined)
                self.assertEqual(len(kwargs["startupinfo"].lpAttributeList["handle_list"]), 2)
            else:
                self.assertEqual(kwargs["pass_fds"], childs)
                self.assertIn(f"3<&{childs[0]} 4>&{childs[1]}", joined)
                self.assertTrue(all(fd >= 10 for fd in childs))
        finally:
            for fd in (*ours, *childs):
                os.close(fd)

    def test_transport_frames_messages_with_nul_bytes(self) -> None:
        to_browser_read, to_browser_write = os.pipe()
        from_browser_read, from_browser_write = os.pipe()
        transport = hidden_browser._PipeTransport(from_browser_read, to_browser_write)

        def fake_browser() -> None:
            data = b""
            while b"\0" not in data:
                data += os.read(to_browser_read, 4096)
            message = data.split(b"\0", 1)[0]
            # Two answers in one write, and one split across two writes.
            os.write(from_browser_write, b'{"a":1}\0{"b":' )
            time.sleep(0.05)
            os.write(from_browser_write, b'2}\0' + message + b"\0")

        thread = threading.Thread(target=fake_browser)
        thread.start()
        transport.send_text('{"id":1}')
        received = [transport.recv_text(5.0) for _ in range(3)]
        thread.join(5)
        self.assertEqual(received, ['{"a":1}', '{"b":2}', '{"id":1}'])
        self.assertIsNone(transport.recv_text(0.05))
        os.close(from_browser_write)
        with self.assertRaises(hidden_browser.CDPError):
            transport.recv_text(5.0)
        transport.finish()
        self.assertEqual(transport._read_fd, -1)
        os.close(to_browser_read)

    def test_close_never_waits_on_a_blocked_read(self) -> None:
        to_browser_read, to_browser_write = os.pipe()
        from_browser_read, from_browser_write = os.pipe()
        transport = hidden_browser._PipeTransport(from_browser_read, to_browser_write)
        started = time.monotonic()
        transport.close()  # the reader is blocked in os.read right now
        self.assertLess(time.monotonic() - started, 1.0)
        os.close(from_browser_write)  # the browser exits
        transport.finish()
        self.assertFalse(transport._reader.is_alive())
        os.close(to_browser_read)

    def test_no_websocket_or_port_code_is_left(self) -> None:
        source = Path(hidden_browser.__file__).read_text(encoding="utf-8")
        self.assertNotIn("--remote-debugging-port", source)
        self.assertNotIn("DevToolsActivePort", source)
        self.assertNotIn("socket.create_connection", source)


class AudioFormatTests(unittest.TestCase):
    def _run(self, codec: str, target: str, quality: str = "Medium"):
        calls = []

        def run_process(args):
            calls.append(args)
            if "ffprobe" in args[0]:
                return 0, [codec]
            Path(args[-1]).write_bytes(b"x")
            return 0, []

        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "song.webm"
            source.write_bytes(b"x")
            result = extract_audio(
                source, Path(folder) / "out", run_process=run_process,
                is_cancelled=lambda: False, progress_callback=lambda *_a: None,
                tool_lookup=lambda name: f"/tools/{name}", target=target, quality=quality,
            )
        return result, calls[-1]

    def test_original_copies_into_a_codec_container(self) -> None:
        result, args = self._run("opus", "original")
        self.assertTrue(result.output_path.endswith(".opus"))
        self.assertEqual(args[args.index("-c:a") + 1], "copy")

    def test_each_target_reencodes_at_the_quality_bitrate(self) -> None:
        for target, encoder, extension in (
            ("mp3", "libmp3lame", ".mp3"), ("m4a", "aac", ".m4a"), ("opus", "libopus", ".opus"),
        ):
            with self.subTest(target=target):
                result, args = self._run("vorbis", target, "Low")
                self.assertTrue(result.output_path.endswith(extension))
                self.assertEqual(args[args.index("-c:a") + 1], encoder)
                self.assertEqual(args[args.index("-b:a") + 1], "128k")
                self.assertIn("-map_metadata", args)

    def test_mp3_writes_id3v2_3(self) -> None:
        _result, args = self._run("aac", "mp3")
        self.assertEqual(args[args.index("-id3v2_version") + 1], "3")

    def test_matching_codec_is_copied_not_reencoded(self) -> None:
        result, args = self._run("aac", "m4a")
        self.assertTrue(result.output_path.endswith(".m4a"))
        self.assertEqual(args[args.index("-c:a") + 1], "copy")
        self.assertNotIn("-b:a", args)

    def test_encoder_list_is_read_and_cached(self) -> None:
        output = "\n".join((
            "Encoders:",
            " ------",
            " A....D aac                  AAC (Advanced Audio Coding)",
            " A....D libmp3lame           libmp3lame MP3 (MPEG audio layer 3)",
            " V....D libx264              libx264 H.264",
        ))
        calls = []
        audio_extraction._ENCODER_CACHE.clear()
        encoders = available_encoders("/x/ffmpeg", run=lambda args: calls.append(args) or output)
        available_encoders("/x/ffmpeg", run=lambda args: calls.append(args) or output)
        self.assertEqual(len(calls), 1)
        self.assertTrue(audio_format_supported("mp3", encoders))
        self.assertTrue(audio_format_supported("m4a", encoders))
        self.assertFalse(audio_format_supported("opus", encoders))
        self.assertFalse(audio_format_supported("original", encoders))
        audio_extraction._ENCODER_CACHE.clear()

    def test_values_and_bitrates(self) -> None:
        self.assertEqual(normalize_audio_format("MP3"), "mp3")
        self.assertEqual(normalize_audio_format("flac"), "original")
        self.assertEqual(normalize_audio_format(None), "original")
        self.assertEqual(audio_bitrate("Highest"), "256k")
        self.assertEqual(audio_bitrate("Lowest"), "96k")


class YtDlpArgumentTests(unittest.TestCase):
    """The yt-dlp command line for Audio Format and acceleration."""

    def _args(self, *, mode="audio", audio_format="original", connections=4, outputs=None,
              encoders=frozenset({"libmp3lame", "aac", "libopus"})):
        from ghostblood import downloader
        from ghostblood.profiles import ProfileStore, default_profiles

        outputs = list(outputs or [(1, ["ERROR: fixture stop"])])
        captured = []
        with tempfile.TemporaryDirectory() as folder:
            request = downloader.DownloadRequest(
                url="https://video.test/watch?v=1",
                mode=mode,
                quality="Medium",
                destination=Path(folder),
                acceleration_enabled=connections > 1,
                acceleration_connections=connections,
                audio_format=audio_format,
            )
            worker = downloader.DownloadWorker(ProfileStore(Path(folder) / "profiles.json"), request)

            def run(args, **_kwargs):
                captured.append(list(args))
                return outputs.pop(0) if outputs else (1, ["ERROR: fixture stop"])

            worker._run_process = run
            profile = next(p for p in default_profiles() if p.handler == "yt-dlp")
            with mock.patch.object(downloader, "sandbox_which", side_effect=lambda name: f"/tools/{name}"), \
                    mock.patch.object(downloader, "sandbox_program_ready", return_value=True), \
                    mock.patch.object(downloader, "available_encoders", return_value=encoders), \
                    mock.patch.object(worker, "_profile_destination", return_value=Path(folder)):
                result = worker._download_ytdlp(profile)
        return captured, result

    def test_original_keeps_best(self) -> None:
        captured, _result = self._args()
        args = captured[0]
        self.assertEqual(args[args.index("--audio-format") + 1], "best")
        self.assertNotIn("--audio-quality", args)

    def test_mp3_asks_for_mp3_at_the_quality_bitrate_with_metadata(self) -> None:
        captured, _result = self._args(audio_format="mp3")
        args = captured[0]
        self.assertEqual(args[args.index("--audio-format") + 1], "mp3")
        self.assertEqual(args[args.index("--audio-quality") + 1], "192K")
        self.assertIn("--embed-metadata", args)
        self.assertIn("Metadata+ffmpeg_o:-id3v2_version 3", args)

    def test_missing_encoder_falls_back_to_original_with_a_note(self) -> None:
        captured, result = self._args(audio_format="opus", encoders=frozenset({"aac"}))
        args = captured[0]
        self.assertEqual(args[args.index("--audio-format") + 1], "best")
        self.assertIn("cannot make Opus", result.note)

    def test_video_ignores_audio_format(self) -> None:
        captured, _result = self._args(mode="video", audio_format="mp3")
        self.assertNotIn("--audio-format", captured[0])

    def test_each_level_gives_its_fragment_count_and_off_gives_none(self) -> None:
        for level, expected in (("Balanced", "4"), ("Fast", "8"), ("Maximum", "16"), ("Off", None)):
            with self.subTest(level=level):
                captured, _result = self._args(mode="video", connections=acceleration_connections(level))
                args = captured[0]
                if expected is None:
                    self.assertNotIn("--concurrent-fragments", args)
                else:
                    self.assertEqual(args[args.index("--concurrent-fragments") + 1], expected)

    def test_a_429_on_fast_retries_once_at_balanced(self) -> None:
        captured, result = self._args(
            mode="video", connections=8,
            outputs=[(1, ["ERROR: HTTP Error 429: Too Many Requests"]), (1, ["ERROR: still"])],
        )
        self.assertEqual(len(captured), 2)
        self.assertEqual(captured[0][captured[0].index("--concurrent-fragments") + 1], "8")
        self.assertEqual(captured[1][captured[1].index("--concurrent-fragments") + 1], "4")
        self.assertIn("retried at Balanced", result.note)

    def test_balanced_and_other_errors_are_not_retried(self) -> None:
        captured, _result = self._args(mode="video", connections=4, outputs=[(1, ["ERROR: HTTP Error 429"])])
        self.assertEqual(len(captured), 1)
        captured, _result = self._args(mode="video", connections=16, outputs=[(1, ["ERROR: Video unavailable"])])
        self.assertEqual(len(captured), 1)

    def test_levels(self) -> None:
        self.assertEqual(list(ACCELERATION_LEVELS), ["Off", "Balanced", "Fast", "Maximum"])
        self.assertEqual(acceleration_connections("Off"), 1)
        self.assertEqual(acceleration_connections("bogus"), 4)


class DeadSettingsTests(unittest.TestCase):
    def test_every_written_setting_is_read_somewhere(self) -> None:
        import re

        root = Path(__file__).resolve().parents[1] / "ghostblood"
        source = "\n".join(p.read_text(encoding="utf-8") for p in root.rglob("*.py"))
        written = set(re.findall(r'setValue\(\s*"([a-z_]+/[a-z_0-9]+)"', source))
        self.assertIn("downloads/audio_format", written)
        unread = sorted(
            key for key in written
            if not re.search(r'(?:value|contains)\(\s*"' + re.escape(key) + '"', source)
        )
        self.assertEqual(unread, [])

    def test_the_four_dead_keys_are_no_longer_written(self) -> None:
        root = Path(__file__).resolve().parents[1] / "ghostblood"
        source = "\n".join(p.read_text(encoding="utf-8") for p in root.rglob("*.py"))
        for key in ("downloads/ask_overwrite", "downloads/default_type", "history/enabled", "preview/clear_on_close"):
            self.assertNotIn(f'setValue("{key}"', source)


if __name__ == "__main__":
    unittest.main()
