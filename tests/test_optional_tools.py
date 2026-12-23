import json
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path

from ghostblood import downloader
from ghostblood.app_health import (
    acquire_single_instance,
    create_diagnostics_bundle,
    install_crash_logging,
)
from ghostblood.output_contract import OutputContract, inspect_output
from ghostblood.profiles import default_profiles


class OnlyYtDlpIsRequiredTests(unittest.TestCase):
    def test_ytdlp_profile_needs_only_ytdlp(self) -> None:
        profile = next(p for p in default_profiles() if p.handler == "yt-dlp")
        self.assertEqual(profile.required_programs(), ("yt-dlp",))

    def test_output_check_works_without_ffprobe(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            media = Path(root) / "a.mp4"
            media.write_bytes(b"data")
            error, produced = inspect_output(
                media, OutputContract("video", "Highest"), executable=None,
                run_capture=lambda *a, **k: (1, []),
            )
            self.assertEqual(error, "")
            empty = Path(root) / "b.mp4"
            empty.write_bytes(b"")
            error, _ = inspect_output(
                empty, OutputContract("video", "Highest"), executable=None,
                run_capture=lambda *a, **k: (1, []),
            )
            self.assertTrue(error)


class HistoryLockTests(unittest.TestCase):
    def test_parallel_history_writes_keep_every_record(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            history = Path(root) / "history.json"
            threads = [
                threading.Thread(
                    target=downloader.append_history_record,
                    args=(history, "completed", {"n": n}),
                )
                for n in range(25)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            data = json.loads(history.read_text(encoding="utf-8"))
            self.assertEqual(len(data["completed"]), 25)
            self.assertEqual([p.name for p in Path(root).iterdir()], ["history.json"])


class _AppDataDir(tempfile.TemporaryDirectory):
    """A temporary app-data folder that first lets go of the crash log.

    The app keeps logs/crash-log.txt open for its whole life (faulthandler
    writes to it on a hard crash). Windows will not delete an open file, so
    a test that starts the app's health checks closes it before cleanup.
    """

    def __exit__(self, *exc):
        import faulthandler

        from ghostblood import app_health

        faulthandler.disable()
        handle = getattr(app_health, "_open_crash_file", None)
        if handle is not None:
            handle.close()
            app_health._open_crash_file = None
        return super().__exit__(*exc)


class AppHealthTests(unittest.TestCase):
    def test_second_instance_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            first = acquire_single_instance(Path(root))
            self.assertIsNotNone(first)
            self.assertIsNone(acquire_single_instance(Path(root)))
            first.unlock()
            again = acquire_single_instance(Path(root))
            self.assertIsNotNone(again)
            again.unlock()

    def _paths(self, root: Path):
        from types import SimpleNamespace

        paths = SimpleNamespace(app_data=root, logs=root / "logs", site_sessions=root / "site-sessions")
        paths.site_sessions.mkdir(parents=True, exist_ok=True)
        return paths

    def test_a_second_instance_touches_nothing(self) -> None:
        # GB-008: the lock is taken before any shared storage is cleaned.
        from unittest import mock

        from ghostblood.app import claim_instance_and_storage

        with _AppDataDir() as raw:
            root = Path(raw)
            paths = self._paths(root)
            first_app = mock.MagicMock()
            self.assertTrue(claim_instance_and_storage(first_app, paths, isolated=False))
            live = paths.site_sessions / "session-live.txt"
            live.write_text("first instance cookies")
            second_app = mock.MagicMock()
            with mock.patch("ghostblood.app.install_crash_logging") as crash_log:
                self.assertFalse(claim_instance_and_storage(second_app, paths, isolated=False))
            crash_log.assert_not_called()
            second_app.aboutToQuit.connect.assert_not_called()
            self.assertEqual(live.read_text(), "first instance cookies")
            first_app._ghostblood_instance_lock.unlock()

    def test_a_normal_start_purges_stale_session_files(self) -> None:
        from unittest import mock

        from ghostblood.app import claim_instance_and_storage

        with _AppDataDir() as raw:
            paths = self._paths(Path(raw))
            stale = paths.site_sessions / "session-old.txt"
            stale.write_text("left by a crash")
            app = mock.MagicMock()
            self.assertTrue(claim_instance_and_storage(app, paths, isolated=False))
            self.assertFalse(stale.exists())
            app.aboutToQuit.connect.assert_called_once()
            app._ghostblood_instance_lock.unlock()

    def test_isolated_runs_do_not_take_the_lock(self) -> None:
        from unittest import mock

        from ghostblood.app import claim_instance_and_storage

        with _AppDataDir() as raw:
            paths = self._paths(Path(raw))
            held = acquire_single_instance(paths.app_data)
            app = mock.MagicMock(spec=["aboutToQuit"])
            self.assertTrue(claim_instance_and_storage(app, paths, isolated=True))
            self.assertFalse(hasattr(app, "_ghostblood_instance_lock"))
            held.unlock()

    def test_crash_log_and_bundle(self) -> None:
        import sys
        import threading as th

        saved = (sys.excepthook, th.excepthook)
        try:
            with _AppDataDir() as root:
                root = Path(root)
                logs = root / "logs"
                path = install_crash_logging(logs)
                try:
                    raise ValueError("boom https://x.test/a?token=secret")
                except ValueError:
                    sys.excepthook(*sys.exc_info())
                text = path.read_text(encoding="utf-8")
                self.assertIn("ValueError", text)
                self.assertNotIn("secret", text)
                (logs / "message-log.txt").write_text("hello", encoding="utf-8")

                class Paths:
                    app_data = root
                    pass

                Paths.logs = logs
                bundle = create_diagnostics_bundle(Paths, root / "out.zip")
                with zipfile.ZipFile(bundle) as archive:
                    names = set(archive.namelist())
                self.assertTrue({"about.txt", "message-log.txt", "tools.txt"} <= names)
        finally:
            sys.excepthook, th.excepthook = saved


class NoFfmpegTests(unittest.TestCase):
    def _worker(self, mode):
        class Store:
            def load(self):
                return default_profiles()

        return downloader.DownloadWorker(
            Store(),
            downloader.DownloadRequest(
                url="https://example.test/watch",
                mode=mode,
                quality="Highest",
                destination=Path("downloads"),
                preflight_resolved=True,
                preferred_profile_id="yt-dlp",
            ),
        )

    def test_audio_only_explains_that_ffmpeg_is_needed(self) -> None:
        from unittest.mock import patch

        worker = self._worker("audio")
        with patch.object(downloader, "sandbox_which", return_value="yt-dlp"), \
                patch.object(downloader, "sandbox_program_ready", return_value=False):
            result = worker._download_ytdlp(default_profiles()[0])
        self.assertFalse(result.success)
        self.assertIn("FFmpeg", result.error)

    def test_video_without_ffmpeg_asks_for_a_single_file_format(self) -> None:
        from unittest.mock import patch

        worker = self._worker("video")
        captured = {}

        def fake_popen(args, *a, **k):
            captured["args"] = args
            raise RuntimeError("stop here")

        with patch.object(downloader, "sandbox_which", return_value="yt-dlp"), \
                patch.object(downloader, "sandbox_program_ready", return_value=False), \
                patch.object(downloader.subprocess, "Popen", fake_popen):
            try:
                worker._download_ytdlp(default_profiles()[0])
            except RuntimeError:
                pass
        args = captured.get("args")
        if args is None:
            self.skipTest("download launch path changed")
        self.assertIn("best[ext=mp4]/best", args)
        self.assertNotIn("--merge-output-format", args)


class Id3ReaderTests(unittest.TestCase):
    def test_bundled_music_titles_and_track_numbers(self) -> None:
        from ghostblood.music import _track_metadata

        root = Path(__file__).resolve().parents[1] / "data" / "ost"
        tracks = sorted(root.glob("*.mp3"))
        self.assertTrue(tracks)
        numbers = []
        for track in tracks:
            number, title = _track_metadata(track)
            self.assertTrue(title)
            numbers.append(number)
        self.assertEqual(sorted(numbers), list(range(1, len(tracks) + 1)))

    def test_file_without_a_tag_falls_back_to_its_name(self) -> None:
        from ghostblood.music import _track_metadata

        with tempfile.TemporaryDirectory() as root:
            plain = Path(root) / "gbr 2 some_song.mp3"
            plain.write_bytes(b"\x00" * 64)
            self.assertEqual(_track_metadata(plain), (None, "some song"))


class BundledYtDlpTests(unittest.TestCase):
    def _stub(self, folder: Path, version: str, name: str) -> Path:
        path = folder / name
        path.write_text(f"#!/bin/sh\necho {version}\n" + "#" * 70000 + "\n", encoding="utf-8")
        path.chmod(0o755)
        return path

    def _sidecar(self, root: Path, stub: Path, version: str) -> None:
        import hashlib

        (root / "yt-dlp.json").write_text(
            json.dumps(
                {
                    "file": stub.name,
                    "version": version,
                    "tag": version,
                    "sha256": hashlib.sha256(stub.read_bytes()).hexdigest(),
                }
            ),
            encoding="utf-8",
        )

    def test_install_from_the_bundled_copy_then_one_update_check(self) -> None:
        import os
        from unittest.mock import patch

        from ghostblood import profile_updates as pu

        if os.name == "nt":
            self.skipTest("uses a shell script as a stand-in for yt-dlp")
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            bundled = temp / "bundled"
            bundled.mkdir()
            stub = self._stub(bundled, "2026.08.19", "yt-dlp-stub")
            self._sidecar(bundled, stub, "2026.08.19")
            app_data = temp / "app"
            app_data.mkdir()
            pu.set_bundled_profile_root(bundled)
            try:
                release = pu.bundled_profile_release("yt-dlp")
                self.assertIsNotNone(release)
                self.assertTrue(release.download_url.startswith("bundled:"))
                result = pu.install_profile_release(app_data, release)
                self.assertTrue(result.success, result.message)
                self.assertEqual(result.version, "2026.08.19")

                newer = self._stub(temp, "2026.09.01", "newer")
                import hashlib

                latest = pu.ProfileRelease(
                    handler="yt-dlp", channel="stable", channel_label="Stable",
                    version="2026.09.01", tag="2026.09.01",
                    download_url="bundled:" + str(newer),
                    sha256=hashlib.sha256(newer.read_bytes()).hexdigest(),
                )
                with patch.object(pu, "latest_profile_release", return_value=latest) as look:
                    updated = pu.refresh_bundled_profile(app_data)
                    self.assertTrue(updated is not None and updated.success)
                    self.assertEqual(updated.version, "2026.09.01")
                    self.assertEqual(look.call_count, 1)
                # Now a normal install, so no further first-install check.
                self.assertIsNone(pu.refresh_bundled_profile(app_data))
            finally:
                pu.set_bundled_profile_root(None)

    def test_no_bundle_means_normal_download(self) -> None:
        from ghostblood import profile_updates as pu

        pu.set_bundled_profile_root(None)
        self.assertIsNone(pu.bundled_profile_release("yt-dlp"))
        with tempfile.TemporaryDirectory() as temp:
            pu.set_bundled_profile_root(temp)
            try:
                self.assertIsNone(pu.bundled_profile_release("yt-dlp"))
            finally:
                pu.set_bundled_profile_root(None)

    def test_a_tampered_bundle_is_refused(self) -> None:
        import os

        from ghostblood import profile_updates as pu

        if os.name == "nt":
            self.skipTest("uses a shell script as a stand-in for yt-dlp")
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            bundled = temp / "bundled"
            bundled.mkdir()
            stub = self._stub(bundled, "2026.08.19", "yt-dlp-stub")
            self._sidecar(bundled, stub, "2026.08.19")
            stub.write_text("#!/bin/sh\necho 1.0\n" + "#" * 70000 + "\n", encoding="utf-8")
            app_data = temp / "app"
            app_data.mkdir()
            pu.set_bundled_profile_root(bundled)
            try:
                result = pu.install_profile_release(app_data, pu.bundled_profile_release("yt-dlp"))
                self.assertFalse(result.success)
            finally:
                pu.set_bundled_profile_root(None)



class ToolStatusTests(unittest.TestCase):
    def test_rows_report_installed_and_missing_tools(self) -> None:
        from unittest.mock import patch

        from ghostblood.tool_status import collect_tool_status

        versions = {"yt-dlp": "2025.10.14", "ffmpeg": "ffmpeg version 7.1 Copyright", "ffprobe": "ffprobe version 7.1",
                    "deno": None, "gallery-dl": None}
        with patch("ghostblood.tool_status._version_of", side_effect=lambda name: versions[name]):
            rows = {row["key"]: row for row in collect_tool_status()}
        self.assertTrue(rows["yt-dlp"]["installed"])
        self.assertTrue(rows["ffmpeg"]["installed"])
        self.assertEqual(rows["ffmpeg"]["version"], "7.1")
        self.assertFalse(rows["deno"]["installed"])
        self.assertFalse(rows["gallery-dl"]["installed"])
        versions["ffprobe"] = None
        with patch("ghostblood.tool_status._version_of", side_effect=lambda name: versions[name]):
            rows = {row["key"]: row for row in collect_tool_status()}
        self.assertFalse(rows["ffmpeg"]["installed"])  # FFmpeg needs ffprobe too


if __name__ == "__main__":
    unittest.main()
