"""Ghostblood updates itself from its GitHub Releases (installer + in-app update)."""
from __future__ import annotations

import hashlib
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PySide6.QtWidgets import QApplication

from ghostblood import app_update
from ghostblood.app_update_ui import AppUpdateMixin

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 64


def _payload(**overrides):
    payload = {
        "tag_name": "v1.2.12-alpha",
        "draft": False,
        "prerelease": False,
        "html_url": "https://github.com/Krowsingre/ghostblood-reliquary/releases/tag/v1.2.12-alpha",
        "assets": [
            {
                "name": "Ghostblood-Reliquary-Setup-1.2.12-alpha.exe",
                "browser_download_url": "https://example.invalid/setup.exe",
                "size": 1234,
                "digest": f"sha256:{SHA}",
            }
        ],
    }
    payload.update(overrides)
    return payload


class VersionTests(unittest.TestCase):
    def test_versions_order_like_releases(self) -> None:
        ordered = ["1.2.11-alpha", "1.2.11-beta", "1.2.11-rc1", "1.2.11", "v1.2.12-alpha", "1.3.0"]
        parsed = [app_update.parse_version(v) for v in ordered]
        self.assertEqual(parsed, sorted(parsed))
        self.assertTrue(app_update.is_newer("v1.2.12-alpha", "1.2.11-alpha"))
        self.assertFalse(app_update.is_newer("1.2.11-alpha", "1.2.11-alpha"))
        self.assertFalse(app_update.is_newer("1.2.10", "1.2.11-alpha"))

    def test_rejects_what_is_not_a_version(self) -> None:
        for text in ("latest", "1.2", "1.2.3-nightly"):
            with self.assertRaises(ValueError):
                app_update.parse_version(text)


class ReleaseTests(unittest.TestCase):
    def test_reads_installer_and_github_digest(self) -> None:
        release = app_update.release_from_payload(_payload())
        self.assertEqual(release.version, "1.2.12-alpha")
        self.assertEqual(release.sha256, SHA)
        self.assertEqual(release.installer_size, 1234)

    def test_falls_back_to_the_published_checksum_file(self) -> None:
        payload = _payload()
        payload["assets"][0].pop("digest")
        payload["assets"].append(
            {
                "name": "Ghostblood-Reliquary-Setup-1.2.12-alpha.exe.sha256",
                "browser_download_url": "https://example.invalid/setup.exe.sha256",
            }
        )
        fetched = []
        release = app_update.release_from_payload(
            payload, lambda url: fetched.append(url) or f"{'b' * 64}  setup.exe"
        )
        self.assertEqual(release.sha256, "b" * 64)
        self.assertEqual(fetched, ["https://example.invalid/setup.exe.sha256"])

    def test_refuses_a_release_it_cannot_verify_or_use(self) -> None:
        no_hash = _payload()
        no_hash["assets"][0].pop("digest")
        two = _payload()
        two["assets"].append(dict(two["assets"][0], name="Ghostblood-Reliquary-Setup-other.exe"))
        for payload in (
            no_hash,
            two,
            _payload(assets=[]),
            _payload(draft=True),
            _payload(prerelease=True),
            _payload(tag_name="nightly"),
        ):
            with self.assertRaises(app_update.AppUpdateError):
                app_update.release_from_payload(payload, lambda _url: "")

    def test_current_or_older_release_is_not_offered(self) -> None:
        current = _payload(tag_name="v1.2.11-alpha")
        self.assertIsNone(app_update.check_for_update(lambda _url: current, current="1.2.11-alpha"))
        newer = app_update.check_for_update(lambda _url: _payload(), current="1.2.11-alpha")
        self.assertEqual(newer.tag, "v1.2.12-alpha")

    def test_asks_github_for_this_project_only(self) -> None:
        asked = []
        app_update.check_for_update(lambda url: asked.append(url) or _payload(), current="1.2.11-alpha")
        self.assertEqual(asked, ["https://api.github.com/repos/Krowsingre/ghostblood-reliquary/releases/latest"])


class InstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)

    def _release(self, data: bytes, sha: str | None = None):
        return app_update.AppRelease(
            version="1.2.12-alpha",
            tag="v1.2.12-alpha",
            installer_name="Ghostblood-Reliquary-Setup-1.2.12-alpha.exe",
            installer_url="https://example.invalid/setup.exe",
            installer_size=len(data),
            sha256=sha or hashlib.sha256(data).hexdigest(),
            page_url="",
        )

    def _fake_download(self, data: bytes):
        def download(url, destination, **_kwargs):
            Path(destination).write_bytes(data)
            return hashlib.sha256(data).hexdigest()

        return download

    def test_a_verified_installer_is_kept(self) -> None:
        with mock.patch("ghostblood.profile_updates._download_file", self._fake_download(b"setup")):
            path = app_update.download_installer(self._release(b"setup"), self.folder)
        self.assertEqual(path.read_bytes(), b"setup")
        self.assertTrue(app_update.verify_file(path, hashlib.sha256(b"setup").hexdigest()))

    def test_a_wrong_checksum_deletes_the_file_and_runs_nothing(self) -> None:
        with mock.patch("ghostblood.profile_updates._download_file", self._fake_download(b"tampered")):
            with self.assertRaises(app_update.AppUpdateError):
                app_update.download_installer(self._release(b"setup"), self.folder)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_installer_runs_silently_and_detached(self) -> None:
        calls = []
        app_update.launch_installer(self.folder / "setup.exe", popen=lambda *a, **k: calls.append((a, k)))
        (args,), kwargs = calls[0]
        self.assertEqual(args[1:], ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS"])
        self.assertTrue(kwargs["close_fds"])

    def test_only_the_installed_windows_app_replaces_itself(self) -> None:
        with mock.patch.object(app_update.sys, "frozen", False, create=True):
            self.assertFalse(app_update.can_install_updates())


class _Host(AppUpdateMixin):
    scale_factor = 1.0
    _WORKER_STOP_WAIT_MS = 2000

    def __init__(self, root: Path, *, busy: bool = False, auto: bool = True) -> None:
        self.paths = SimpleNamespace(app_data=root)
        self.settings = mock.MagicMock()
        self.settings.value.return_value = auto
        self.app_confirmation = mock.MagicMock()
        self._confirmation_active = False
        self._confirmation_transitioning = False
        self._confirmation_action = ""
        self._quit_confirmed = False
        self._busy = busy
        self.notices: list[tuple[str, str]] = []
        self.shown = 0
        self.closed = 0

    def _operation_active(self) -> bool:
        return self._busy

    def _profile_update_active(self) -> bool:
        return False

    def show_application_notice(self, heading: str, message: str) -> None:
        self.notices.append((heading, message))

    def show_application_confirmation(self, _action: str) -> None:
        self.shown += 1
        self._confirmation_active = True

    def hide_application_confirmation(self, on_finished=None) -> None:
        self._confirmation_active = False
        if callable(on_finished):
            on_finished()

    def close(self) -> None:
        self.closed += 1


def _wait_for(condition, seconds: float = 5.0) -> None:
    app = QApplication.instance()
    end = time.monotonic() + seconds
    while time.monotonic() < end and not condition():
        app.processEvents()
        time.sleep(0.02)


class WindowFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        QApplication.instance() or QApplication([])
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.release = app_update.release_from_payload(_payload())

    def test_start_up_check_is_silent_when_current_and_skipped_when_off(self) -> None:
        host = _Host(self.root)
        with mock.patch("ghostblood.app_update.check_for_update", return_value=None):
            self.assertTrue(host.start_app_update_check())
            _wait_for(lambda: not host.app_update_busy() and host._app_update_check_worker is None)
        self.assertEqual(host.notices, [])
        self.assertEqual(host.shown, 0)
        self.assertFalse(_Host(self.root, auto=False).start_app_update_check())

    def test_a_manual_check_reports_up_to_date_and_errors(self) -> None:
        host = _Host(self.root)
        with mock.patch("ghostblood.app_update.check_for_update", return_value=None):
            host.start_app_update_check(manual=True)
            _wait_for(lambda: host.notices)
        self.assertEqual(host.notices[0][0], "Ghostblood is up to date")
        host = _Host(self.root)
        with mock.patch("ghostblood.app_update.check_for_update", side_effect=OSError("offline")):
            host.start_app_update_check(manual=True)
            _wait_for(lambda: host.notices)
        self.assertEqual(host.notices[0], ("Could not check for updates", "offline"))

    def test_a_newer_release_is_offered_and_nothing_downloads_without_yes(self) -> None:
        host = _Host(self.root)
        with mock.patch("ghostblood.app_update.check_for_update", return_value=self.release), \
                mock.patch("ghostblood.app_update.can_install_updates", return_value=True), \
                mock.patch("ghostblood.app_update.download_installer") as download:
            host.start_app_update_check()
            _wait_for(lambda: host.shown)
            self.assertEqual(host._confirmation_action, "app-update")
            heading = host.app_confirmation.configure_confirmation.call_args.args[0]
            self.assertIn("1.2.12-alpha", heading)
            host._app_update_action_selected("cancel")
        download.assert_not_called()
        self.assertEqual(host.closed, 0)

    def test_source_copies_are_told_and_never_install(self) -> None:
        host = _Host(self.root)
        with mock.patch("ghostblood.app_update.check_for_update", return_value=self.release), \
                mock.patch("ghostblood.app_update.can_install_updates", return_value=False):
            host.start_app_update_check(manual=True)
            _wait_for(lambda: host.notices)
        self.assertIn("runs from source", host.notices[0][1])
        self.assertEqual(host.shown, 0)

    def test_yes_waits_for_running_work(self) -> None:
        host = _Host(self.root, busy=True)
        host._app_update_release = self.release
        with mock.patch("ghostblood.app_update.download_installer") as download:
            host._app_update_action_selected("confirm")
        download.assert_not_called()
        self.assertEqual(host._confirmation_action, "notice")

    def test_yes_downloads_verifies_runs_the_installer_and_closes(self) -> None:
        host = _Host(self.root)
        host._app_update_release = self.release
        installer = self.root / "updates" / self.release.installer_name
        with mock.patch("ghostblood.app_update.download_installer", return_value=installer), \
                mock.patch("ghostblood.app_update.launch_installer") as launch:
            host._app_update_action_selected("confirm")
            _wait_for(lambda: host.closed)
        launch.assert_called_once_with(installer)
        self.assertTrue(host._quit_confirmed)
        self.assertEqual(host.closed, 1)

    def test_a_failed_download_changes_nothing(self) -> None:
        host = _Host(self.root)
        host._app_update_release = self.release
        with mock.patch(
            "ghostblood.app_update.download_installer",
            side_effect=app_update.AppUpdateError("failed its SHA-256 check"),
        ), mock.patch("ghostblood.app_update.launch_installer") as launch:
            host._app_update_action_selected("confirm")
            _wait_for(lambda: host._confirmation_action == "notice")
        launch.assert_not_called()
        self.assertEqual(host.closed, 0)


class PackagingTests(unittest.TestCase):
    def test_installer_script_is_per_user_and_matches_the_updater(self) -> None:
        script = (ROOT / "installer" / "ghostblood.iss").read_text(encoding="utf-8")
        self.assertIn("PrivilegesRequired=lowest", script)
        self.assertIn("{localappdata}\\Programs", script)
        self.assertIn("CloseApplications=yes", script)
        self.assertIn("OutputBaseFilename=" + app_update.INSTALLER_PREFIX, script)
        self.assertIn("postinstall", script)
        self.assertNotIn("skipifsilent", script)  # the app opens again after a silent update

    def test_releases_are_published_only_from_a_version_tag(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "windows-build.yml").read_text(encoding="utf-8")
        self.assertIn("tags: ['v*']", workflow)
        self.assertIn("startsWith(github.ref, 'refs/tags/v')", workflow)

    def test_the_app_has_its_icon_everywhere(self) -> None:
        import struct

        data = (ROOT / "data" / "ghostblood.ico").read_bytes()
        _reserved, kind, count = struct.unpack_from("<HHH", data, 0)
        self.assertEqual(kind, 1)  # an icon file
        sizes = set()
        for index in range(count):
            width, height = struct.unpack_from("<BB", data, 6 + 16 * index)
            sizes.add((width or 256, height or 256))
        for size in ((16, 16), (32, 32), (48, 48), (256, 256)):
            self.assertIn(size, sizes)
        self.assertIn('icon=str(project_root / "data" / "ghostblood.ico")', (ROOT / "ghostblood.spec").read_text(encoding="utf-8"))
        script = (ROOT / "installer" / "ghostblood.iss").read_text(encoding="utf-8")
        self.assertIn("SetupIconFile=..\\data\\ghostblood.ico", script)
        self.assertIn('data" / "ghostblood.ico"', (ROOT / "ghostblood" / "app.py").read_text(encoding="utf-8"))

