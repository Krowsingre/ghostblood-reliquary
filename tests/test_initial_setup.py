from __future__ import annotations

import importlib
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


class InitialSetupTests(unittest.TestCase):
    def _load_runtime_setup(self):
        saved = {
            name: sys.modules.get(name)
            for name in ("PySide6", "PySide6.QtCore", "ghostblood.profile_updates", "ghostblood.runtime_setup")
        }
        sys.modules.pop("ghostblood.runtime_setup", None)
        if saved.get("ghostblood.profile_updates") is None:
            sys.modules.pop("ghostblood.profile_updates", None)
        if "PySide6" not in sys.modules:
            qtcore = types.ModuleType("PySide6.QtCore")

            class DummyQThread:
                def __init__(self, *args, **kwargs):
                    pass

            class DummySignal:
                def __init__(self, *args, **kwargs):
                    pass

                def emit(self, *args, **kwargs):
                    pass

                def connect(self, *args, **kwargs):
                    pass

            qtcore.QThread = DummyQThread
            qtcore.Signal = lambda *args, **kwargs: DummySignal()
            pyside = types.ModuleType("PySide6")
            pyside.QtCore = qtcore
            sys.modules["PySide6"] = pyside
            sys.modules["PySide6.QtCore"] = qtcore
        module = importlib.import_module("ghostblood.runtime_setup")
        self.addCleanup(self._restore_modules, saved)
        return module

    @staticmethod
    def _restore_modules(saved):
        sys.modules.pop("ghostblood.runtime_setup", None)
        if saved.get("ghostblood.profile_updates") is None:
            sys.modules.pop("ghostblood.profile_updates", None)
        else:
            sys.modules["ghostblood.profile_updates"] = saved["ghostblood.profile_updates"]
        for name in ("PySide6.QtCore", "PySide6"):
            original = saved.get(name)
            if original is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original
        original = saved.get("ghostblood.runtime_setup")
        if original is not None:
            sys.modules["ghostblood.runtime_setup"] = original

    def test_complete_existing_sandbox_is_component_derived(self) -> None:
        setup = self._load_runtime_setup()

        class FakeStore:
            def __init__(self, _path):
                pass

            def load(self):
                return [
                    types.SimpleNamespace(handler="yt-dlp"),
                    types.SimpleNamespace(handler="gallery-dl"),
                ]

        compatible_profile = types.SimpleNamespace(compatible=True, version="current")
        compatible_runtime = tuple(
            types.SimpleNamespace(name=name, available=True, compatible=True)
            for name in ("deno", "ffmpeg", "ffprobe")
        )
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(setup, "configure_sandbox_runtime"), \
             patch.object(setup, "installed_profile_state", return_value=compatible_profile), \
             patch.object(setup, "runtime_dependency_states", return_value=compatible_runtime), \
             patch.object(setup, "ProfileStore", FakeStore):
            root = Path(temporary)
            assessment = setup.assess_initial_setup(root, root / "profiles.json")

        self.assertTrue(assessment.complete)
        self.assertEqual(assessment.ready_handlers, ("gallery-dl", "yt-dlp"))
        self.assertEqual(assessment.missing_handlers, ())
        self.assertEqual(assessment.missing_runtime_tools, ())

    def test_already_complete_setup_writes_durable_complete_state(self) -> None:
        setup = self._load_runtime_setup()
        assessment = setup.InitialSetupAssessment(
            complete=True,
            ready_handlers=("gallery-dl", "yt-dlp"),
            registered_handlers=("gallery-dl", "yt-dlp"),
            missing_handlers=(),
            missing_runtime_tools=(),
        )
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(setup, "assess_initial_setup", return_value=assessment):
            root = Path(temporary)
            result = setup.perform_initial_setup(root, root / "profiles.json")
            payload = json.loads(result.state_file.read_text(encoding="utf-8"))

        self.assertTrue(result.success)
        self.assertEqual(payload["status"], "complete")
        self.assertEqual(payload["missing_handlers"], [])
        self.assertEqual(payload["missing_runtime_tools"], [])

    def test_runtime_failure_is_persisted_for_retry(self) -> None:
        setup = self._load_runtime_setup()
        incomplete = setup.InitialSetupAssessment(
            complete=False,
            ready_handlers=(),
            registered_handlers=(),
            missing_handlers=("yt-dlp", "gallery-dl"),
            missing_runtime_tools=("deno", "ffmpeg", "ffprobe"),
        )
        failure = setup.RuntimeInstallResult(False, "network unavailable")
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(setup, "assess_initial_setup", return_value=incomplete), \
             patch.object(setup, "install_runtime_dependencies", return_value=failure):
            root = Path(temporary)
            result = setup.perform_initial_setup(root, root / "profiles.json")
            payload = json.loads(result.state_file.read_text(encoding="utf-8"))

        self.assertFalse(result.success)
        self.assertEqual(payload["status"], "failed")
        self.assertIn("network unavailable", payload["message"])

    def test_profile_set_commits_as_one_initial_setup_transaction(self) -> None:
        setup = self._load_runtime_setup()
        before = setup.InitialSetupAssessment(
            complete=False,
            ready_handlers=(),
            registered_handlers=(),
            missing_handlers=("yt-dlp", "gallery-dl"),
            missing_runtime_tools=("deno", "ffmpeg", "ffprobe"),
        )
        after_runtime = setup.InitialSetupAssessment(
            complete=False,
            ready_handlers=(),
            registered_handlers=(),
            missing_handlers=("yt-dlp", "gallery-dl"),
            missing_runtime_tools=(),
        )
        complete = setup.InitialSetupAssessment(
            complete=True,
            ready_handlers=("gallery-dl", "yt-dlp"),
            registered_handlers=("gallery-dl", "yt-dlp"),
            missing_handlers=(),
            missing_runtime_tools=(),
        )
        releases = {
            "yt-dlp": types.SimpleNamespace(
                handler="yt-dlp", channel="stable", channel_label="Stable",
                version="1", tag="1", download_url="https://example.invalid/yt.exe",
                sha256="", size_bytes=100,
            ),
            "gallery-dl": types.SimpleNamespace(
                handler="gallery-dl", channel="stable", channel_label="Stable",
                version="1", tag="1", download_url="https://example.invalid/gallery.exe",
                sha256="", size_bytes=100,
            ),
        }
        transaction_labels = []

        class FakeTransaction:
            def __init__(self, _app_data, _targets, *, label):
                transaction_labels.append(label)
                self.active = False

            def begin(self):
                self.active = True
                return self

            def commit(self):
                self.active = False

            def rollback(self):
                self.active = False

        class FakeStore:
            def __init__(self, _path):
                pass

            def ensure_handler(self, _handler):
                return None

        def install_profile(_app_data, release, **_kwargs):
            return setup.ProfileInstallResult(
                handler=release.handler,
                channel=release.channel,
                version="1",
                success=True,
                message="installed",
            )

        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(setup, "assess_initial_setup", side_effect=[before, after_runtime, complete]), \
             patch.object(setup, "install_runtime_dependencies", return_value=setup.RuntimeInstallResult(True, "ready")), \
             patch.object(setup, "latest_profile_release", side_effect=lambda handler, _channel: releases[handler]), \
             patch.object(setup, "install_profile_release", side_effect=install_profile), \
             patch.object(setup, "UpdateTransaction", FakeTransaction), \
             patch.object(setup, "ProfileStore", FakeStore), \
             patch.object(
                 setup, "installed_profile_state",
                 return_value=types.SimpleNamespace(compatible=True, version="current"),
             ), \
             patch.object(setup, "configure_sandbox_runtime"):
            root = Path(temporary)
            result = setup.perform_initial_setup(root, root / "profiles.json")

        self.assertTrue(result.success)
        self.assertEqual(transaction_labels, ["initial-setup-profiles"])
        self.assertEqual({item.handler for item in result.profile_results}, {"yt-dlp", "gallery-dl"})


    def test_incompatible_gallery_profile_is_selectively_repaired(self) -> None:
        setup = self._load_runtime_setup()
        before = setup.InitialSetupAssessment(
            complete=False,
            ready_handlers=("yt-dlp",),
            registered_handlers=("gallery-dl", "yt-dlp"),
            missing_handlers=("gallery-dl",),
            missing_runtime_tools=(),
            incompatible_handlers=("gallery-dl",),
        )
        after_runtime = setup.InitialSetupAssessment(
            complete=False,
            ready_handlers=("yt-dlp",),
            registered_handlers=("gallery-dl", "yt-dlp"),
            missing_handlers=("gallery-dl",),
            missing_runtime_tools=(),
            incompatible_handlers=("gallery-dl",),
        )
        complete = setup.InitialSetupAssessment(
            complete=True,
            ready_handlers=("gallery-dl", "yt-dlp"),
            registered_handlers=("gallery-dl", "yt-dlp"),
            missing_handlers=(),
            missing_runtime_tools=(),
        )
        release = types.SimpleNamespace(
            handler="gallery-dl",
            channel="stable",
            channel_label="Stable",
            version="1.32.10",
            tag="v1.32.10",
            download_url="https://example.invalid/gallery-dl.exe",
            sha256="",
            size_bytes=100,
        )
        located: list[tuple[str, str]] = []
        installed: list[str] = []

        class FakeTransaction:
            def __init__(self, _app_data, _targets, *, label):
                self.label = label
                self.active = False

            def begin(self):
                self.active = True
                return self

            def commit(self):
                self.active = False

            def rollback(self):
                self.active = False

        class FakeStore:
            def __init__(self, _path):
                pass

            def ensure_handler(self, _handler):
                return None

        def locate(handler, channel):
            located.append((handler, channel))
            if handler != "gallery-dl":
                raise AssertionError(f"compatible profile was unnecessarily reinstalled: {handler}")
            return release

        def install(_app_data, selected_release, **_kwargs):
            installed.append(selected_release.handler)
            return setup.ProfileInstallResult(
                handler=selected_release.handler,
                channel=selected_release.channel,
                version=selected_release.version,
                success=True,
                message="installed",
            )

        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(setup, "assess_initial_setup", side_effect=[before, after_runtime, complete]), \
             patch.object(setup, "install_runtime_dependencies", return_value=setup.RuntimeInstallResult(True, "ready")), \
             patch.object(setup, "latest_profile_release", side_effect=locate), \
             patch.object(setup, "install_profile_release", side_effect=install), \
             patch.object(setup, "UpdateTransaction", FakeTransaction), \
             patch.object(setup, "ProfileStore", FakeStore), \
             patch.object(
                 setup, "installed_profile_state",
                 return_value=types.SimpleNamespace(compatible=True, version="1.32.10"),
             ), \
             patch.object(setup, "configure_sandbox_runtime"):
            root = Path(temporary)
            result = setup.perform_initial_setup(root, root / "profiles.json")

        self.assertTrue(result.success)
        self.assertTrue(result.assessment.complete)
        self.assertEqual(located, [("gallery-dl", "stable")])
        self.assertEqual(installed, ["gallery-dl"])


if __name__ == "__main__":
    unittest.main()
