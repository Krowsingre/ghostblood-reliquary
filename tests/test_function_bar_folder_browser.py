from __future__ import annotations

import unittest
from pathlib import Path
import hashlib

ROOT = Path(__file__).resolve().parents[1]


class FunctionBarFolderBrowserArchitectureTests(unittest.TestCase):
    def test_home_location_state_is_owned_by_download_card_not_radio_extender(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        self.assertIn("class DownloadLocationBar(QWidget):", pages)
        self.assertIn("self.folder_picker = DownloadLocationBar(self.download_card)", pages)
        self.assertIn("Folder selection is a larger form of the same function bar", pages)
        self.assertIn("self.download_card.setVisible(True)", pages)
        self.assertIn("self.folder_picker.setGeometry(", pages)
        self.assertIn("scaled_rect(scale, 0, 0, card_width, card_height)", pages)
        self.assertNotIn("_folder_picker_target_geometry", pages)
        start = pages.index("    def _radio_extender_active(self) -> bool:")
        end = pages.index("    def _radio_extender_shift_logical", start)
        block = pages[start:end]
        self.assertNotIn("_folder_picker_active", block)
        self.assertNotIn("_folder_picker_transitioning", block)

    def test_download_location_bar_uses_one_structured_location_plan(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        start = pages.index("class DownloadLocationBar(QWidget):")
        end = pages.index("class DownloadCompleteExtender(QWidget):", start)
        block = pages[start:end]
        self.assertIn("selection_confirmed = Signal(object)", block)
        self.assertIn('"Artist information not found (optional)"', block)
        self.assertIn('"Artist name (optional)"', block)
        self.assertIn('"Rename file (optional)"', block)
        self.assertIn("self.artist_edit.setText(current.artist_name)", block)
        self.assertIn("self.filename_edit.setText(current.filename", block)
        self.assertIn('GhostbloodStoneButton.PRIMARY, "Confirm", self', block)
        self.assertIn('GhostbloodStoneButton.SECONDARY, "Cancel", self', block)
        self.assertIn("self.selection_confirmed.emit(self._require_plan())", block)

    def test_pass22_browser_chrome_matches_approved_function_bar_states(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        start = pages.index("class DownloadLocationBar(QWidget):")
        end = pages.index("class DownloadCompleteExtender(QWidget):", start)
        block = pages[start:end]

        # Current-folder text and the separate artist warning are both removed.
        # Unknown artist state now lives inside the always-available artist field.
        self.assertNotIn("self.selection_label", block)
        self.assertNotIn("self.identity_label", block)
        self.assertIn('"Artist information not found (optional)"', block)
        self.assertIn("self.artist_edit.setVisible(self._metadata_visible)", block)
        self.assertIn("self.filename_edit.setVisible(self._metadata_visible)", block)

        # Approved Explorer-style navigation replaces the large Home/Up/Roots
        # stone buttons and shares a row with the existing Ghostblood path field.
        self.assertIn('ExplorerNavigationButton("back", "Back", self)', block)
        self.assertIn('ExplorerNavigationButton("forward", "Forward", self)', block)
        self.assertIn('ExplorerNavigationButton("history", "Locations", self)', block)
        self.assertIn('ExplorerNavigationButton("up", "Up", self)', block)
        self.assertNotIn('setProperty("navGlyph"', block)
        self.assertNotIn("self.home_button", block)
        self.assertNotIn("self.roots_button", block)
        self.assertIn("Windows Explorer navigation chrome and Ghostblood's existing path", block)

        # Folder browser can collapse/reopen without leaving the function bar.
        self.assertIn("self.browser_toggle = FolderBrowserToggleButton(self)", block)
        self.assertIn("def _toggle_browser_visibility", block)
        self.assertIn("if self.browser is not None:", block)
        self.assertIn("self.browser.setVisible(self._browser_visible)", block)
        self.assertIn("browser_visibility_changed = Signal(bool)", block)
        self.assertIn("def preferred_height(self) -> int:", block)
        self.assertIn("COLLAPSED_HEIGHT = 191", block)
        self.assertIn("COLLAPSED_METADATA_COLLAPSED_HEIGHT = 153", block)
        self.assertIn("self.metadata_toggle = MetadataFieldsToggleButton(self)", block)
        self.assertIn("def _toggle_metadata_visibility", block)

    def test_pass18_browser_toggle_uses_correct_hide_show_arrow_language(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        start = pages.index("class FolderBrowserToggleButton(QPushButton):")
        end = pages.index("class DownloadLocationBar(QWidget):", start)
        block = pages[start:end]
        self.assertIn('"Hide folder browser" if self._expanded else "Browse folders"', block)
        self.assertIn("Visible browser: up caret means collapse/hide", block)
        self.assertIn("Hidden browser: down", block)

    def test_home_recomputes_centered_function_bar_when_browser_collapses(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        self.assertIn("card_height = self.folder_picker.preferred_height()", pages)
        self.assertIn("self.folder_picker.browser_visibility_changed.connect(", pages)
        self.assertIn("def _folder_browser_visibility_changed", pages)
        self.assertIn("self.apply_scale(self._scale_factor)", pages)

    def test_windows_product_path_uses_course_builder_native_host(self) -> None:
        shell = (ROOT / "ghostblood" / "windows_shell_browser.py").read_text(encoding="utf-8")
        viewport = (ROOT / "ghostblood" / "windows_explorer_viewport.py").read_text(encoding="utf-8")
        host = (ROOT / "ghostblood" / "windows_explorer_browser_host.py").read_text(encoding="utf-8")
        bridge = (ROOT / "ghostblood" / "windows_explorer_browser.py").read_text(encoding="utf-8")
        self.assertIn("class WindowsShellFolderBrowser(QWidget):", shell)
        self.assertIn("WindowsExplorerViewportWindow", shell)
        self.assertIn("owner=top", shell)
        self.assertIn("point = self.mapToGlobal(QPoint(0, 0))", shell)
        self.assertIn("class WindowsExplorerViewportWindow(QWidget):", viewport)
        self.assertIn("parent=self", viewport)
        self.assertNotIn("createWindowContainer", shell + viewport)
        self.assertNotIn("QWindow", shell + viewport)
        self.assertIn("self.setAttribute(Qt.WA_NativeWindow, True)", host)
        self.assertNotIn("WA_DontCreateNativeAncestors", host)
        self.assertIn('CLSID_EXPLORER_BROWSER = "71F96385-DDD6-48D3-A0C1-AE06E8B055FB"', bridge)
        self.assertIn('IID_IEXPLORER_BROWSER = "DFD3B6B5-C10C-4BE9-85F6-A66969F402F6"', bridge)
        self.assertIn("OleInitialize(None)", bridge)
        self.assertIn("GetClientRect", bridge)
        self.assertIn("sync_to_parent_client_rect", bridge)
        self.assertIn("class _ExplorerPaneVisibilitySite", bridge)
        self.assertNotIn("CreateWindowExW", shell + host + bridge)

    def test_owned_opaque_viewport_is_the_only_windows_host_path(self) -> None:
        shell = (ROOT / "ghostblood" / "windows_shell_browser.py").read_text(encoding="utf-8")
        viewport = (ROOT / "ghostblood" / "windows_explorer_viewport.py").read_text(encoding="utf-8")
        host = (ROOT / "ghostblood" / "windows_explorer_browser_host.py").read_text(encoding="utf-8")

        self.assertNotIn("GHOSTBLOOD_EXPLORER_HOST_MODE", shell)
        self.assertNotIn("_native_host_mode", shell)
        self.assertNotIn("parent=top", shell)
        self.assertIn("viewport = WindowsExplorerViewportWindow(", shell)
        self.assertIn("owner=top", shell)
        self.assertIn("point = self.mapToGlobal(QPoint(0, 0))", shell)
        self.assertIn("class WindowsExplorerViewportWindow(QWidget):", viewport)
        self.assertIn("Qt.WindowType.Tool", viewport)
        self.assertIn("Qt.WindowType.FramelessWindowHint", viewport)
        self.assertIn("WA_TranslucentBackground, False", viewport)
        self.assertIn("WA_QuitOnClose, False", viewport)
        self.assertIn("viewport_handle.setTransientParent(owner_handle)", viewport)
        self.assertIn("parent=self", viewport)
        self.assertIn("self.setAttribute(Qt.WA_NativeWindow, True)", host)
        self.assertNotIn("WA_DontCreateNativeAncestors", viewport + host)
        self.assertNotIn("createWindowContainer", viewport + shell)

    def test_pass20_native_browser_is_lazy_and_scoped_to_location_state(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        start = pages.index("class DownloadLocationBar(QWidget):")
        end = pages.index("class DownloadCompleteExtender(QWidget):", start)
        block = pages[start:end]
        self.assertIn("self.browser: WindowsShellFolderBrowser | None = None", block)
        self.assertIn("def activate_browser(self) -> WindowsShellFolderBrowser:", block)
        self.assertIn("browser = WindowsShellFolderBrowser(self)", block)
        self.assertIn("def release_browser(self) -> None:", block)
        self.assertIn("browser.shutdown()", block)
        self.assertIn("browser.deleteLater()", block)

        home_show = pages.index("    def _show_folder_picker(")
        home_hide = pages.index("    def _hide_folder_picker(", home_show)
        show_block = pages[home_show:home_hide]
        hide_end = pages.index("    def _folder_browser_visibility_changed", home_hide)
        hide_block = pages[home_hide:hide_end]
        self.assertLess(show_block.index("self.folder_picker.show()"), show_block.index("self.folder_picker.activate_browser()"))
        self.assertIn("self.folder_picker.release_browser()", hide_block)

    def test_course_builder_host_lives_outside_translucent_owner_tree(self) -> None:
        shell = (ROOT / "ghostblood" / "windows_shell_browser.py").read_text(encoding="utf-8")
        viewport = (ROOT / "ghostblood" / "windows_explorer_viewport.py").read_text(encoding="utf-8")
        host = (ROOT / "ghostblood" / "windows_explorer_browser_host.py").read_text(encoding="utf-8")
        self.assertNotIn("createWindowContainer", shell + viewport)
        self.assertNotIn("QWindow", shell + viewport)
        self.assertNotIn("WA_DontCreateNativeAncestors", shell + viewport + host)
        self.assertIn("self.setAttribute(Qt.WA_NativeWindow, True)", host)
        self.assertIn("top = self.window()", shell)
        self.assertIn("WindowsExplorerViewportWindow(", shell)
        self.assertIn("owner=top", shell)
        self.assertIn("parent=self", viewport)
        self.assertIn("point = self.mapToGlobal(QPoint(0, 0))", shell)
        self.assertIn("viewport.setGeometry(*target)", shell)
        self.assertIn("viewport.dispose_viewport()", shell)

    def test_geometry_watchers_track_owned_viewport_visibility(self) -> None:
        shell = (ROOT / "ghostblood" / "windows_shell_browser.py").read_text(encoding="utf-8")
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        self.assertIn("self._geometry_watchers: list[QWidget] = []", shell)
        self.assertIn("def _refresh_geometry_watchers(self) -> None:", shell)
        self.assertIn("current.installEventFilter(self)", shell)
        self.assertIn("QEvent.Type.Move", shell)
        self.assertIn("QEvent.Type.Resize", shell)
        self.assertIn("QEvent.Type.HideToParent", shell)
        self.assertIn("self.isVisibleTo(top)", shell)
        self.assertIn("def sync_native_host_geometry(self) -> None:", shell)
        self.assertIn("self._schedule_native_host_geometry_sync()", shell)
        self.assertIn("self.folder_picker.sync_browser_host_geometry()", pages)
        location_start = pages.index("class DownloadLocationBar(QWidget):")
        location_end = pages.index("class DownloadCompleteExtender(QWidget):", location_start)
        location = pages[location_start:location_end]
        self.assertIn("self.sync_browser_host_geometry()", location)
        self.assertIn("ancestor recentering", location)

    def test_failed_native_host_cannot_reappear_over_fallback(self) -> None:
        shell = (ROOT / "ghostblood" / "windows_shell_browser.py").read_text(encoding="utf-8")
        self.assertIn("if self._native_attempted and self._native_error and not self._native_ready:", shell)
        self.assertIn("keep the fallback", shell)
        sync_start = shell.index("    def _sync_native_host_geometry(self) -> None:")
        sync_end = shell.index("    def _schedule_native_host_geometry_sync", sync_start)
        sync = shell[sync_start:sync_end]
        self.assertIn("if self._native_error and not self._native_ready:", sync)
        self.assertIn("viewport.hide()", sync)
        self.assertIn("if self._disposed:", shell)
        self.assertIn("self._remove_geometry_watchers()", shell)

    def test_browser_selection_path_and_navigation_state_are_live(self) -> None:
        shell = (ROOT / "ghostblood" / "windows_shell_browser.py").read_text(encoding="utf-8")
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        self.assertIn("destination_candidate_changed = Signal(str)", shell)
        self.assertIn("host.selection_changed.connect(self._native_selection_changed)", shell)
        self.assertIn("navigation_state_changed = Signal(bool, bool, bool)", shell)
        self.assertIn("def navigation_state(self) -> tuple[bool, bool, bool]:", shell)
        self.assertIn("path_focus_requested = Signal()", shell)
        location_start = pages.index("class DownloadLocationBar(QWidget):")
        location_end = pages.index("class DownloadCompleteExtender(QWidget):", location_start)
        location = pages[location_start:location_end]
        self.assertIn("browser.destination_candidate_changed.connect(", location)
        self.assertIn("browser.navigation_state_changed.connect(self._set_navigation_state)", location)
        self.assertIn("browser.path_focus_requested.connect(self._focus_path_bar)", location)
        self.assertIn("def _browser_destination_candidate_changed", location)
        self.assertIn("self._plan = self._require_plan().with_destination(path)", location)
        self.assertIn("button.setEnabled(enabled)", location)

    def test_pass20_launch_handoff_has_no_eager_shell_browser_construction(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        home_start = pages.index("class HomePage(QWidget):")
        location_start = pages.index("    def _show_folder_picker(", home_start)
        home_init_region = pages[home_start:location_start]
        self.assertIn("self.folder_picker = DownloadLocationBar(self.download_card)", home_init_region)
        self.assertNotIn("WindowsShellFolderBrowser(self.download_card)", home_init_region)
        self.assertNotIn("self.browser = WindowsShellFolderBrowser(self)", home_init_region)



    def test_pass23_destination_path_preview_tracks_artist_and_red_filename(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        start = pages.index("class DestinationPathEdit(QLineEdit):")
        end = pages.index("class ExplorerNavigationButton", start)
        block = pages[start:end]
        self.assertIn("def set_destination", block)
        self.assertIn("return safe_output_component(value)", block)
        self.assertIn("self._destination_subfolder", block)
        self.assertIn("self._destination_filename", block)
        self.assertIn('QColor("#9B2E2A")', block)
        self.assertIn("folder_from_editor_text", block)
        self.assertIn("self.path_edit = DestinationPathEdit(self)", pages)

        controller = (ROOT / "ghostblood" / "download_controller.py").read_text(encoding="utf-8")
        location = (ROOT / "ghostblood" / "download_location.py").read_text(encoding="utf-8")
        self.assertIn("DownloadLocationPlan(", controller)
        self.assertIn("single_item.filename_override or single_item.title", controller)
        self.assertIn("def output_preview_path", location)
        self.assertIn("destination_directory", location)

    def test_pass23_metadata_fields_are_always_available_collapsible_and_live(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        start = pages.index("class DownloadLocationBar(QWidget):")
        end = pages.index("class DownloadCompleteExtender(QWidget):", start)
        block = pages[start:end]
        self.assertIn("self.artist_edit.textChanged.connect(self._metadata_changed)", block)
        self.assertIn("self.filename_edit.textChanged.connect(self._metadata_changed)", block)
        self.assertIn("def _refresh_destination_preview", block)
        self.assertIn("subfolder=plan.artist_name", block)
        self.assertIn("self.metadata_toggle = MetadataFieldsToggleButton(self)", block)
        self.assertIn("self._metadata_visible = not self._metadata_visible", block)
        self.assertIn("layout_changed = Signal()", block)

    def test_pass23_quality_actions_put_confirm_right_of_cancel(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        start = pages.index("class DownloadQualityBar(QWidget):")
        end = pages.index("class FolderPickerExtender(QWidget):", start)
        block = pages[start:end]
        self.assertIn("self.cancel_button.setGeometry(scaled_rect(self._scale, 338, 58, 68, 37))", block)
        self.assertIn("self.confirm_button.setGeometry(scaled_rect(self._scale, 414, 58, 88, 37))", block)

    def test_course_builder_bridge_uses_native_client_rect_and_details_mode(self) -> None:
        bridge = (ROOT / "ghostblood" / "windows_explorer_browser.py").read_text(encoding="utf-8")
        self.assertIn("FVM_DETAILS = 4", bridge)
        self.assertIn("def _parent_client_rect", bridge)
        self.assertIn("GetClientRect", bridge)
        self.assertIn("def sync_to_parent_client_rect(self) -> bool:", bridge)
        self.assertIn("IExplorerBrowser::SetRect is slot 5", bridge)
        self.assertIn("ctypes.POINTER(ctypes.c_void_p), RECT", bridge)


    def test_pass22_location_bar_expands_horizontally_to_preserve_path_width(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        self.assertIn("card_width = min(660, max(516, round(available_width - 20)))", pages)
        self.assertIn("card_x = max(0, round((available_width - card_width) / 2.0))", pages)

    def test_course_builder_host_exposes_native_errors_and_fallback(self) -> None:
        shell = (ROOT / "ghostblood" / "windows_shell_browser.py").read_text(encoding="utf-8")
        host = (ROOT / "ghostblood" / "windows_explorer_browser_host.py").read_text(encoding="utf-8")
        bridge = (ROOT / "ghostblood" / "windows_explorer_browser.py").read_text(encoding="utf-8")
        self.assertIn("def native_error(self) -> str:", shell)
        self.assertIn("host.host_error.connect(self._native_host_error)", shell)
        self.assertIn("self._fallback.show()", shell)
        self.assertIn("CoCreateInstance(CLSID_ExplorerBrowser) failed", bridge)
        self.assertIn("IExplorerBrowser.Initialize failed", bridge)
        self.assertIn("IExplorerBrowser.SetOptions failed", bridge)
        self.assertIn("self.host_error.emit(str(exc))", host)


    def test_final_native_windows_explorer_test_is_required_by_release_gate(self) -> None:
        native_test = (ROOT / "tests" / "test_windows_shell_browser_native.py").read_text(encoding="utf-8")
        gate = (ROOT / "BUILD_AND_TEST_WINDOWS.bat").read_text(encoding="utf-8")
        self.assertIn("browser.native_active", native_test)
        self.assertIn("browser.native_error()", native_test)
        self.assertIn("browser.navigate_roots()", native_test)
        self.assertIn("GhostbloodWindow", native_test)
        self.assertIn("WA_TranslucentBackground", native_test)
        self.assertIn("_pixel_change_ratio", native_test)
        self.assertIn("viewport pixels did not change", native_test)
        self.assertIn("GhostbloodExplorerViewportWindow", (ROOT / "ghostblood" / "windows_explorer_viewport.py").read_text(encoding="utf-8"))
        self.assertIn("WindowsExplorerBrowserHost", native_test)
        self.assertIn("IsChild", native_test)
        self.assertIn("pass38-final-explorer-acceptance.json", gate)
        self.assertNotIn("pass32-explorer-acceptance.json", gate)
        self.assertNotIn("pass37-explorer-owned-viewport.json", gate)
        self.assertIn("tests.test_windows_shell_browser_native", gate)

    def test_final_native_gate_captures_desktop_pixels_and_locks_course_builder_bridge(self) -> None:
        native_test = (ROOT / "tests" / "test_windows_shell_browser_native.py").read_text(encoding="utf-8")
        gate = (ROOT / "BUILD_AND_TEST_WINDOWS.bat").read_text(encoding="utf-8")
        bridge_path = ROOT / "ghostblood" / "windows_explorer_browser.py"
        bridge_digest = hashlib.sha256(bridge_path.read_bytes()).hexdigest()
        self.assertEqual(
            bridge_digest,
            "219d308ca345c08d438b80454206d509e588f9ae88d52eb53d136a1e6f3e7005",
            "Ghostblood's Course Builder v1.2.2 Explorer bridge drifted during integration.",
        )
        host_text = (ROOT / "ghostblood" / "windows_explorer_browser_host.py").read_text(encoding="utf-8")
        normalized_host = host_text.replace("Ghostblood", "LMS").replace(
            "from .windows_explorer_browser import (",
            "from engine.builder.windows_explorer_browser import (",
        )
        self.assertEqual(
            hashlib.sha256(normalized_host.encode("utf-8")).hexdigest(),
            "c3491a93342fa96b18b05f798ed67f30860197d4f54f8a4808ba13f8c2fa38af",
            "Ghostblood's Course Builder v1.2.2 Explorer host drifted beyond the approved import/naming adaptation.",
        )
        self.assertIn("browser.mapToGlobal(QPoint(0, 0))", native_test)
        self.assertIn("screen.grabWindow(\n            0,", native_test)
        self.assertIn("Desktop capture is the acceptance surface", native_test)
        self.assertIn("GetParent", native_test)
        self.assertIn("GetAncestor", native_test)
        self.assertIn("IsWindowVisible", native_test)
        self.assertIn("window.frame.isAncestorOf(browser._native_host)", native_test)
        self.assertIn("home.download_card.isAncestorOf(browser._native_host)", native_test)
        self.assertIn("pass38-final-explorer-acceptance.json", gate)
        self.assertNotIn("pass32-explorer-acceptance.json", gate)
        self.assertNotIn("pass37-explorer-owned-viewport.json", gate)
        self.assertIn("tests.test_windows_shell_browser_native", gate)

    def test_final_explorer_architecture_has_no_superseded_hosting_paths(self) -> None:
        production = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (ROOT / "ghostblood").glob("*.py")
        )
        self.assertNotIn("WA_DontCreateNativeAncestors", production)
        self.assertNotIn("createWindowContainer", production)
        self.assertNotIn("CreateWindowExW", production)
        self.assertNotIn("GHOSTBLOOD_EXPLORER_HOST_MODE", production)
        self.assertIn("WindowsExplorerViewportWindow", production)
        self.assertIn("Qt.WindowType.Tool", production)
        self.assertIn("WA_TranslucentBackground, False", production)

    def test_old_custom_picker_remains_only_for_non_home_reuse(self) -> None:
        pages = (ROOT / "ghostblood" / "pages.py").read_text(encoding="utf-8")
        preferences = (ROOT / "ghostblood" / "preferences.py").read_text(encoding="utf-8")
        self.assertIn("class FolderPickerExtender(QWidget):", pages)
        self.assertIn("self.preference_folder_picker = FolderPickerExtender(self)", preferences)
        self.assertNotIn("self.folder_picker = FolderPickerExtender(self)", pages)


if __name__ == "__main__":
    unittest.main()
