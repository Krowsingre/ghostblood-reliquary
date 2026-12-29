from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import ghostblood
from ghostblood.config import APP_VERSION
from ghostblood.runtime_tools import (
    configure_sandbox_runtime,
    private_deno_path,
    sandbox_which,
    ytdlp_js_runtime_args,
)
from ghostblood.version import FOOTER_VERSION, RELEASE_SLUG, VERSION_NUMBER
from tools.verify_release import (
    EXPECTED_OST_TRACKS,
    REQUIRED_ASSETS,
    REQUIRED_RUNTIME_FILES,
    verify_release,
)

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _build_fake_release(root: Path) -> Path:
    release = root / "Ghostblood Reliquary"
    internal = release / "_internal" / "data" / "ost"
    internal.mkdir(parents=True)
    (release / "Ghostblood Reliquary.exe").write_bytes(b"exe")
    for asset in REQUIRED_ASSETS:
        (internal / asset).write_bytes(b"asset")
    for index in range(EXPECTED_OST_TRACKS):
        (internal / f"track-{index + 1:02d}.mp3").write_bytes(b"track")
    return release


class ReleaseIntegrityTests(unittest.TestCase):
    def test_version_strings_have_one_source(self) -> None:
        self.assertEqual(ghostblood.__version__, f"{VERSION_NUMBER}-alpha")
        self.assertEqual(APP_VERSION, f"v{VERSION_NUMBER} Alpha")
        self.assertEqual(FOOTER_VERSION, f"v{VERSION_NUMBER} alpha")
        config = (PROJECT_ROOT / "ghostblood" / "config.py").read_text(encoding="utf-8")
        pages = (PROJECT_ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        preferences = (PROJECT_ROOT / "ghostblood" / "preferences.py").read_text(encoding="utf-8")
        self.assertIn("from .version import APP_VERSION", config)
        self.assertIn("from .version import FOOTER_VERSION", pages)
        self.assertIn("from .version import APP_VERSION, FOOTER_VERSION", preferences)

    def test_active_tests_are_feature_named(self) -> None:
        names = {path.name for path in (PROJECT_ROOT / "tests").glob("test_*.py")}
        self.assertEqual(
            names,
            {
                "test_appearance_and_music.py",
                "test_audio_extraction.py",
                "test_current_architecture.py",
                "test_dependency_contract.py",
                "test_download_location_plan.py",
                "test_download_pipeline_reliability.py",
                "test_download_queue.py",
                "test_transfer_safety.py", "test_server_publish.py", "test_nearby_approval.py", "test_optional_deno.py", "test_resume_disposition.py", "test_failure_evidence.py", "test_gallery_dl_isolation.py", "test_dynamic_media_types.py", "test_sign_in_scope.py", "test_server_sessions.py", "test_cancel_responsiveness.py", "test_queue_cancel.py", "test_preview_session.py", "test_tool_download_quit.py", "test_background_tool_refresh.py", "test_state_files.py", "test_operation_registry.py", "test_app_update.py",
                "test_runtime_update_rollback.py",
                "test_runtime_recovery.py",
                "test_compatibility_fixtures.py",
                "test_optional_tools.py", "test_site_login.py", "test_parallel_downloads.py", "test_nearby_transfer.py", "test_transfer_page.py", "test_servers.py", "test_sync.py", "test_sigil_rail.py", "test_title_bar_focus.py", "test_transfer_missing_packages.py",
                "test_download_setup_refinement.py",
                "test_sign_ins_audio_format_acceleration.py",
                "test_execution_plan.py",
                "test_function_bar_folder_browser.py",
                "test_gallery_selection.py",
                "test_multi_source_discovery.py",
                "test_medium_issue_fixes.py",
                "test_handler_routing.py",
                "test_initial_setup.py",
                "test_gui_runtime.py",
                "test_local_media_e2e.py",
                "test_profile_updates.py",
                "test_radio_extender_centering.py",
                "test_launch_transition_hardening.py",
                "test_media_identity.py",
                "test_launch_footer_and_filter.py",
                "test_release_integrity.py",
                "test_source_resolver_streaming.py",
                "test_startup_speed.py",
                "test_startup_bootstrap.py",
                "test_unified_resolution_integration.py",
                "test_update_transactions.py",
                "test_video_player_overlay.py",
                "test_windows_shell_browser_native.py",
            },
        )

    def test_final_explorer_release_gate_has_one_canonical_architecture(self) -> None:
        gate = (PROJECT_ROOT / "BUILD_AND_TEST_WINDOWS.bat").read_text(encoding="utf-8")
        self.assertIn("pass38-final-explorer-acceptance.json", gate)
        self.assertIn("native-explorer-browser.json", gate)
        self.assertNotIn("pass32-explorer-acceptance.json", gate)
        self.assertNotIn("pass37-explorer-owned-viewport.json", gate)
        self.assertFalse((PROJECT_ROOT / "run-explorer-owned-diagnostic.bat").exists())
        self.assertFalse((PROJECT_ROOT / "run-explorer-direct-diagnostic.bat").exists())

    def test_historical_root_logs_are_not_active_files(self) -> None:
        self.assertFalse((PROJECT_ROOT / "TASKS.md").exists())
        self.assertFalse((PROJECT_ROOT / "TEST_RESULTS.txt").exists())
        self.assertTrue((PROJECT_ROOT / "docs" / "CLEANUP_REPORT.md").is_file())
        self.assertTrue((PROJECT_ROOT / "docs" / "RELEASE.md").is_file())

    def test_source_and_frozen_launches_use_the_same_app_data_sandbox(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            app_data = Path(temp_name) / "app-data"
            root = configure_sandbox_runtime(app_data)
            deno = root / "tools" / ("deno.exe" if os.name == "nt" else "deno")
            deno.write_bytes(b"deno")
            self.assertEqual(sandbox_which("deno"), str(deno))
            with mock.patch("ghostblood.runtime_tools._program_compatible", return_value=True):
                self.assertEqual(private_deno_path(), deno)
                self.assertEqual(ytdlp_js_runtime_args(), ["--js-runtimes", f"deno:{deno}"])
            # Application packaging status does not participate in active runtime lookup.
            # The configured sandbox root remains the only executable lookup root.
            self.assertEqual(sandbox_which("deno"), str(deno))

    def test_release_verifier_accepts_application_without_media_runtime(self) -> None:
        self.assertEqual(REQUIRED_RUNTIME_FILES, set())
        with tempfile.TemporaryDirectory() as temp_name:
            release = _build_fake_release(Path(temp_name))
            manifest = verify_release(release)
            self.assertEqual(
                manifest["file_count"],
                EXPECTED_OST_TRACKS + 1 + len(REQUIRED_ASSETS),
            )
            self.assertGreater(manifest["total_bytes"], 0)

    def test_release_verifier_rejects_bundled_media_runtime(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            release = _build_fake_release(Path(temp_name))
            runtime = release / "_internal" / "handler_runtime"
            runtime.mkdir(parents=True)
            (runtime / "yt-dlp.exe").write_bytes(b"runtime")
            with self.assertRaisesRegex(ValueError, "must not be bundled"):
                verify_release(release)


    def test_release_verifier_rejects_loose_media_runtime_executable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            release = _build_fake_release(Path(temp_name))
            (release / "_internal" / "deno.exe").write_bytes(b"runtime")
            with self.assertRaisesRegex(ValueError, "must not be bundled"):
                verify_release(release)

    def test_release_verifier_rejects_development_files(self) -> None:
        with tempfile.TemporaryDirectory() as temp_name:
            release = _build_fake_release(Path(temp_name))
            (release / "_internal" / "tests").mkdir()
            (release / "_internal" / "tests" / "test_old.py").write_text("", encoding="utf-8")
            with self.assertRaises(ValueError):
                verify_release(release)

    def test_build_script_runs_clean_source_and_release_checks(self) -> None:
        build = (PROJECT_ROOT / "build-windows-folder.bat").read_text(encoding="utf-8")
        self.assertIn("rmdir /s /q build", build)
        self.assertIn("rmdir /s /q dist", build)
        self.assertIn("tools\\clean_generated.py", build)
        self.assertIn("tools\\check_source.py", build)
        self.assertIn("unittest discover -s tests -v", build)
        self.assertIn("QT_QPA_PLATFORM=offscreen", build)
        self.assertIn("import PySide6", build)
        self.assertIn("unittest tests.test_gui_runtime -v", build)
        self.assertIn("tools\\verify_release.py", build)
        self.assertIn("requirements-build.txt", build)
        self.assertNotIn("ghostblood-handler.spec", build)
        self.assertNotIn("handler_runtime", build)
        self.assertNotIn("ffmpeg.exe", build)
        self.assertNotIn("deno.exe", build)

        native = (PROJECT_ROOT / "BUILD_AND_TEST_WINDOWS.bat").read_text(encoding="utf-8")
        self.assertIn("tools\\verify_release.py", native)
        self.assertIn("Initial Setup installs them into Ghostblood's app-data sandbox", native)
        self.assertNotIn("where ffmpeg.exe", native.lower())
        self.assertNotIn("where deno.exe", native.lower())
        self.assertNotIn("_internal\\handler_runtime\\yt-dlp.exe", native.lower())
        self.assertNotIn("_internal\\media_tools\\deno.exe", native.lower())

    def test_windows_native_gate_uses_current_release_and_strict_required_suites(self) -> None:
        native = (PROJECT_ROOT / "BUILD_AND_TEST_WINDOWS.bat").read_text(encoding="utf-8")
        release_notes = (PROJECT_ROOT / "WINDOWS_NATIVE_RELEASE.txt").read_text(encoding="utf-8")
        checklist = (PROJECT_ROOT / "docs" / "WINDOWS_VALIDATION_PASS6.md").read_text(encoding="utf-8")
        pass27 = (PROJECT_ROOT / "docs" / "PASS27_WORKFLOW_RUNTIME_ACCEPTANCE.md").read_text(encoding="utf-8")
        pass38 = (PROJECT_ROOT / "docs" / "PASS38_FINAL_EXPLORER_ACCEPTANCE.md").read_text(encoding="utf-8")
        strict_runner = (PROJECT_ROOT / "tools" / "strict_unittest.py").read_text(encoding="utf-8")

        self.assertIn("from ghostblood.version import RELEASE_SLUG", native)
        self.assertIn("Ghostblood_Reliquary_%RELEASE_SLUG%_Windows_x64.zip", native)
        self.assertIn("tools\\strict_unittest.py", native)
        self.assertIn("tests.test_gui_runtime tests.test_profile_updates", native)
        self.assertIn("tests.test_local_media_e2e", native)
        self.assertIn("tests.test_windows_shell_browser_native", native)
        self.assertIn("pass38-final-explorer-acceptance.json", native)
        self.assertIn("native-explorer-browser.json", native)
        self.assertIn("pass27-workflow-runtime.json", native)
        self.assertIn("pass35-media-regression.json", native)
        self.assertIn("tests.test_download_setup_refinement tests.test_dependency_contract tests.test_initial_setup", native)
        self.assertIn("yt-dlp gallery-dl deno ffmpeg ffprobe", native)
        self.assertNotIn("Ghostblood_Reliquary_v1.1.0_alpha", native)
        self.assertIn(f"Ghostblood_Reliquary_{RELEASE_SLUG}_Windows_x64.zip", release_notes)
        self.assertNotIn("Ghostblood_Reliquary_v1.1.0_alpha", release_notes)
        self.assertIn("fail if any test fails, errors, or skips", strict_runner)
        self.assertIn("Media contract and capability acceptance", checklist)
        self.assertIn("Execution plan, queue, and refresh acceptance", checklist)
        self.assertIn("Staging, verification, and publication acceptance", checklist)
        self.assertIn("Progress, cancellation, and live recording acceptance", checklist)
        self.assertIn("Pass 27 original-failure regression", checklist)
        self.assertIn("KeyError: 'created_at'", pass27)
        self.assertIn("_continue_queue_setup", pass27)
        self.assertIn("1.32.10 or newer", pass27)
        pass35 = (PROJECT_ROOT / "docs" / "PASS35_MEDIA_WORKFLOW_ACCEPTANCE.md").read_text(encoding="utf-8")
        self.assertIn("0sAmEvNbTxiBiNYjgi", pass35)
        self.assertIn("audioFile[id]", pass35)
        self.assertIn("--simulate --range 1", pass35)
        self.assertIn("verify_pass35_media_source.py", pass35)
        self.assertIn("pass38-final-explorer-acceptance.json", pass38)
        self.assertIn("desktop pixels", pass38)
        self.assertIn("SHELLDLL_DefView", pass38)
        self.assertIn("moving the real Ghostblood window", pass38)


if __name__ == "__main__":
    unittest.main()
