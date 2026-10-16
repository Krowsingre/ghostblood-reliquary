from __future__ import annotations

import importlib
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from ghostblood.dependency_contract import (
    DEPENDENCY_CONTRACTS,
    assess_dependency_version,
    extract_dependency_version,
    version_at_least,
)
from ghostblood import runtime_tools

def _load_runtime_setup_without_qt():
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
    return module, saved


def _restore_runtime_setup_modules(saved):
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



class DependencyContractTests(unittest.TestCase):
    def test_manifest_owns_all_private_media_dependencies(self) -> None:
        self.assertEqual(
            set(DEPENDENCY_CONTRACTS),
            {"yt-dlp", "gallery-dl", "deno", "ffmpeg", "ffprobe"},
        )
        self.assertEqual(DEPENDENCY_CONTRACTS["gallery-dl"].minimum_version, "1.32.10")
        self.assertEqual(DEPENDENCY_CONTRACTS["yt-dlp"].minimum_version, "2026.08.19")
        self.assertEqual(DEPENDENCY_CONTRACTS["deno"].minimum_version, "2.3.0")

    def test_gallery_dev_banner_compares_by_program_version_not_build_date(self) -> None:
        raw = "1.32.10:2026.08.30"
        self.assertEqual(extract_dependency_version("gallery-dl", raw), "1.32.10")
        self.assertTrue(assess_dependency_version("gallery-dl", raw).compatible)
        self.assertFalse(assess_dependency_version("gallery-dl", "1.32.9").compatible)

    def test_yt_dlp_date_versions_compare_numerically(self) -> None:
        self.assertFalse(version_at_least("2026.08.18", "2026.08.19"))
        self.assertTrue(version_at_least("2026.08.19", "2026.08.19"))
        self.assertTrue(version_at_least("2026.08.20.234504", "2026.08.19"))

    def test_ffmpeg_without_numeric_floor_still_uses_executable_probe_contract(self) -> None:
        state = assess_dependency_version("ffmpeg", "ffmpeg development build")
        self.assertTrue(state.available)
        self.assertTrue(state.compatible)

    def test_sandbox_ready_rejects_runnable_but_incompatible_profile(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            app_data = Path(temporary)
            executable = runtime_tools.sandbox_profile_executable(app_data, "gallery-dl")
            executable.parent.mkdir(parents=True, exist_ok=True)
            executable.write_bytes(b"fixture")
            with patch.object(runtime_tools, "_probe_version", return_value="1.32.9"):
                self.assertFalse(
                    runtime_tools.sandbox_program_ready("gallery-dl", app_data=app_data)
                )
            with patch.object(runtime_tools, "_probe_version", return_value="1.32.10"):
                self.assertTrue(
                    runtime_tools.sandbox_program_ready("gallery-dl", app_data=app_data)
                )


class InitialSetupCompatibilityTests(unittest.TestCase):
    def test_existing_old_gallery_profile_reenters_initial_setup(self) -> None:
        setup, saved = _load_runtime_setup_without_qt()
        self.addCleanup(_restore_runtime_setup_modules, saved)

        class FakeStore:
            def __init__(self, _path):
                pass

            def load(self):
                return [
                    types.SimpleNamespace(handler="yt-dlp"),
                    types.SimpleNamespace(handler="gallery-dl"),
                ]

        states = {
            "yt-dlp": types.SimpleNamespace(compatible=True, version="2026.08.19"),
            "gallery-dl": types.SimpleNamespace(compatible=False, version="1.32.9"),
        }
        runtime_states = tuple(
            types.SimpleNamespace(name=name, available=True, compatible=True)
            for name in ("deno", "ffmpeg", "ffprobe")
        )
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(setup, "configure_sandbox_runtime"), \
             patch.object(setup, "installed_profile_state", side_effect=lambda _root, h: states[h]), \
             patch.object(setup, "runtime_dependency_states", return_value=runtime_states), \
             patch.object(setup, "ProfileStore", FakeStore):
            root = Path(temporary)
            assessment = setup.assess_initial_setup(root, root / "profiles.json")

        self.assertFalse(assessment.complete)
        self.assertEqual(assessment.ready_handlers, ("yt-dlp",))
        self.assertEqual(assessment.missing_handlers, ("gallery-dl",))
        self.assertEqual(assessment.incompatible_handlers, ("gallery-dl",))

    def test_old_deno_is_a_runtime_repair_condition(self) -> None:
        setup, saved = _load_runtime_setup_without_qt()
        self.addCleanup(_restore_runtime_setup_modules, saved)

        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(setup, "configure_sandbox_runtime"), \
             patch.object(setup, "_run_version") as version_probe:
            root = Path(temporary)
            for name in ("deno", "ffmpeg", "ffprobe"):
                executable = setup.sandbox_tool_executable(root, name)
                executable.parent.mkdir(parents=True, exist_ok=True)
                executable.write_bytes(b"fixture")
            version_probe.side_effect = lambda _path, name: {
                "deno": "deno 2.2.9",
                "ffmpeg": "ffmpeg version 8.0",
                "ffprobe": "ffprobe version 8.0",
            }[name]
            missing = setup.missing_runtime_dependencies(root)

        self.assertEqual(missing, ("deno",))


if __name__ == "__main__":
    unittest.main()
