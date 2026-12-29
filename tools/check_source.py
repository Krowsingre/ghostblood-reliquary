from __future__ import annotations

import ast
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ACTIVE_TEST_FILES = {
    "test_background_tool_refresh.py",
    "test_cancel_responsiveness.py",
    "test_compatibility_fixtures.py",
    "test_dynamic_media_types.py",
    "test_failure_evidence.py",
    "test_gallery_dl_isolation.py",
    "test_gallery_selection.py",
    "test_multi_source_discovery.py",
    "test_medium_issue_fixes.py",
    "test_nearby_approval.py",
    "test_nearby_transfer.py",
    "test_operation_registry.py",
    "test_optional_deno.py",
    "test_optional_tools.py",
    "test_parallel_downloads.py",
    "test_preview_session.py",
    "test_queue_cancel.py",
    "test_resume_disposition.py",
    "test_runtime_recovery.py",
    "test_runtime_update_rollback.py",
    "test_server_publish.py",
    "test_server_sessions.py",
    "test_servers.py",
    "test_sigil_rail.py",
    "test_sign_in_scope.py",
    "test_site_login.py",
    "test_startup_speed.py",
    "test_state_files.py",
    "test_sync.py",
    "test_title_bar_focus.py",
    "test_tool_download_quit.py",
    "test_transfer_missing_packages.py",
    "test_transfer_page.py",
    "test_transfer_safety.py",
    "test_app_update.py",
    "test_appearance_and_music.py",
    "test_audio_extraction.py",
    "test_current_architecture.py",
    "test_dependency_contract.py",
    "test_download_location_plan.py",
    "test_download_pipeline_reliability.py",
    "test_download_queue.py",
    "test_download_setup_refinement.py",
    "test_sign_ins_audio_format_acceleration.py",
    "test_execution_plan.py",
    "test_function_bar_folder_browser.py",
    "test_gui_runtime.py",
    "test_handler_routing.py",
    "test_initial_setup.py",
    "test_local_media_e2e.py",
    "test_profile_updates.py",
    "test_radio_extender_centering.py",
    "test_launch_transition_hardening.py",
    "test_media_identity.py",
    "test_launch_footer_and_filter.py",
    "test_release_integrity.py",
    "test_source_resolver_streaming.py",
    "test_startup_bootstrap.py",
    "test_unified_resolution_integration.py",
    "test_update_transactions.py",
    "test_video_player_overlay.py",
    "test_windows_shell_browser_native.py",
}
FORBIDDEN_GENERATED_PARTS = {
    "__pycache__",
    ".git",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
}
FORBIDDEN_SUFFIXES = {".pyc", ".pyo", ".bak", ".tmp"}
FORBIDDEN_ROOT_FILES = {"TASKS.md", "TEST_RESULTS.txt"}


def main() -> int:
    failures: list[str] = []

    for path in PROJECT_ROOT.rglob("*"):
        relative = path.relative_to(PROJECT_ROOT)
        if relative.parts and relative.parts[0] == ".git":
            continue  # a git checkout's own metadata, never part of the release
        if any(part in FORBIDDEN_GENERATED_PARTS for part in relative.parts):
            failures.append(f"generated path: {relative}")
        if path.is_file() and path.suffix.lower() in FORBIDDEN_SUFFIXES:
            failures.append(f"generated file: {relative}")

    for filename in FORBIDDEN_ROOT_FILES:
        if (PROJECT_ROOT / filename).exists():
            failures.append(f"obsolete root file: {filename}")

    production_hashes: dict[bytes, Path] = {}
    production_sources: dict[str, str] = {}
    dependency_graph: dict[str, set[str]] = {}
    production_paths = sorted((PROJECT_ROOT / "ghostblood").glob("*.py"))
    production_modules = {path.stem for path in production_paths}
    for path in production_paths:
        source = path.read_text(encoding="utf-8")
        production_sources[path.name] = source
        dependency_graph[path.stem] = set()
        try:
            tree = ast.parse(source, filename=str(path))
        except SyntaxError as exc:
            failures.append(f"syntax error: {path.name}: {exc}")
            continue

        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module:
                dependency = node.module.split(".", 1)[0]
                if dependency in production_modules:
                    dependency_graph[path.stem].add(dependency)

        top_level_names: set[str] = set()
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name in top_level_names:
                    failures.append(
                        f"duplicate top-level definition: {path.name}:{node.name}"
                    )
                top_level_names.add(node.name)
            if isinstance(node, ast.ClassDef):
                member_names: set[str] = set()
                for member in node.body:
                    if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        if member.name in member_names:
                            failures.append(
                                f"duplicate method definition: "
                                f"{path.name}:{node.name}.{member.name}"
                            )
                        member_names.add(member.name)

        payload = source.encode("utf-8")
        if payload.strip():
            previous = production_hashes.get(payload)
            if previous is not None:
                failures.append(
                    f"duplicate production module content: {previous.name} and {path.name}"
                )
            else:
                production_hashes[payload] = path

    pages_source = production_sources.get("pages.py", "")
    preferences_source = production_sources.get("preferences.py", "")
    player_source = production_sources.get("video_player.py", "")
    chrome_source = production_sources.get("chrome.py", "")
    window_source = production_sources.get("window.py", "")
    controller_source = production_sources.get("download_controller.py", "")
    downloader_source = production_sources.get("downloader.py", "")
    resolver_source = production_sources.get("source_resolver.py", "")
    themes_source = production_sources.get("themes.py", "")
    runtime_source = production_sources.get("runtime_tools.py", "")
    paths_source = production_sources.get("paths.py", "")
    profiles_source = production_sources.get("profiles.py", "")
    config_source = production_sources.get("config.py", "")
    transaction_source = production_sources.get("update_transaction.py", "")
    profile_update_source = production_sources.get("profile_updates.py", "")
    runtime_setup_source = production_sources.get("runtime_setup.py", "")
    startup_source = production_sources.get("startup_bootstrap.py", "")
    execution_plan_source = production_sources.get("execution_plan.py", "")
    dependency_contract_source = production_sources.get("dependency_contract.py", "")
    media_identity_source = production_sources.get("media_identity.py", "")

    boundary_checks = (
        ("class PreferencesPage", pages_source, False, "PreferencesPage leaked back into pages.py"),
        ("class PreferencesPage", preferences_source, True, "PreferencesPage missing from preferences.py"),
        ("class MediaPlayerPage", pages_source, False, "MediaPlayerPage leaked back into pages.py"),
        ("class MediaPlayerPage", player_source, True, "MediaPlayerPage missing from video_player.py"),
        ("class TitleControlButton", window_source, False, "title chrome leaked back into window.py"),
        ("class TitleControlButton", chrome_source, True, "title chrome missing from chrome.py"),
        ("DownloadWorkflowMixin, QWidget):", window_source, True, "GhostbloodWindow no longer uses DownloadWorkflowMixin"),
        ("class DownloadWorkflowMixin", controller_source, True, "download workflow mixin missing"),
        ("class SourceInspectionResult", downloader_source, False, "duplicate source inspection result returned"),
        ("def probe_profile", resolver_source, False, "duplicate immediate resolver probe returned"),
        ("ghostblood_overrides", themes_source, False, "legacy stylesheet override layer returned"),
        ("def migrate_legacy_runtime(", runtime_source, False, "obsolete runtime migration returned"),
        ("handler-updates", runtime_source, False, "obsolete handler-update storage scan returned"),
        ("def _legacy_packaged_internal_root(", runtime_source, False, "obsolete packaged-runtime migration returned"),
        ("def _migrate_legacy_app_data(", paths_source, False, "obsolete application-data migration returned"),
        ("LEGACY_APP_NAME", config_source + paths_source, False, "obsolete application-name compatibility returned"),
        ("packaged_ost.mkdir", paths_source, False, "packaged resources became writable again"),
        ("def _mark_hidden_windows(", paths_source, False, "packaged-resource mutation returned"),
        ("def _infer_handler(", profiles_source, False, "obsolete profile-schema inference returned"),
        ("class UpdateTransaction", transaction_source, True, "transactional update layer missing"),
        ("def recover_interrupted_update(", transaction_source, True, "interrupted update recovery missing"),
        ("def publish_last_known_good(", transaction_source, True, "Last Known Good persistence missing"),
        ('label="profile-update-set"', profile_update_source, True, "profile updates are no longer one transaction"),
        ('label="runtime-dependency-update"', runtime_setup_source, True, "runtime activation is no longer transactional"),
        ("def perform_initial_setup(", runtime_setup_source, True, "Initial Setup workflow missing"),
        ('label="initial-setup-profiles"', runtime_setup_source, True, "Initial Setup profiles are no longer transactional"),
        ("def initial_setup_state_path(", runtime_setup_source, True, "durable Initial Setup state missing"),
        ("def perform_startup_bootstrap(", startup_source, True, "startup bootstrap coordinator missing"),
        ("active_update_root(app_data).exists()", runtime_source, True, "unsafe interrupted-update startup guard missing"),
        ("cleanup_stale_startup_state", startup_source, True, "stale startup cleanup missing"),
        ("class DownloadFailureKind", downloader_source, True, "download failure classification layer missing"),
        ("def _emit_ytdlp_transfer_progress", downloader_source, True, "yt-dlp progress coalescing missing"),
        ("def _reconcile_completed_output", downloader_source, True, "final-output reconciliation missing"),
        ("class ExecutionPlan", execution_plan_source, True, "canonical execution plan missing"),
        ("def build_execution_plan", execution_plan_source, True, "execution plan builder missing"),
        ("def queue_items_from_source", execution_plan_source, True, "per-item queue planner missing"),
        ("def source_item_key", media_identity_source, True, "stable media identity layer missing"),
        ("v2:", media_identity_source, True, "versioned media identity contract missing"),
        ("def _quality_sort", downloader_source, False, "quality sorting duplicated outside execution plan"),
        ("def _format_selector", downloader_source, False, "format selection duplicated outside execution plan"),
        ("ResolutionState.RUNTIME_FAILURE", resolver_source, True, "runtime-first resolver classification missing"),
        ("DEPENDENCY_CONTRACTS", dependency_contract_source, True, "central dependency compatibility manifest missing"),
        ('"gallery-dl": DependencyContract(', dependency_contract_source, True, "gallery-dl compatibility contract missing"),
        ('minimum_version="1.32.10"', dependency_contract_source, True, "gallery-dl minimum compatibility version missing"),
        ("assess_dependency_version", runtime_source, True, "sandbox readiness is no longer contract-aware"),
        ("require_compatible_version", profile_update_source, True, "profile activation no longer enforces the compatibility contract"),
        ("runtime_dependency_states(app_data)", runtime_setup_source, True, "Initial Setup no longer derives runtime health from compatibility states"),
    )
    for token, source, should_exist, message in boundary_checks:
        if (token in source) != should_exist:
            failures.append(message)

    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(module: str, trail: list[str]) -> None:
        if module in visited:
            return
        if module in visiting:
            try:
                start = trail.index(module)
            except ValueError:
                start = 0
            cycle = trail[start:] + [module]
            failures.append(f"production import cycle: {' -> '.join(cycle)}")
            return
        visiting.add(module)
        trail.append(module)
        for dependency in sorted(dependency_graph.get(module, ())):
            visit(dependency, trail)
        trail.pop()
        visiting.remove(module)
        visited.add(module)

    for module in sorted(dependency_graph):
        visit(module, [])

    active_tests = {path.name for path in (PROJECT_ROOT / "tests").glob("test_*.py")}
    unexpected_tests = sorted(active_tests - ACTIVE_TEST_FILES)
    missing_tests = sorted(ACTIVE_TEST_FILES - active_tests)
    for name in unexpected_tests:
        failures.append(f"unexpected test module: {name}")
    for name in missing_tests:
        failures.append(f"missing test module: {name}")

    if failures:
        print("Source validation failed:")
        for failure in failures:
            print(f"- {failure}")
        return 1

    print("Source validation passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
