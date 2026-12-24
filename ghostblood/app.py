from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from PySide6.QtCore import QSettings, QStandardPaths, QTimer
from PySide6.QtWidgets import QApplication

from .config import APP_NAME, ORGANIZATION_NAME
from .app_health import acquire_single_instance, install_crash_logging
from .launch import LaunchScreen, StartupRuntimeWorker
from .paths import AppPaths, resource_root
from .window import GhostbloodWindow


PAGE_CHOICES = ("home", "preferences", "guide", "downloads")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Ghostblood Reliquary application")
    parser.add_argument(
        "--page",
        choices=PAGE_CHOICES,
        default="home",
        help="Open a specific internal page for development testing.",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Open, exercise the interface, and close automatically.",
    )
    parser.add_argument(
        "--preview-page",
        action="store_true",
        help="Open the Preview page for development testing.",
    )
    parser.add_argument(
        "--screenshot",
        metavar="PATH",
        help="Save an application screenshot and close.",
    )
    return parser


def claim_instance_and_storage(app, paths, *, isolated: bool) -> bool:
    """Take the single-instance lock before touching shared storage (GB-008).

    A launch that loses the lock returns False having changed nothing: no crash
    log rotation, no session purge, no quit-time cleanup of the other
    instance's files. Isolated (smoke/screenshot) runs use their own AppData.
    """
    if not isolated:
        instance_lock = acquire_single_instance(paths.app_data)
        if instance_lock is None:
            return False
        app._ghostblood_instance_lock = instance_lock
    install_crash_logging(paths.logs)
    # Sign-ins are session-only: clear anything an earlier run or version left
    # on disk, and remove the short-lived cookie files again when the app quits.
    from .site_sessions import SiteSessionStore

    session_store = SiteSessionStore(paths.site_sessions)
    session_store.purge_stored_files()
    app.aboutToQuit.connect(session_store.remove_run_files)
    return True


def run(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    QApplication.setOrganizationName(ORGANIZATION_NAME)
    QApplication.setApplicationName(APP_NAME)
    QApplication.setStyle("Fusion")

    app = QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(True)

    # Lightweight storage discovery happens before the launch surface so the
    # launch uses the same saved interface scale as the main GUI. All runtime
    # preparation and main-window construction are then reflected by real
    # startup progress on the launch screen.
    if args.smoke_test or args.screenshot:
        # Smoke and screenshot runs get their own AppData (Qt's test locations),
        # so they never share a lock, sessions or caches with a real instance.
        QStandardPaths.setTestModeEnabled(True)
    try:
        paths = AppPaths.create()
    except Exception as exc:
        # Storage discovery happens before the normal startup worker. If that
        # boundary itself is unavailable, still show the packaged launch surface
        # and keep Home closed rather than terminating invisibly in the terminal.
        launch = LaunchScreen(resource_root() / "data", 1.0)
        launch.show()
        launch.raise_()
        launch.activateWindow()
        launch.set_startup_failure(
            f"Storage preparation failed: {str(exc) or exc.__class__.__name__}"
        )
        return app.exec()

    if not claim_instance_and_storage(app, paths, isolated=bool(args.smoke_test or args.screenshot)):
        from PySide6.QtWidgets import QMessageBox

        QMessageBox.information(
            None, APP_NAME, "Ghostblood is already running. Look for its window or taskbar icon."
        )
        return 0

    settings = QSettings(
        str(paths.settings / "ghostblood.ini"),
        QSettings.Format.IniFormat,
    )

    # Update on Startup: a newer version staged by an earlier run is swapped
    # in before any window opens. The helper waits for this process to exit.
    if not (args.smoke_test or args.screenshot):
        from . import app_update

        try:
            # "Restart to Update" in Preferences asks for one install even
            # when Update on Startup is off.
            install_now = settings.value(app_update.INSTALL_NOW_KEY, False, type=bool)
            if install_now:
                settings.remove(app_update.INSTALL_NOW_KEY)
                settings.sync()
            if install_now or settings.value(app_update.SETTING_KEY, True, type=bool):
                if app_update.apply_staged_update(paths.app_data):
                    return 0
            app_update.clean_after_update(paths.app_data)
        except Exception:
            # A failed update never stops Ghostblood from starting.
            pass

    # Build Home once, before launch is shown. Launch is a transparent child
    # overlay inside this same native window, so GhostbloodWindow.body remains
    # the one and only visible background and Windows sees one application window
    # from startup through final handoff.
    window = GhostbloodWindow(paths, settings, ready_handlers=set())
    window.show_page("home")
    window.prepare_launch_overlay()
    launch = LaunchScreen(
        paths.packaged_data,
        1.0,
        host_window=window,
    )
    window.launch_screen = launch
    launch.begin_stage(0, 3)
    launch.set_progress(1)

    state: dict[str, object] = {
        "window": window,
        "worker": None,
        "unsealing": False,
    }
    app._ghostblood_window = window  # keep an explicit lifetime reference

    window.show()
    app.processEvents()
    launch.sync_to_host()
    window.raise_()
    launch.show()
    launch.raise_()
    launch.activateWindow()

    def startup_progress(value: int) -> None:
        launch.set_progress(value)
        app.processEvents()

    def after_main_visible(window: GhostbloodWindow) -> None:
        # The launch always hands its selected transition radio to the real Home
        # Audio indicator before Home expands its own function bar. Development
        # page flags are applied only after that complete handoff.
        if args.preview_page:
            window.show_page("preview")
        else:
            window.show_page(args.page)

        if args.smoke_test:
            def exercise() -> None:
                home = window.pages["home"]
                home.url_bar.setText("https://example.com/media")  # type: ignore[attr-defined]
                home.audio_radio.setChecked(True)  # type: ignore[attr-defined]

                preferences = window.pages["preferences"]
                for section in ("general", "downloads", "maintenance", "info"):
                    preferences.show_section(section)  # type: ignore[attr-defined]

                preferences.show_guide_info_panel("whats_new")  # type: ignore[attr-defined]
                for topic in (
                    "Getting Started",
                    "Audio Downloads",
                    "Video Downloads",
                    "Troubleshooting",
                ):
                    preferences._update_guide_copy(topic)  # type: ignore[attr-defined]
                preferences.show_section("downloads")  # type: ignore[attr-defined]

                for page in PAGE_CHOICES:
                    window.show_page(page)

                window.open_preview_page()
                window.toggle_preview_page()
                window.close()

            QTimer.singleShot(100, exercise)

        if args.screenshot:
            output = Path(args.screenshot).resolve()

            def capture() -> None:
                output.parent.mkdir(parents=True, exist_ok=True)
                window.grab().save(str(output))
                window.close()

            QTimer.singleShot(350, capture)

    def unseal() -> None:
        if state["unsealing"]:
            return
        window = state.get("window")
        if not isinstance(window, GhostbloodWindow) or not launch.progress_bar.is_ready:
            return
        state["unsealing"] = True

        home = window.pages["home"]
        # Start the footer disintegration at the click boundary, before Home chrome
        # can render. This prevents even one frame of static Home version text from
        # appearing beneath the source inscription before the particle handoff.
        launch.begin_footer_version_morph()
        app.processEvents()

        # The real BodySurface has been visible since launch began. Reveal only
        # Home's chrome/page layer beneath the transparent launch overlay; the
        # background widget itself is never replaced, hidden, faded, or copied.
        window.reveal_launch_handoff_chrome()
        app.processEvents()
        # Recapture live Home geometry after its chrome becomes visible.
        home.refresh_launch_handoff_targets()  # type: ignore[attr-defined]
        radio_in_window = home.launch_audio_radio_center_in(window)  # type: ignore[attr-defined]
        radio_global_center = window.mapToGlobal(radio_in_window)
        launch.raise_()

        # The centered launch button contracts into a selected radio, moves to
        # this exact normal Audio position, becomes that live Audio indicator,
        # and only then does Home's real function bar expand outward from it.

        start_minimized = (
            args.page == "home"
            and not args.preview_page
            and not args.smoke_test
            and not args.screenshot
            and settings.value("startup/start_minimized", False, type=bool)
        )

        def finish_transition() -> None:
            if start_minimized:
                window.showMinimized()
            else:
                window.raise_()
                window.activateWindow()
                window.focus_home_start()
            after_main_visible(window)
            if not (args.smoke_test or args.screenshot):
                # GB-022: the yt-dlp refresh runs after Home, in the background.
                QTimer.singleShot(3000, window.start_background_tool_refresh)
                # Update on Startup looks for a newer Ghostblood a little later,
                # so it never slows the first screen.
                QTimer.singleShot(8000, window.start_background_app_update)
                app.aboutToQuit.connect(window.stop_background_app_update)
            issues = state.pop("setup_issues", None)
            if issues is not None:
                QTimer.singleShot(600, lambda: window.offer_setup_retry(issues))

        def begin_home_expansion() -> None:
            # At this frame the launch overlay already contains the completed
            # version inscription. Reveal the identical live Home label directly
            # beneath it, then let the launch overlay disappear with no blink.
            home.reveal_launch_footer_version()  # type: ignore[attr-defined]
            home.begin_launch_function_bar_expansion(finish_transition)  # type: ignore[attr-defined]

        launch.begin_retraction(radio_global_center, begin_home_expansion)

    def build_main_window(ready_handlers: object) -> None:
        launch.begin_stage(94, 99)
        startup_progress(95)
        ready = set(ready_handlers if isinstance(ready_handlers, (tuple, list, set)) else ())
        window.sync_ready_handlers(ready)
        launch.finish_startup()
        launch.raise_()
        launch.activateWindow()

        # Automated development modes still exercise the same launch path. They
        # wait for the visually interpolated bar to actually reach 100% before
        # invoking the same Unseal transition a user would.
        if args.smoke_test or args.screenshot:
            if launch.progress_bar.is_ready:
                QTimer.singleShot(80, unseal)
            else:
                def auto_unseal() -> None:
                    QTimer.singleShot(80, unseal)

                launch.progress_bar.ready_reached.connect(auto_unseal)

    def startup_failed(message: str) -> None:
        launch.set_startup_failure(message)
        launch.raise_()
        launch.activateWindow()

    worker = StartupRuntimeWorker(
        paths,
        install_initial_components=not (args.smoke_test or args.screenshot),
        offer_optional_tools=int(settings.value("setup/optional_snooze_until", 0, type=int) or 0)
        <= int(time.time()),
    )
    worker.stage_started.connect(launch.begin_stage)
    worker.progress_changed.connect(launch.set_progress)
    worker.stage_completed.connect(launch.complete_stage)
    worker.completed.connect(build_main_window)
    worker.setup_issues.connect(lambda result: state.__setitem__("setup_issues", result))
    worker.failed.connect(startup_failed)
    state["worker"] = worker
    app._ghostblood_startup_worker = worker

    def wait_for_startup_worker() -> None:
        if worker.isRunning():
            worker.wait()

    app.aboutToQuit.connect(wait_for_startup_worker)
    launch.unseal_requested.connect(unseal)
    QTimer.singleShot(0, worker.start)

    return app.exec()
