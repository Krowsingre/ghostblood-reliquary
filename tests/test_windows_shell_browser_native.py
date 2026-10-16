from __future__ import annotations

import ctypes
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

if os.name != "nt":
    raise unittest.SkipTest("native Windows Explorer host validation requires Windows")

from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QWidget

from ghostblood.download_location import DownloadLocationPlan
from ghostblood.download_queue import QueueItem
from ghostblood.pages import HomePage
from ghostblood.paths import AppPaths
from ghostblood.window import GhostbloodWindow
from ghostblood.windows_shell_browser import WindowsShellFolderBrowser
from ghostblood.windows_explorer_browser_host import WindowsExplorerBrowserHost

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.IsChild.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_user32.IsChild.restype = ctypes.c_int
_user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
_user32.IsWindowVisible.restype = ctypes.c_int
_user32.GetParent.argtypes = [ctypes.c_void_p]
_user32.GetParent.restype = ctypes.c_void_p
_user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
_user32.GetAncestor.restype = ctypes.c_void_p
_user32.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
_user32.GetWindow.restype = ctypes.c_void_p
_GA_ROOT = 2
_GW_OWNER = 4


class _NativeWorkflowWindow(GhostbloodWindow):
    """Real production window with the final network-launch boundary intercepted."""

    def __init__(self, paths: AppPaths, settings: QSettings) -> None:
        self.completed_destinations: list[Path] = []
        self.failures: list[str] = []
        super().__init__(paths, settings, ready_handlers=set())

    def _post_download_failure(self, message: str) -> None:
        self.failures.append(str(message))

    def _complete_inline_download_setup(self, destination: Path) -> None:
        # Stop only at the final execution boundary. Everything before this is
        # the real GhostbloodWindow/Home/controller workflow.
        self.completed_destinations.append(Path(destination))


def _test_paths(root: Path) -> AppPaths:
    app_data = root / "app-data"
    settings = app_data / "settings"
    history = app_data / "history"
    profiles = app_data / "profiles"
    temporary = app_data / "temporary"
    logs = app_data / "logs"
    site_sessions = app_data / "site-sessions"
    runtime = app_data / "runtime"
    runtime_profiles = runtime / "profiles"
    runtime_tools = runtime / "tools"
    for folder in (
        app_data,
        settings,
        history,
        profiles,
        temporary,
        logs,
        site_sessions,
        runtime,
        runtime_profiles,
        runtime_tools,
    ):
        folder.mkdir(parents=True, exist_ok=True)
    (history / "download-history.json").write_text(
        json.dumps({"completed": [], "cancelled": [], "failed": []}),
        encoding="utf-8",
    )
    source_root = Path(__file__).resolve().parents[1]
    packaged_data = source_root / "data"
    return AppPaths(
        app_data=app_data,
        settings=settings,
        history=history,
        profiles=profiles,
        temporary=temporary,
        logs=logs,
        site_sessions=site_sessions,
        runtime=runtime,
        runtime_profiles=runtime_profiles,
        runtime_tools=runtime_tools,
        packaged_data=packaged_data,
        packaged_ost=packaged_data / "ost",
    )


class WindowsShellBrowserNativeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def _wait_until(self, predicate, timeout: float = 6.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self._app.processEvents()
            if predicate():
                return True
            time.sleep(0.02)
        self._app.processEvents()
        return bool(predicate())

    def _settle(self, seconds: float = 0.35) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self._app.processEvents()
            time.sleep(0.02)
        self._app.processEvents()

    def _capture_browser_region(
        self,
        window: GhostbloodWindow,
        browser: WindowsShellFolderBrowser,
    ) -> QImage:
        window.raise_()
        window.activateWindow()
        self._settle(0.15)
        screen = window.screen() or QApplication.primaryScreen()
        self.assertIsNotNone(screen, "No Windows screen is available for native rendering validation.")
        assert screen is not None
        # Capture the actual desktop pixels, not Qt's backing-store image for
        # GhostbloodWindow. A foreign/native child HWND can exist and render
        # correctly while a QWidget/window capture omits it, or the inverse.
        # Desktop capture is the acceptance surface that matches what the user
        # can physically see on Windows.
        origin = browser.mapToGlobal(QPoint(0, 0))
        pixmap = screen.grabWindow(
            0,
            origin.x(),
            origin.y(),
            browser.width(),
            browser.height(),
        )
        self.assertFalse(pixmap.isNull(), "Could not capture the visible Explorer viewport from the Windows desktop.")
        return pixmap.toImage().convertToFormat(QImage.Format.Format_RGB32)

    @staticmethod
    def _pixel_change_ratio(before: QImage, after: QImage) -> float:
        width = min(before.width(), after.width())
        height = min(before.height(), after.height())
        if width <= 0 or height <= 0:
            return 0.0
        sample_step = 3
        changed = 0
        sampled = 0
        for y in range(0, height, sample_step):
            for x in range(0, width, sample_step):
                a = before.pixelColor(x, y)
                b = after.pixelColor(x, y)
                delta = (
                    abs(a.red() - b.red())
                    + abs(a.green() - b.green())
                    + abs(a.blue() - b.blue())
                )
                sampled += 1
                if delta >= 24:
                    changed += 1
        return changed / max(1, sampled)

    def _assert_native_hierarchy(
        self,
        window: QWidget,
        browser: WindowsShellFolderBrowser,
    ) -> None:
        host = browser._native_host
        self.assertIsInstance(host, WindowsExplorerBrowserHost)
        assert host is not None
        host_hwnd = browser.native_host_hwnd()
        shell_view = browser.native_shell_view_hwnd()
        window_hwnd = int(window.winId())
        self.assertNotEqual(host_hwnd, 0, "Explorer host has no native HWND.")
        self.assertNotEqual(shell_view, 0, "Explorer has no SHELLDLL_DefView child HWND.")

        viewport = browser._native_viewport
        self.assertIsNotNone(viewport, "Production Explorer did not create its opaque owned viewport.")
        assert viewport is not None
        viewport_hwnd = browser.native_viewport_hwnd()
        self.assertNotEqual(viewport_hwnd, 0, "Opaque Explorer viewport has no native HWND.")
        self.assertEqual(
            int(_user32.GetWindow(ctypes.c_void_p(viewport_hwnd), _GW_OWNER) or 0),
            window_hwnd,
            "Opaque Explorer viewport is not owned by the intended Ghostblood top-level window.",
        )
        self.assertEqual(
            int(_user32.GetParent(ctypes.c_void_p(host_hwnd)) or 0),
            viewport_hwnd,
            "Course Builder Explorer host is not a child of the opaque production viewport.",
        )
        self.assertEqual(
            int(_user32.GetAncestor(ctypes.c_void_p(shell_view), _GA_ROOT) or 0),
            viewport_hwnd,
            "Explorer Shell view did not escape Ghostblood's translucent top-level composition tree.",
        )

        self.assertTrue(
            _user32.IsChild(ctypes.c_void_p(host_hwnd), ctypes.c_void_p(shell_view)),
            "Explorer Shell view is not a descendant of the Course Builder native QWidget host.",
        )
        self.assertTrue(
            _user32.IsWindowVisible(ctypes.c_void_p(host_hwnd)),
            "Explorer native host HWND exists but Windows reports it hidden.",
        )
        self.assertTrue(
            _user32.IsWindowVisible(ctypes.c_void_p(shell_view)),
            "Explorer SHELLDLL_DefView HWND exists but Windows reports it hidden.",
        )

    def test_native_explorer_host_initializes_and_navigates(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            child = root / "folder-child"
            child.mkdir()

            host = QWidget()
            host.resize(900, 620)
            browser = WindowsShellFolderBrowser(host)
            browser.setGeometry(90, 120, 720, 420)
            host.show()
            browser.show()
            try:
                self.assertTrue(
                    self._wait_until(browser.native_active),
                    browser.native_error() or "IExplorerBrowser did not become active.",
                )
                self.assertIsInstance(browser._native_host, WindowsExplorerBrowserHost)
                assert browser._native_host is not None
                self.assertIsNotNone(browser._native_viewport)
                assert browser._native_viewport is not None
                self.assertIs(browser._native_viewport.parentWidget(), host)
                self.assertIs(browser._native_host.parentWidget(), browser._native_viewport)
                self.assertEqual(browser.native_host_hwnd(), int(browser._native_host.winId()))
                self.assertTrue(browser.native_host_visible())
                origin = browser.mapToGlobal(QPoint(0, 0))
                self.assertEqual(
                    browser.native_viewport_geometry(),
                    (origin.x(), origin.y(), browser.width(), browser.height()),
                )
                self.assertEqual(browser.native_host_geometry(), (0, 0, browser.width(), browser.height()))
                self._assert_native_hierarchy(host, browser)

                self.assertTrue(browser.navigate(root), browser.native_error())
                self.assertTrue(
                    self._wait_until(browser.native_view_available),
                    browser.native_error() or "IExplorerBrowser created a host but no current Shell view.",
                )
                self.assertEqual(Path(browser.current_path()), root)
                self.assertFalse(browser._fallback.isVisible())

                browser.setGeometry(120, 95, 700, 460)
                self.assertTrue(
                    self._wait_until(
                        lambda: browser.native_host_geometry() == (0, 0, 700, 460)
                    ),
                    "Explorer child host did not resize to the opaque viewport client rectangle.",
                )
                self.assertTrue(browser.native_active(), browser.native_error())

                browser.navigate_roots()
                self._app.processEvents()
                self.assertTrue(browser.native_active(), browser.native_error())

                self.assertTrue(browser.navigate(child), browser.native_error())
                self.assertEqual(Path(browser.current_path()), child)
            finally:
                browser.shutdown()
                browser.close()
                host.close()
                self._app.processEvents()

            self.assertFalse(browser.native_active())
            self.assertEqual(browser.native_host_hwnd(), 0)


    def test_top_level_host_tracks_nested_ancestor_motion_and_collapse(self) -> None:
        """The owned Explorer viewport follows nested Ghostblood ancestor motion."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "child").mkdir()
            window = QWidget()
            window.resize(960, 680)
            card = QWidget(window)
            card.setGeometry(120, 140, 720, 430)
            browser = WindowsShellFolderBrowser(card)
            browser.setGeometry(18, 62, 684, 300)
            window.show()
            card.show()
            browser.show()
            try:
                self.assertTrue(
                    self._wait_until(browser.native_active),
                    browser.native_error() or "Nested Explorer host did not become active.",
                )
                expected = browser.mapToGlobal(QPoint(0, 0))
                self.assertTrue(
                    self._wait_until(
                        lambda: browser.native_viewport_geometry()
                        == (expected.x(), expected.y(), browser.width(), browser.height())
                    ),
                    "Explorer host did not initially map to the nested placeholder.",
                )
                hwnd = browser.native_host_hwnd()

                # Move only an ancestor. The placeholder keeps exactly the same
                # local geometry, so a placeholder-only Move/Resize watcher would
                # miss this production-relevant recentering case.
                card.move(155, 105)
                expected = browser.mapToGlobal(QPoint(0, 0))
                self.assertTrue(
                    self._wait_until(
                        lambda: browser.native_viewport_geometry()
                        == (expected.x(), expected.y(), browser.width(), browser.height())
                    ),
                    "Top-level Explorer host did not follow an ancestor-only move.",
                )
                self.assertEqual(browser.native_host_hwnd(), hwnd)

                browser.hide()
                self.assertTrue(
                    self._wait_until(lambda: not browser.native_host_visible()),
                    "Native Explorer host remained visible after the placeholder collapsed.",
                )
                browser.show()
                self.assertTrue(
                    self._wait_until(browser.native_host_visible),
                    "Native Explorer host did not return when the placeholder reopened.",
                )
                self.assertEqual(browser.native_host_hwnd(), hwnd)
                expected = browser.mapToGlobal(QPoint(0, 0))
                self.assertEqual(
                    browser.native_viewport_geometry(),
                    (expected.x(), expected.y(), browser.width(), browser.height()),
                )
            finally:
                browser.shutdown()
                browser.close()
                card.close()
                window.close()
                self._app.processEvents()

    def test_home_launch_handoff_completes_before_native_browser_is_created(self) -> None:
        host = QWidget()
        host.resize(900, 620)
        home = HomePage(lambda: None, lambda: None)
        home.setParent(host)
        home.setGeometry(host.rect())
        home.apply_scale(1.0)
        host.show()
        self._app.processEvents()
        try:
            # Startup construction must remain Qt-only beneath download_card.
            self.assertIsNone(home.folder_picker.browser)

            home.prepare_launch_handoff()
            self.assertIsNone(home.folder_picker.browser)
            finished: list[bool] = []
            home.begin_launch_function_bar_expansion(lambda: finished.append(True))
            self.assertTrue(
                self._wait_until(lambda: bool(finished), timeout=4.0),
                "Home function-bar expansion did not finish.",
            )
            self.assertEqual(home._launch_handoff_phase, "")
            self.assertIsNone(home.folder_picker.browser)
            self.assertTrue(home.download_card.isVisible())

            # Only the later location-selection state may create Explorer.
            home.begin_download_location_step(
                DownloadLocationPlan(
                    source_url="https://test.example/media",
                    media_mode="audio",
                    destination_directory=Path.home(),
                )
            )
            browser = home.folder_picker.browser
            self.assertIsNotNone(browser)
            assert browser is not None
            self.assertTrue(
                self._wait_until(browser.native_active),
                browser.native_error() or "IExplorerBrowser did not become active after location selection opened.",
            )
            self.assertTrue(
                self._wait_until(browser.native_view_available),
                browser.native_error() or "Location state has a native host but no Explorer Shell view.",
            )
            self.assertIsInstance(browser._native_host, WindowsExplorerBrowserHost)
            assert browser._native_host is not None
            self.assertIsNotNone(browser._native_viewport)
            assert browser._native_viewport is not None
            self.assertIs(browser._native_viewport.parentWidget(), host)
            self.assertIs(browser._native_host.parentWidget(), browser._native_viewport)
            self.assertEqual(browser.native_host_hwnd(), int(browser._native_host.winId()))
            shell_view = browser.native_shell_view_hwnd()
            self.assertNotEqual(shell_view, 0, "Location state has no native Explorer Shell child.")
            self.assertTrue(_user32.IsChild(browser.native_host_hwnd(), shell_view))

            home.finish_download_step()
            self._app.processEvents()
            self.assertIsNone(home.folder_picker.browser)
        finally:
            home.folder_picker.release_browser()
            home.close()
            host.close()
            self._app.processEvents()

    def test_production_window_workflow_visibly_renders_native_explorer(self) -> None:
        """Verify the final owned-viewport architecture in the real GhostbloodWindow."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            destination = root / "downloads"
            destination.mkdir()
            empty_child = destination / "empty-child"
            empty_child.mkdir()
            # Populate the first view heavily so a successful Shell navigation
            # produces a measurable visual change when we move to empty-child.
            for index in range(24):
                (destination / f"Folder {index:02d}").mkdir()
                (destination / f"File {index:02d}.txt").write_text(
                    f"Ghostblood Explorer rendering fixture {index}\n",
                    encoding="utf-8",
                )

            paths = _test_paths(root)
            settings = QSettings(str(paths.settings / "native-test.ini"), QSettings.Format.IniFormat)
            settings.clear()
            settings.setValue("downloads/default_folder", str(destination))
            settings.setValue("downloads/default_quality", "Highest")
            settings.setValue("downloads/ask_quality", False)
            settings.sync()

            window = _NativeWorkflowWindow(paths, settings)
            window.show()
            self._app.processEvents()
            try:
                self.assertTrue(
                    window.windowFlags() & Qt.WindowType.FramelessWindowHint,
                    "Native acceptance must use Ghostblood's frameless production window.",
                )
                self.assertTrue(
                    window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground),
                    "Native acceptance must use Ghostblood's translucent production composition.",
                )
                home = window.pages["home"]
                self.assertIsInstance(home, HomePage)

                entry = QueueItem(
                    url="https://test.example/audio",
                    source_url="https://test.example/audio",
                    title="Original title",
                    artist_name="Detected Artist",
                    resolver_profile_id="gallery-dl",
                    resolver_profile_name="gallery-dl",
                    has_audio=True,
                    has_video=False,
                    media_items=({"has_audio": True, "has_video": False},),
                ).to_display_dict()

                # Enter through the real production controller path. The final
                # network worker boundary alone is intercepted by the subclass.
                window._continue_queue_setup([entry], "Single item")

                browser = home.folder_picker.browser
                self.assertIsNotNone(browser)
                assert browser is not None
                self.assertTrue(home._folder_picker_active)
                self.assertTrue(
                    self._wait_until(browser.native_active),
                    browser.native_error() or "Production workflow did not create native Explorer.",
                )
                self.assertTrue(
                    self._wait_until(browser.native_view_available),
                    browser.native_error() or "Production workflow has a host but no Shell view.",
                )
                self.assertIsInstance(browser._native_host, WindowsExplorerBrowserHost)
                assert browser._native_host is not None
                self.assertIsNotNone(browser._native_viewport)
                assert browser._native_viewport is not None
                self.assertIs(browser._native_viewport.parentWidget(), window)
                self.assertIs(browser._native_host.parentWidget(), browser._native_viewport)
                self.assertFalse(browser._native_viewport.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground))
                self.assertEqual(browser.native_host_hwnd(), int(browser._native_host.winId()))
                mapped = browser.mapToGlobal(QPoint(0, 0))
                self.assertEqual(
                    browser.native_viewport_geometry(),
                    (mapped.x(), mapped.y(), browser.width(), browser.height()),
                )
                self.assertEqual(browser.native_host_geometry(), (0, 0, browser.width(), browser.height()))
                self.assertTrue(browser._native_host.isVisible())
                self.assertFalse(browser._fallback.isVisible())
                self._assert_native_hierarchy(window, browser)
                # The Course Builder host must remain outside Ghostblood's two
                # QGraphicsEffect subtrees. Calling winId() on those Qt widgets
                # would itself alter native ancestry, so validate the QObject
                # hierarchy without forcing additional HWNDs.
                self.assertIsNotNone(window.frame.graphicsEffect())
                self.assertIsNotNone(home.download_card.graphicsEffect())
                self.assertFalse(window.frame.isAncestorOf(browser._native_viewport))
                self.assertFalse(home.download_card.isAncestorOf(browser._native_viewport))
                self.assertFalse(window.frame.isAncestorOf(browser._native_host))
                self.assertFalse(home.download_card.isAncestorOf(browser._native_host))
                self.assertIsNone(browser._native_host.graphicsEffect())

                # Collapsing the function-bar browser must hide only the owned
                # viewport, then restore the same native host at the mapped
                # placeholder rectangle when expanded again.
                production_hwnd = browser.native_host_hwnd()
                home.folder_picker._toggle_browser_visibility()
                self.assertTrue(
                    self._wait_until(lambda: not browser.native_host_visible()),
                    "Collapsed function-bar browser left the native Explorer host visible.",
                )
                home.folder_picker._toggle_browser_visibility()
                self.assertTrue(
                    self._wait_until(browser.native_host_visible),
                    "Expanded function-bar browser did not restore the native Explorer host.",
                )
                self.assertEqual(browser.native_host_hwnd(), production_hwnd)
                self._assert_native_hierarchy(window, browser)
                mapped = browser.mapToGlobal(QPoint(0, 0))
                self.assertTrue(
                    self._wait_until(
                        lambda: browser.native_viewport_geometry()
                        == (mapped.x(), mapped.y(), browser.width(), browser.height())
                    ),
                    "Expanded Explorer viewport did not remap to the function-bar placeholder.",
                )

                # The viewport is a real owned top-level window. It must follow
                # Ghostblood's minimize/restore lifecycle without recreating the
                # Shell host or escaping the function-bar rectangle.
                viewport_hwnd = browser.native_viewport_hwnd()
                window.showMinimized()
                self.assertTrue(
                    self._wait_until(lambda: not browser.native_host_visible()),
                    "Minimizing Ghostblood left the owned Explorer viewport visible.",
                )
                window.showNormal()
                window.raise_()
                window.activateWindow()
                self.assertTrue(
                    self._wait_until(browser.native_host_visible),
                    "Restoring Ghostblood did not restore the owned Explorer viewport.",
                )
                self.assertEqual(browser.native_host_hwnd(), production_hwnd)
                self.assertEqual(browser.native_viewport_hwnd(), viewport_hwnd)
                mapped = browser.mapToGlobal(QPoint(0, 0))
                self.assertTrue(
                    self._wait_until(
                        lambda: browser.native_viewport_geometry()
                        == (mapped.x(), mapped.y(), browser.width(), browser.height())
                    ),
                    "Restored Explorer viewport no longer matches the function-bar placeholder.",
                )
                self._assert_native_hierarchy(window, browser)

                # Moving the real translucent top-level window must move the opaque
                # owned viewport without recreating either the viewport or Shell host.
                original_window_pos = window.pos()
                original_viewport_hwnd = browser.native_viewport_hwnd()
                window.move(original_window_pos.x() + 31, original_window_pos.y() + 23)
                mapped = browser.mapToGlobal(QPoint(0, 0))
                self.assertTrue(
                    self._wait_until(
                        lambda: browser.native_viewport_geometry()
                        == (mapped.x(), mapped.y(), browser.width(), browser.height())
                    ),
                    "Moving Ghostblood did not move the owned Explorer viewport with it.",
                )
                self.assertEqual(browser.native_host_hwnd(), production_hwnd)
                self.assertEqual(browser.native_viewport_hwnd(), original_viewport_hwnd)
                self._assert_native_hierarchy(window, browser)
                window.move(original_window_pos)
                mapped = browser.mapToGlobal(QPoint(0, 0))
                self.assertTrue(
                    self._wait_until(
                        lambda: browser.native_viewport_geometry()
                        == (mapped.x(), mapped.y(), browser.width(), browser.height())
                    ),
                    "Explorer viewport did not return with Ghostblood after restoring its position.",
                )

                initial = home.folder_picker.current_plan()
                self.assertEqual(initial.destination_directory, destination)
                self.assertEqual(initial.artist_name, "Detected Artist")
                self.assertEqual(initial.filename, "Original title")

                # A valid COM object, HWND, and IFolderView2 do not count as
                # acceptance by themselves. The desktop pixels must visibly change.
                populated_view = self._capture_browser_region(window, browser)
                navigation_events: list[str] = []
                browser.folder_changed.connect(navigation_events.append)
                self.assertTrue(browser.navigate(empty_child), browser.native_error())
                self.assertTrue(
                    self._wait_until(
                        lambda: any(Path(value) == empty_child for value in navigation_events),
                        timeout=6.0,
                    ),
                    "Explorer did not report completion of the visual navigation fixture.",
                )
                self._settle(0.35)
                empty_view = self._capture_browser_region(window, browser)
                change_ratio = self._pixel_change_ratio(populated_view, empty_view)
                self.assertGreater(
                    change_ratio,
                    0.01,
                    "Explorer COM/HWND objects exist, but the production viewport pixels did not change; "
                    "the native browser is likely hidden, clipped, or painted over.",
                )

                # Restore the intended destination before checking the existing
                # immutable plan/Confirm contract.
                restore_events: list[str] = []
                browser.folder_changed.connect(restore_events.append)
                self.assertTrue(browser.navigate(destination), browser.native_error())
                self.assertTrue(
                    self._wait_until(
                        lambda: any(Path(value) == destination for value in restore_events),
                        timeout=6.0,
                    ),
                    "Explorer did not return to the download destination.",
                )

                home.folder_picker.artist_edit.setText("Edited Artist")
                home.folder_picker.filename_edit.setText("Edited title")
                self._app.processEvents()
                edited = home.folder_picker.current_plan()
                self.assertEqual(
                    edited.output_preview_path,
                    destination / "Edited Artist" / "Edited title",
                )

                home.folder_picker._confirm()
                self.assertTrue(
                    self._wait_until(lambda: bool(window.completed_destinations)),
                    "Confirmed location plan never reached the controller boundary.",
                )
                self.assertEqual(window.failures, [])
                self.assertEqual(window.completed_destinations, [destination])
                self.assertIsNone(home.folder_picker.browser)
                self.assertFalse(home._folder_picker_active)
                self.assertEqual(len(window._pending_queue_items), 1)
                self.assertEqual(window._pending_queue_items[0].artist_override, "Edited Artist")
                self.assertEqual(window._pending_queue_items[0].filename_override, "Edited title")
            finally:
                home = window.pages.get("home") if hasattr(window, "pages") else None
                if isinstance(home, HomePage):
                    home.folder_picker.release_browser()
                window.close()
                settings.sync()
                self._app.processEvents()


if __name__ == "__main__":
    unittest.main()
