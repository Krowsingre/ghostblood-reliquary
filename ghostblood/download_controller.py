from __future__ import annotations

import re
import shutil
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from .acceleration import ACCELERATION_LEVELS
from .config import APP_NAME
from .dialogs import CustomRedownloadDialog
from .download_queue import QueueItem, QueueRun
from .download_location import DownloadLocationPlan, safe_output_component
from .downloader import (
    DownloadFailureKind, DownloadRequest, DownloadResult, DownloadWorker, ProgressUpdate, SourceInspector,
    append_history_record, cancelled_history_record, clear_history_file,
    export_history_file, failed_history_record, history_record, read_history,
    update_completed_history_output,
)
from .maintenance import clear_disposable_cache, disposable_cache_usage
from .profiles import is_probable_url
from .source_resolver import ResolvedSource
from .media_capabilities import compatibility_error, media_capability_decision
from .execution_plan import (
    PlanningError,
    build_execution_plan,
    queue_items_from_source,
    select_source_item,
)

_PASSCODE_TRIGGER = "password"


class DownloadWorkflowMixin:
    """Download, queue, completion, history, and redownload coordination.

    The concrete Ghostblood window supplies shared application state and page
    navigation.  Keeping this workflow separate prevents the window controller
    from also owning downloader routing and history orchestration.
    """
    def quick_redownload(self, record: dict) -> None:
        if bool(record.get("_direct_url")):
            url = str(record.get("url", "")).strip()
            if not self._validate_single_url(url):
                return
            self.show_home()
            home = self.pages.get("home")
            if home is None:
                return
            home.url_bar.setText(url)  # type: ignore[attr-defined]
            QTimer.singleShot(0, self.start_download)
            return
        if self._operation_active():
            self._post_download_failure(
                "A download is already active. Finish or cancel it before continuing."
            )
            QMessageBox.information(self, "Download Active", "Wait for the current operation to finish or cancel it.")
            return
        profile_id = str(record.get("profile_id", "")).strip()
        destination = Path(str(record.get("destination", "")).strip() or str(Path.home() / "Downloads"))
        request = DownloadRequest(
            url=str(record.get("url", "")),
            mode=str(record.get("mode", "video")).lower(),
            quality=str(record.get("quality", "Highest")),
            destination=destination,
            source_type="redownload_quick",
            preferred_profile_id=profile_id,
            force_profile=False,
            is_live=bool(record.get("is_live")) or str(record.get("source_type", "")) == "live",
            item_key=str(record.get("item_key", "") or ""),
        )
        self._start_history_redownload(request)

    def custom_redownload(self, record: dict) -> None:
        if self._operation_active():
            self._post_download_failure(
                "A download is already active. Finish or cancel it before continuing."
            )
            QMessageBox.information(self, "Download Active", "Wait for the current operation to finish or cancel it.")
            return
        dialog = CustomRedownloadDialog(record, self)
        if not dialog.exec() or dialog.result_options is None:
            return
        options = dialog.result_options
        request = DownloadRequest(
            url=str(record.get("url", "")),
            mode=options.mode,
            quality=options.quality,
            destination=options.destination,
            source_type="redownload_custom",
            is_live=bool(record.get("is_live")) or str(record.get("source_type", "")) == "live",
            item_key=str(record.get("item_key", "") or ""),
        )
        self._start_history_redownload(request)

    def _start_history_redownload(self, request: DownloadRequest) -> None:
        """Re-resolve the original history URL before every redownload."""
        if not self._validate_single_url(request.url):
            return
        try:
            request.destination.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._post_download_failure(
                f"{APP_NAME} could not use that download folder: {exc}"
            )
            QMessageBox.critical(
                self,
                "Download Folder Error",
                f"{APP_NAME} could not use that download folder.\n\n{exc}",
            )
            return

        home = self.pages["home"]
        home.set_mode("download")  # type: ignore[attr-defined]
        home.url_bar.setText(request.url)  # type: ignore[attr-defined]
        if request.mode == "audio":
            home.audio_radio.setChecked(True)  # type: ignore[attr-defined]
        else:
            home.video_radio.setChecked(True)  # type: ignore[attr-defined]
        self.show_home()
        self.queue_run = None
        self._pending_history_request = request
        self._set_download_controls(False)
        home.begin_progress("Probing beyond the veil")  # type: ignore[attr-defined]

        inspector = SourceInspector(
            self.profile_store,
            request.url,
            request.mode,
            self,
            session_store=self.site_session_store,
        )
        inspector.status_changed.connect(home.set_progress_stage)  # type: ignore[attr-defined]
        inspector.finished_result.connect(
            lambda result, current=request: self._history_source_inspection_finished(
                current,
                result,
            )
        )
        inspector.finished.connect(inspector.deleteLater)
        self.source_inspector = inspector
        inspector.start()

    def _history_source_inspection_finished(
        self,
        request: DownloadRequest,
        result: ResolvedSource,
    ) -> None:
        home = self.pages["home"]
        self.source_inspector = None
        if self._pending_history_request is not request:
            return
        self._pending_history_request = None

        if not result.success:
            if result.resolution_state == "cancelled":
                self._set_download_controls(True)
                home.end_progress("Download cancelled")  # type: ignore[attr-defined]
                return
            message = result.error or f"{APP_NAME} could not resolve this history URL."
            self._show_target_not_found(message)
            return

        try:
            item = select_source_item(result, request.item_key)
        except PlanningError as exc:
            self._show_target_not_found(str(exc))
            return

        decision = media_capability_decision(request.mode, item.media_items)
        if decision.action == "stop":
            self._set_download_controls(True)
            self._post_download_failure(
                compatibility_error(request.mode, item.media_items) or decision.message
            )
            home.finish_progress_notice(decision.message)  # type: ignore[attr-defined]
            return
        if decision.action == "prompt":
            self._set_download_controls(False)
            home.request_progress_confirmation(  # type: ignore[attr-defined]
                decision.message,
                lambda current=request, selected=item: self._history_capability_decision(
                    current, selected
                ),
            )
            return

        self._continue_history_redownload(request, item)

    def _history_capability_decision(
        self, request: DownloadRequest, item: QueueItem
    ) -> None:
        self._set_download_controls(True)
        self._continue_history_redownload(request, item)

    def _continue_history_redownload(
        self, request: DownloadRequest, item: QueueItem
    ) -> None:
        home = self.pages["home"]
        item.artist_override = request.artist_override
        item.filename_override = request.filename_override
        try:
            refreshed = self._download_request_from_item(
                item,
                mode=request.mode,
                quality=request.quality,
                destination=request.destination,
                source_type=request.source_type,
                queue_name=request.queue_name,
                queue_index=request.queue_index,
                queue_total=request.queue_total,
            )
        except PlanningError as exc:
            self._post_download_failure(str(exc))
            self._show_target_not_found(str(exc))
            return

        home.set_live_source(request.url, refreshed.is_live)  # type: ignore[attr-defined]
        self.active_request = refreshed
        home.begin_progress(
            "Recording" if refreshed.is_live else "Preparing ritual",
            live=refreshed.is_live,
        )  # type: ignore[attr-defined]
        self._launch_download_worker(refreshed)

    def _show_download_complete_actions(self, output_path: str) -> None:
        path = Path(output_path)
        if not path.exists():
            return
        self.show_home()
        self.pages["home"].show_download_complete(path)  # type: ignore[attr-defined]

    def _handle_download_complete_action(self, action: str, output_path: str) -> None:
        path = Path(output_path)
        chosen = str(action).strip().lower()
        if chosen == "internal":
            self._open_in_ghostblood(path)
        elif chosen == "external" and path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        elif chosen == "folder":
            folder = path if path.is_dir() else path.parent
            if folder.exists():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    @staticmethod
    def _safe_completion_name(value: str) -> str:
        return safe_output_component(value)

    @staticmethod
    def _unique_completion_path(path: Path) -> Path:
        if not path.exists():
            return path
        counter = 1
        while True:
            candidate = path.with_name(f"{path.stem} ({counter}){path.suffix}")
            if not candidate.exists():
                return candidate
            counter += 1

    def _handle_download_complete_rename(
        self,
        output_path: str,
        artist_name: str,
        file_name: str,
    ) -> None:
        home = self.pages["home"]
        path = Path(output_path)
        if not path.exists() or not path.is_file():
            home.finish_download_rename("", "The downloaded file is unavailable.")  # type: ignore[attr-defined]
            return
        if path.parent.name.strip().casefold() != "unknown":
            home.finish_download_rename("", "This download is no longer in the Unknown folder.")  # type: ignore[attr-defined]
            return

        artist = self._safe_completion_name(artist_name)
        if not artist or artist.casefold() == "unknown":
            home.finish_download_rename("", "Enter the artist name.")  # type: ignore[attr-defined]
            return

        entered_file_name = str(file_name).strip()
        if path.suffix and entered_file_name.casefold().endswith(path.suffix.casefold()):
            entered_file_name = entered_file_name[: -len(path.suffix)]
        stem = self._safe_completion_name(entered_file_name)
        if not stem:
            home.finish_download_rename("", "Enter a file name.")  # type: ignore[attr-defined]
            return

        unknown_folder = path.parent
        artist_folder = unknown_folder.parent / artist
        try:
            artist_folder.mkdir(parents=True, exist_ok=True)
            target = self._unique_completion_path(artist_folder / f"{stem}{path.suffix}")
            shutil.move(str(path), str(target))
            try:
                unknown_folder.rmdir()
            except OSError:
                pass
        except (OSError, shutil.Error) as exc:
            self._append_message_log(f"Download organization failed: {exc}")
            home.finish_download_rename("", "Could not rename the download.")  # type: ignore[attr-defined]
            return

        history_file = self.paths.history / "download-history.json"
        update_completed_history_output(
            history_file,
            path,
            target,
            title=target.stem,
        )
        self.refresh_recent_menu()
        self.pages["preferences"].refresh_history()  # type: ignore[attr-defined]
        home.finish_download_rename(target)  # type: ignore[attr-defined]

    def _open_in_ghostblood(self, path: Path) -> None:
        if not path.is_file():
            return
        self.pages["player"].open_file(path)  # type: ignore[attr-defined]
        self.show_page("player")

    def start_download(self) -> None:
        home = self.pages["home"]
        if home.download_step_active():  # type: ignore[attr-defined]
            return
        if (
            self._current_page_id == "home"
            and not home.is_password_mode()  # type: ignore[attr-defined]
            and home.url_bar.text().strip().casefold() == _PASSCODE_TRIGGER  # type: ignore[attr-defined]
        ):
            if self._passcode_cooldown_active():
                home.show_invalid_url_message()  # type: ignore[attr-defined]
                return
            home.url_bar.clear()  # type: ignore[attr-defined]
            self.begin_password_entry()
            return

        if self._operation_active():
            self._post_download_failure(
                "A download is already active. Finish or cancel it before continuing."
            )
            QMessageBox.information(
                self,
                "Download Active",
                "Wait for the current operation to finish or cancel it.",
            )
            return

        self.preview_page.before_download()  # type: ignore[attr-defined]

        self._start_unified_download()

    def _start_unified_download(self) -> None:
        home = self.pages["home"]
        urls = home.download_urls()  # type: ignore[attr-defined]
        if not urls:
            self._validate_single_url("")
            return
        invalid = [url for url in urls if not is_probable_url(url)]
        if invalid:
            self._post_download_failure("Please enter a valid URL.")
            home.show_invalid_url_message()  # type: ignore[attr-defined]
            return

        if home.queue_is_prepared():  # type: ignore[attr-defined]
            self._begin_queue_setup(
                home.queue_entries(),  # type: ignore[attr-defined]
                home.queue_title(),  # type: ignore[attr-defined]
            )
            return

        self._inspect_download_sources(urls)

    def _operation_active(self) -> bool:
        worker_active = self.download_worker is not None and self.download_worker.isRunning()
        inspector_active = (
            self.source_inspector is not None and self.source_inspector.isRunning()
        )
        preview_active = self.preview_worker is not None and self.preview_worker.isRunning()
        return worker_active or inspector_active or preview_active

    def _choose_download_quality(self) -> str | None:
        default = str(self.settings.value("downloads/default_quality", "Highest"))
        choices = ["Lowest", "Low", "Medium", "High", "Highest"]
        if default not in choices:
            default = "Highest"
        confirm = self.settings.value("downloads/ask_quality", False, type=bool)
        if not confirm:
            return default
        selected, accepted = QInputDialog.getItem(
            self,
            "Confirm Download Quality",
            "Choose download quality:",
            choices,
            choices.index(default),
            False,
        )
        return str(selected) if accepted else None

    def _inspect_download_sources(self, urls: list[str]) -> None:
        self._inspection_urls = list(urls)
        self._inspection_index = 0
        self._inspection_items = []
        self._inspection_profiles = []
        self._inspection_titles = []
        self._set_download_controls(False)
        home = self.pages["home"]
        home.begin_progress("Probing beyond the veil")  # type: ignore[attr-defined]
        self._inspect_next_download_source()

    def _inspect_next_download_source(self) -> None:
        if self._inspection_index >= len(self._inspection_urls):
            self._finish_source_inspection()
            return

        home = self.pages["home"]
        url = self._inspection_urls[self._inspection_index]
        inspector = SourceInspector(
            self.profile_store,
            url,
            home.media_mode(),  # type: ignore[attr-defined]
            self,
            session_store=self.site_session_store,
        )
        inspector.status_changed.connect(home.set_progress_stage)  # type: ignore[attr-defined]
        inspector.finished_result.connect(
            lambda result, source_url=url: self._source_inspection_finished(
                source_url,
                result,
            )
        )
        inspector.finished.connect(inspector.deleteLater)
        self.source_inspector = inspector
        inspector.start()

    def _show_target_not_found(self, detail: str = "") -> None:
        """Hold source/planning failure in Home until the user acknowledges it."""
        if detail:
            self._append_message_log(detail)
        self._set_download_controls(False)
        home = self.pages["home"]
        home.request_progress_acknowledgement(  # type: ignore[attr-defined]
            "Target not found.", self._acknowledge_target_not_found
        )

    def _acknowledge_target_not_found(self) -> None:
        home = self.pages["home"]
        home.end_progress("Ready")  # type: ignore[attr-defined]
        self._set_download_controls(True)

    def _source_inspection_finished(
        self,
        source_url: str,
        result: ResolvedSource,
    ) -> None:
        home = self.pages["home"]
        self.source_inspector = None

        if not result.success:
            message = result.error or f"{APP_NAME} could not inspect this URL."
            self._reset_source_inspection()
            if result.error == "Inspection cancelled.":
                self._set_download_controls(True)
                home.end_progress("Download cancelled")  # type: ignore[attr-defined]
            else:
                self._show_target_not_found(message)
            return

        if result.profile_name and result.profile_name not in self._inspection_profiles:
            self._inspection_profiles.append(result.profile_name)

        try:
            resolved_items = queue_items_from_source(result)
        except PlanningError as exc:
            message = str(exc)
            self._reset_source_inspection()
            self._show_target_not_found(message)
            return

        source_title = str(result.source_title or result.media_title or "").strip()
        if len(resolved_items) > 1 and source_title:
            self._inspection_titles.append(source_title)
        self._inspection_items.extend(resolved_items)
        home.set_live_source(
            source_url, any(item.is_live for item in resolved_items)
        )  # type: ignore[attr-defined]

        self._inspection_index += 1
        QTimer.singleShot(0, self._inspect_next_download_source)

    def _finish_source_inspection(self) -> None:
        home = self.pages["home"]
        urls = list(self._inspection_urls)
        items = list(self._inspection_items)
        profiles = list(self._inspection_profiles)
        titles = list(self._inspection_titles)
        self._reset_source_inspection()

        if not items:
            self._show_target_not_found("No downloadable media items were found.")
            return

        queue_name = (
            titles[0]
            if len(urls) == 1 and len(items) > 1 and titles
            else "Download Queue"
        )
        profile_name = ", ".join(profiles)
        entries = [item.to_display_dict() for item in items]
        home.set_download_queue(urls, queue_name, profile_name, entries)  # type: ignore[attr-defined]
        home.finish_progress_notice("Host signature confirmed.", display_ms=700)  # type: ignore[attr-defined]
        QTimer.singleShot(
            450,
            lambda prepared=entries, name=queue_name: self._source_inspection_ready(
                prepared, name
            ),
        )

    def _source_inspection_ready(
        self, entries: list[dict], queue_name: str
    ) -> None:
        self._set_download_controls(True)
        self._begin_queue_setup(entries, queue_name)

    def _reset_source_inspection(self) -> None:
        self._inspection_urls = []
        self._inspection_index = 0
        self._inspection_items = []
        self._inspection_profiles = []
        self._inspection_titles = []

    def _begin_queue_setup(
        self,
        entries: list[dict],
        queue_name: str,
    ) -> None:
        mode = self.pages["home"].media_mode()
        media_items = tuple(
            item
            for entry in entries
            for item in (
                entry.get("media_items")
                or ({"has_audio": entry.get("has_audio"), "has_video": entry.get("has_video")},)
            )
        )
        decision = media_capability_decision(mode, media_items)
        home = self.pages["home"]
        if decision.action == "stop":
            self._post_download_failure(
                compatibility_error(mode, media_items) or decision.message
            )
            self._set_download_controls(True)
            home.finish_progress_notice(decision.message)  # type: ignore[attr-defined]
            return
        if decision.action == "prompt":
            self._set_download_controls(False)
            home.request_progress_confirmation(  # type: ignore[attr-defined]
                decision.message,
                lambda prepared=list(entries), name=str(queue_name): self._queue_capability_decision(
                    prepared, name
                ),
            )
            return
        home.end_progress(f"{len(entries)} item(s) ready")  # type: ignore[attr-defined]
        self._set_download_controls(True)
        self._continue_queue_setup(entries, queue_name)

    def _queue_capability_decision(
        self, entries: list[dict], queue_name: str
    ) -> None:
        home = self.pages["home"]
        home.end_progress(f"{len(entries)} item(s) ready")  # type: ignore[attr-defined]
        self._set_download_controls(True)
        self._continue_queue_setup(entries, queue_name)

    def _continue_queue_setup(
        self, entries: list[dict], queue_name: str
    ) -> None:
        self._pending_queue_items = [QueueItem(**dict(entry)) for entry in entries]
        self._pending_queue_name = str(queue_name or "Download Queue")
        self._pending_download_quality = ""
        home = self.pages["home"]
        self._pending_download_mode = home.media_mode()  # type: ignore[attr-defined]

        default_quality = str(
            self.settings.value("downloads/default_quality", "Highest")
        )
        choices = ["Lowest", "Low", "Medium", "High", "Highest"]
        if default_quality not in choices:
            default_quality = "Highest"
        ask_quality = self.settings.value(
            "downloads/ask_quality", False, type=bool
        )
        if ask_quality:
            home.begin_download_quality_step(default_quality)  # type: ignore[attr-defined]
            return
        self._download_quality_selected(default_quality)

    def _download_location_plan(self) -> DownloadLocationPlan:
        if not self._pending_queue_items:
            raise RuntimeError("No pending download queue is available.")

        items = self._pending_queue_items
        single_item = items[0] if len(items) == 1 else None
        source_urls = [
            str(item.source_url or item.url).strip()
            for item in items
            if str(item.source_url or item.url).strip()
        ]
        source_url = source_urls[0] if source_urls else str(items[0].url).strip()

        if single_item is not None:
            detected_artist = str(single_item.artist_name or "").strip()
            artist_information_missing = not bool(detected_artist)
            artist_name = str(
                single_item.artist_override or single_item.artist_name or ""
            ).strip()
            original_filename = str(single_item.title or "").strip()
            filename = str(
                single_item.filename_override or single_item.title or ""
            ).strip()
            resolved_title = str(single_item.title or "").strip()
            profile_id = str(single_item.resolver_profile_id or "").strip()
            profile_name = str(single_item.resolver_profile_name or "").strip()
        else:
            detected_values = {
                str(item.artist_name or "").strip()
                for item in items
                if str(item.artist_name or "").strip()
            }
            effective_values = {
                str(item.artist_override or item.artist_name or "").strip()
                for item in items
                if str(item.artist_override or item.artist_name or "").strip()
            }
            detected_artist = next(iter(detected_values)) if len(detected_values) == 1 else ""
            artist_information_missing = any(
                not str(item.artist_name or "").strip() for item in items
            )
            artist_name = next(iter(effective_values)) if len(effective_values) == 1 else ""
            original_filename = ""
            filename = ""
            resolved_title = self._pending_queue_name or "Download Queue"
            profile_ids = {
                str(item.resolver_profile_id or "").strip()
                for item in items
                if str(item.resolver_profile_id or "").strip()
            }
            profile_names = {
                str(item.resolver_profile_name or "").strip()
                for item in items
                if str(item.resolver_profile_name or "").strip()
            }
            profile_id = next(iter(profile_ids)) if len(profile_ids) == 1 else ""
            profile_name = next(iter(profile_names)) if len(profile_names) == 1 else ""

        return DownloadLocationPlan(
            source_url=source_url,
            media_mode=self._pending_download_mode,
            destination_directory=self._default_download_destination(),
            queue_name=self._pending_queue_name,
            item_count=len(items),
            resolved_title=resolved_title,
            detected_artist=detected_artist,
            artist_information_missing=artist_information_missing,
            original_filename=original_filename,
            artist_name=artist_name,
            filename=filename,
            resolver_profile_id=profile_id,
            resolver_profile_name=profile_name,
        )

    def _download_quality_selected(self, quality: str) -> None:
        if not self._pending_queue_items:
            return
        choices = ["Lowest", "Low", "Medium", "High", "Highest"]
        selected = str(quality).strip()
        if selected not in choices:
            selected = "Highest"
        self._pending_download_quality = selected

        # Location confirmation is a required stage of the normal download
        # pipeline. Transfer one coherent plan into the location state instead
        # of reconstructing destination, artist, and filename independently.
        plan = self._download_location_plan()
        home = self.pages["home"]
        home.begin_download_location_step(plan)  # type: ignore[attr-defined]

    def _download_location_selected(self, plan: object) -> None:
        if not self._pending_queue_items:
            return
        if not isinstance(plan, DownloadLocationPlan):
            self._post_download_failure("The download location state was invalid.")
            return
        if plan.item_count != len(self._pending_queue_items):
            self._post_download_failure(
                "The download queue changed while the location state was open."
            )
            self._cancel_inline_download_setup()
            return
        if plan.media_mode != self._pending_download_mode:
            self._post_download_failure(
                "The selected media type changed while the location state was open."
            )
            self._cancel_inline_download_setup()
            return
        expected_source_url = str(
            self._pending_queue_items[0].source_url
            or self._pending_queue_items[0].url
        ).strip()
        if plan.source_url != expected_source_url:
            self._post_download_failure(
                "The download source changed while the location state was open."
            )
            self._cancel_inline_download_setup()
            return

        destination = self._ensure_download_destination(plan.destination_directory)
        if destination is None:
            return

        artist = self._safe_completion_name(plan.artist_name)
        filename = self._safe_completion_name(plan.filename) if plan.filename_editable else ""

        if len(self._pending_queue_items) == 1:
            item = self._pending_queue_items[0]
            detected_artist = self._safe_completion_name(plan.detected_artist)
            original_filename = self._safe_completion_name(plan.original_filename)
            item.artist_override = (
                artist
                if artist
                and artist.casefold() != "unknown"
                and artist != detected_artist
                else ""
            )
            item.filename_override = (
                filename if filename and filename != original_filename else ""
            )
        elif artist and artist.casefold() != "unknown":
            # A multi-item location plan can intentionally apply one common
            # artist folder, but filenames remain per-item. An unchanged common
            # detected artist does not become a synthetic override.
            detected_artist = self._safe_completion_name(plan.detected_artist)
            override = artist if artist != detected_artist else ""
            for item in self._pending_queue_items:
                item.artist_override = override

        self._complete_inline_download_setup(destination)

    def _default_download_destination(self) -> Path:
        stored = str(self.settings.value("downloads/default_folder", "")).strip()
        return Path(stored).expanduser() if stored else Path.home() / "Downloads"

    def _ensure_download_destination(self, destination: Path) -> Path | None:
        try:
            destination.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._post_download_failure(
                f"{APP_NAME} could not use that download folder: {exc}"
            )
            return None
        return destination

    def _complete_inline_download_setup(self, destination: Path) -> None:
        home = self.pages["home"]
        had_inline_step = home.download_step_active()  # type: ignore[attr-defined]
        if had_inline_step:
            home.finish_download_step()  # type: ignore[attr-defined]
            QTimer.singleShot(
                320,
                lambda target=destination: self._launch_pending_queue(target),
            )
        else:
            self._launch_pending_queue(destination)

    def _launch_pending_queue(self, destination: Path) -> None:
        if not self._pending_queue_items:
            return
        quality = self._pending_download_quality or str(
            self.settings.value("downloads/default_quality", "Highest")
        )
        items = list(self._pending_queue_items)
        name = self._pending_queue_name or "Download Queue"
        mode = self._pending_download_mode
        self._pending_queue_items = []
        self._pending_queue_name = "Download Queue"
        self._pending_download_quality = ""
        self._pending_download_mode = "audio"

        self.queue_run = QueueRun(
            items=items,
            destination=destination,
            name=name,
            quality=quality,
            media_mode=mode,
        )
        self._set_download_controls(False)
        home = self.pages["home"]
        first = self.queue_run.current
        home.begin_progress(
            "Recording" if first is not None and first.is_live else "Preparing ritual",
            live=bool(first is not None and first.is_live),
        )  # type: ignore[attr-defined]
        self._start_next_queue_item()

    def _cancel_inline_download_setup(self) -> None:
        self._pending_queue_items = []
        self._pending_queue_name = "Download Queue"
        self._pending_download_quality = ""
        self._pending_download_mode = "audio"
        home = self.pages["home"]
        if home.download_step_active():  # type: ignore[attr-defined]
            home.finish_download_step()  # type: ignore[attr-defined]

    def _download_request_from_item(
        self,
        item: QueueItem,
        *,
        mode: str,
        quality: str,
        destination: Path,
        source_type: str,
        queue_name: str = "",
        queue_index: int | None = None,
        queue_total: int | None = None,
    ) -> DownloadRequest:
        plan = build_execution_plan(
            item, mode, quality, destination, self.profile_store.load()
        )
        return DownloadRequest(
            url=plan.original_url,
            mode=mode,
            quality=quality,
            destination=destination,
            source_type=source_type,
            queue_name=queue_name,
            queue_index=queue_index,
            queue_total=queue_total,
            preferred_profile_id=plan.profile_id,
            preflight_resolved=True,
            is_live=plan.is_live,
            resolved_url=plan.target_url,
            resolver_method=item.resolver_method,
            request_headers=plan.request_headers,
            cookie_file=plan.cookie_file,
            temporary_source=item.temporary_source,
            has_audio=item.has_audio,
            has_video=item.has_video,
            media_items=item.media_items,
            capability_evidence=item.capability_evidence,
            item_key=plan.item_key,
            available_formats=plan.available_formats,
            execution_plan=plan,
            artist_override=plan.artist_override,
            filename_override=plan.filename_override,
        )

    @staticmethod
    def _queue_item_source_type(item: QueueItem) -> str:
        if item.is_live:
            return "live"
        value = str(item.source_type or "queue").strip()
        return value or "queue"

    def _queue_request_without_plan(
        self,
        item: QueueItem,
        run: QueueRun,
        index: int,
        destination: Path,
    ) -> DownloadRequest:
        """Build a history-safe request when planning never reached a worker."""
        return DownloadRequest(
            url=item.url,
            mode=run.media_mode,
            quality=run.quality,
            destination=destination,
            source_type=self._queue_item_source_type(item),
            queue_name=run.name,
            queue_index=index + 1,
            queue_total=run.total,
            is_live=item.is_live,
            resolved_url=item.resolved_url,
            resolver_method=item.resolver_method,
            request_headers=item.request_headers,
            cookie_file=item.cookie_file,
            temporary_source=item.temporary_source,
            has_audio=item.has_audio,
            has_video=item.has_video,
            media_items=item.media_items,
            capability_evidence=item.capability_evidence,
            item_key=item.item_key,
            available_formats=item.available_formats,
            artist_override=item.artist_override,
            filename_override=item.filename_override,
        )

    def _record_queue_failure_before_worker(
        self,
        item: QueueItem,
        run: QueueRun,
        index: int,
        destination: Path,
        error: str,
        failure_kind: DownloadFailureKind,
    ) -> None:
        if not self._history_enabled():
            return
        request = self._queue_request_without_plan(item, run, index, destination)
        append_history_record(
            self.paths.history / "download-history.json",
            "failed",
            failed_history_record(
                request,
                DownloadResult(
                    success=False,
                    profile_id=item.resolver_profile_id,
                    profile_name=item.resolver_profile_name,
                    title=item.title or "Failed download",
                    error=str(error),
                    failure_kind=failure_kind.value,
                ),
            ),
        )

    def _start_next_queue_item(self) -> None:
        run = self.queue_run
        if run is None:
            return
        if run.cancel_requested:
            self._cancel_unstarted_queue_items()
            self._finish_queue()
            return
        if run.finished:
            self._finish_queue()
            return

        item = run.current
        if item is None:
            self._finish_queue()
            return

        item.set_status("checking")
        home = self.pages["home"]
        home.set_queue_item_status(run.index, "Checking")  # type: ignore[attr-defined]
        home.set_recording_active(item.is_live)  # type: ignore[attr-defined]
        home.set_progress_stage(
            "Recording" if item.is_live else "Preparing ritual"
        )  # type: ignore[attr-defined]

        destination = run.destination_for(item)
        try:
            destination.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            item.set_status("failed")
            message = f"{APP_NAME} could not create the download folder: {exc}"
            item.error = message
            run.counts["failed"] += 1
            home.set_queue_item_status(run.index, "Failed")  # type: ignore[attr-defined]
            self._append_message_log(message)
            self._record_queue_failure_before_worker(
                item, run, run.index, destination, message, DownloadFailureKind.FILESYSTEM
            )
            run.advance()
            QTimer.singleShot(0, self._start_next_queue_item)
            return

        try:
            request = self._download_request_from_item(
                item,
                mode=run.media_mode,
                quality=run.quality,
                destination=destination,
                source_type=self._queue_item_source_type(item),
                queue_name=run.name,
                queue_index=run.index + 1,
                queue_total=run.total,
            )
        except PlanningError as exc:
            item.set_status("failed")
            item.error = str(exc)
            run.counts["failed"] += 1
            home.set_queue_item_status(run.index, "Failed")  # type: ignore[attr-defined]
            self._append_message_log(str(exc))
            self._record_queue_failure_before_worker(
                item, run, run.index, destination, str(exc), DownloadFailureKind.MEDIA
            )
            run.advance()
            QTimer.singleShot(0, self._start_next_queue_item)
            return
        self.active_request = request
        self._launch_download_worker(request)

    def _configured_download_request(self, request: DownloadRequest) -> DownloadRequest:
        enabled = self.settings.value(
            "downloads/acceleration_enabled", True, type=bool
        )
        level = str(self.settings.value("downloads/acceleration_level", "Balanced"))
        connections = ACCELERATION_LEVELS.get(level, ACCELERATION_LEVELS["Balanced"])
        return replace(
            request,
            acceleration_enabled=enabled,
            acceleration_connections=connections if enabled else 1,
        )

    def _launch_download_worker(self, request: DownloadRequest) -> None:
        request = self._configured_download_request(request)
        if self.active_request is not None:
            self.active_request = request
        worker = DownloadWorker(
            self.profile_store,
            request,
            self,
            session_store=self.site_session_store,
        )
        worker.status_changed.connect(self._download_status_changed)
        worker.progress_changed.connect(self._download_progress_changed)
        worker.finished_result.connect(self._download_finished)
        worker.finished.connect(worker.deleteLater)
        self.download_worker = worker
        worker.start()

    def cancel_download(self) -> None:
        inspector = self.source_inspector
        if inspector is not None and inspector.isRunning():
            home = self.pages["home"]
            home.mark_cancelling()  # type: ignore[attr-defined]
            inspector.cancel()
            return

        worker = self.download_worker
        if worker is None or not worker.isRunning():
            if self.queue_run is not None:
                self.queue_run.cancel_requested = True
                self._cancel_unstarted_queue_items()
                self._finish_queue()
            return
        request = self.active_request
        if request is not None and request.is_live:
            home = self.pages["home"]
            home.mark_stopping()  # type: ignore[attr-defined]
            worker.stop_recording()
            return
        if self.queue_run is not None:
            self.queue_run.cancel_requested = True
        home = self.pages["home"]
        home.mark_cancelling()  # type: ignore[attr-defined]
        worker.cancel()

    def _validate_single_url(self, url: str) -> bool:
        home = self.pages["home"]
        if not url or not is_probable_url(url):
            self._post_download_failure("Please enter a valid URL.")
            home.show_invalid_url_message()  # type: ignore[attr-defined]
            return False
        return True

    @staticmethod
    def _safe_folder_name(value: str) -> str:
        cleaned = re.sub(r'[<>:"/\\|?*]+', "_", value).strip().rstrip(".")
        return cleaned[:120] or "Download Queue"

    def _history_enabled(self) -> bool:
        return True

    def _set_download_controls(self, enabled: bool) -> None:
        home = self.pages["home"]
        home.set_controls_enabled(enabled)  # type: ignore[attr-defined]
        self.preview_page.set_download_active(not enabled)  # type: ignore[attr-defined]

    def _download_status_changed(self, status: str) -> None:
        home = self.pages["home"]
        run = self.queue_run
        if run is None:
            home.set_progress_stage(status)  # type: ignore[attr-defined]
            return
        home.set_progress_stage(  # type: ignore[attr-defined]
            f"{status} {run.index + 1} of {run.total}"
        )
        home.set_queue_item_status(run.index, status)  # type: ignore[attr-defined]

    def _download_progress_changed(self, update: ProgressUpdate) -> None:
        home = self.pages["home"]
        run = self.queue_run
        if run is None:
            home.update_progress(update)  # type: ignore[attr-defined]
            return
        home.update_progress(update, run.overall_percent(update.percent))  # type: ignore[attr-defined]

    def _validated_download_result(self, result: DownloadResult) -> DownloadResult:
        if result.success and not result.cancelled and not result.output_verified:
            return replace(result, success=False,
                           error="The output was not verified against the requested media type.",
                           failure_kind=DownloadFailureKind.POSTPROCESSING.value)
        if (
            not result.success
            or result.cancelled
            or not self.settings.value(
                "downloads/validate_completed", True, type=bool
            )
        ):
            return result

        raw_output = str(result.output_path or "").strip()
        if not raw_output:
            return replace(
                result,
                success=False,
                error="Download validation failed because no output file was reported.",
                failure_kind=DownloadFailureKind.FILESYSTEM.value,
            )
        output = Path(raw_output)
        try:
            valid = output.is_file() and output.stat().st_size > 0
        except OSError:
            valid = False
        if valid:
            return result
        return replace(
            result,
            success=False,
            error=(
                "Download validation failed because the completed media file "
                "is missing or empty."
            ),
            failure_kind=DownloadFailureKind.FILESYSTEM.value,
        )

    def _download_finished(self, result: DownloadResult) -> None:
        worker = self.download_worker
        request = worker.request if worker is not None else self.active_request
        self.download_worker = None
        self.active_request = None
        if request is None:
            if self.queue_run is None:
                self._set_download_controls(True)
                self.pages["home"].end_progress("Ready")  # type: ignore[attr-defined]
            return

        result = self._validated_download_result(result)
        history_file = self.paths.history / "download-history.json"
        if self._history_enabled():
            if result.cancelled:
                append_history_record(
                    history_file,
                    "cancelled",
                    cancelled_history_record(request, result),
                )
            elif result.success:
                append_history_record(
                    history_file,
                    "completed",
                    history_record(request, result),
                )
            else:
                append_history_record(
                    history_file,
                    "failed",
                    failed_history_record(request, result),
                )

        if self.queue_run is not None:
            self._queue_item_finished(result)
            return

        self._set_download_controls(True)
        home = self.pages["home"]
        if result.cancelled:
            home.finish_progress_notice(  # type: ignore[attr-defined]
                "The download was cancelled and incomplete files were removed."
            )
            self.pages["preferences"].refresh_history()  # type: ignore[attr-defined]
            return
        if result.success:
            home.end_progress("Ready")  # type: ignore[attr-defined]
            home.clear_download_urls()  # type: ignore[attr-defined]
            self.refresh_recent_menu()
            self.pages["preferences"].refresh_history()  # type: ignore[attr-defined]
            output = result.output_path or str(request.destination)
            self._show_download_complete_actions(output)
            return
        error_message = result.error or "The selected URL could not be downloaded."
        self._append_message_log(error_message)
        home.end_progress("Download failed")  # type: ignore[attr-defined]
        self.pages["preferences"].refresh_history()  # type: ignore[attr-defined]
        QMessageBox.critical(self, "Download Failed", error_message)

    def _queue_item_finished(self, result: DownloadResult) -> None:
        run = self.queue_run
        if run is None or run.current is None:
            return
        item = run.current
        home = self.pages["home"]

        if result.cancelled:
            item.error = result.error
            run.mark_current("cancelled")
            home.set_queue_item_status(run.index, "Cancelled")  # type: ignore[attr-defined]
        elif result.success:
            item.output_path = result.output_path
            run.mark_current("completed")
            home.set_queue_item_status(
                run.index,
                "Completed",
                result.title or item.title,
            )  # type: ignore[attr-defined]
        else:
            item.error = result.error or "The selected URL could not be downloaded."
            run.mark_current("failed")
            home.set_queue_item_status(run.index, "Failed")  # type: ignore[attr-defined]
            self._append_message_log(item.error)

        run.advance()
        if run.cancel_requested:
            self._cancel_unstarted_queue_items()
            self._finish_queue()
        else:
            QTimer.singleShot(0, self._start_next_queue_item)

    def _cancel_unstarted_queue_items(self) -> None:
        run = self.queue_run
        if run is None:
            return
        history_file = self.paths.history / "download-history.json"
        home = self.pages["home"]
        for index, item in run.cancel_remaining():
            home.set_queue_item_status(index, "Cancelled")  # type: ignore[attr-defined]
            destination = run.destination_for(item)
            try:
                request = self._download_request_from_item(
                    item,
                    mode=run.media_mode,
                    quality=run.quality,
                    destination=destination,
                    source_type=self._queue_item_source_type(item),
                    queue_name=run.name,
                    queue_index=index + 1,
                    queue_total=run.total,
                )
            except PlanningError:
                request = self._queue_request_without_plan(item, run, index, destination)
            if self._history_enabled():
                append_history_record(
                    history_file,
                    "cancelled",
                    cancelled_history_record(
                        request,
                        DownloadResult(
                            success=False,
                            cancelled=True,
                            profile_id=item.resolver_profile_id,
                            profile_name=item.resolver_profile_name,
                            title=item.title or "Cancelled download",
                            error="Queue cancelled before this item started.",
                        ),
                    ),
                )

    def _finish_queue(self) -> None:
        run = self.queue_run
        if run is None:
            return
        self.queue_run = None
        self._set_download_controls(True)
        home = self.pages["home"]
        counts = dict(run.counts)
        total = run.total

        if counts["cancelled"] and not counts["completed"] and not counts["failed"]:
            status = "Download cancelled" if total == 1 else "Queue cancelled"
        elif total == 1 and counts["failed"]:
            status = "Download failed"
        elif total == 1 and counts["completed"]:
            status = "Ready"
        else:
            status = (
                f"{counts['completed']} completed, "
                f"{counts['failed']} failed, {counts['cancelled']} cancelled"
            )
        home.end_progress(status)  # type: ignore[attr-defined]

        if counts["failed"] == 0 and counts["cancelled"] == 0:
            home.clear_download_urls()  # type: ignore[attr-defined]

        self.refresh_recent_menu()
        self.pages["preferences"].refresh_history()  # type: ignore[attr-defined]

        if total == 1:
            item = run.items[0]
            if counts["completed"]:
                output = item.output_path or str(run.destination_for(item))
                self._show_download_complete_actions(output)
            elif counts["cancelled"]:
                home.finish_progress_notice(  # type: ignore[attr-defined]
                    "The download was cancelled and incomplete files were removed."
                )
            else:
                QMessageBox.critical(
                    self,
                    "Download Failed",
                    item.error or "The selected URL could not be downloaded.",
                )
            return

        QMessageBox.information(
            self,
            "Download Queue Finished",
            f"Processed {total} item(s).\n\n"
            f"Completed: {counts['completed']}\n"
            f"Failed: {counts['failed']}\n"
            f"Cancelled: {counts['cancelled']}",
        )

    @staticmethod
    def _format_storage_size(byte_count: int) -> str:
        amount = float(max(0, int(byte_count)))
        units = ("B", "KB", "MB", "GB", "TB")
        for unit in units:
            if amount < 1024 or unit == units[-1]:
                return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
            amount /= 1024
        return f"{amount:.1f} TB"

    def _cache_status(self) -> tuple[int, int]:
        usage = disposable_cache_usage(self.paths)
        return usage.files, usage.bytes

    def handle_history_action(self, action: str) -> None:
        if action == "clear_cache":
            if self._operation_active():
                QMessageBox.information(
                    self,
                    "Temporary Files & Cache",
                    "Temporary data cannot be cleared while a download, inspection, or Preview operation is active.",
                )
                return
            usage = disposable_cache_usage(self.paths)
            if usage.empty:
                QMessageBox.information(
                    self,
                    "Temporary Files & Cache",
                    "There are no Ghostblood temporary files or cached data to clear.",
                )
                return
            noun = "file" if usage.files == 1 else "files"
            answer = QMessageBox.question(
                self,
                "Clear Temporary Files & Cache",
                f"Remove {self._format_storage_size(usage.bytes)} across {usage.files} temporary {noun}?\n\n"
                "Completed downloads, the packaged OST, settings, and download history will not be deleted.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            result = clear_disposable_cache(self.paths)
            preferences = self.pages.get("preferences")
            if preferences is not None:
                preferences.refresh_cache_status()  # type: ignore[attr-defined]
            if result.failed_paths:
                QMessageBox.warning(
                    self,
                    "Temporary Data Partially Cleared",
                    f"Removed {self._format_storage_size(result.removed_bytes)}, but "
                    f"{len(result.failed_paths)} temporary location(s) could not be removed.",
                )
            else:
                QMessageBox.information(
                    self,
                    "Temporary Data Cleared",
                    f"Removed {self._format_storage_size(result.removed_bytes)} of Ghostblood temporary files and cached data.",
                )
            return

        history_file = self.paths.history / "download-history.json"
        data = read_history(history_file)
        total = sum(len(records) for records in data.values())

        if action == "clear":
            if total == 0:
                QMessageBox.information(
                    self,
                    "Download History",
                    "There is no download history to clear.",
                )
                return
            answer = QMessageBox.question(
                self,
                "Clear Download History",
                "Clear completed, cancelled, and failed download history?\n\nDownloaded media files will not be deleted.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            clear_history_file(history_file)
            self.refresh_recent_menu()
            self.pages["preferences"].refresh_history()  # type: ignore[attr-defined]
            QMessageBox.information(
                self,
                "Download History Cleared",
                f"{APP_NAME}'s download history has been cleared.",
            )
            return

        if action == "export":
            if total == 0:
                QMessageBox.information(
                    self,
                    "Export Download History",
                    "There is no download history to export.",
                )
                return
            default_path = Path.home() / "Downloads" / "ghostblood-download-history.json"
            selected, _filter = QFileDialog.getSaveFileName(
                self,
                "Export Download History",
                str(default_path),
                "JSON files (*.json)",
            )
            if not selected:
                return
            output = Path(selected)
            if output.suffix.lower() != ".json":
                output = output.with_suffix(".json")
            try:
                exported = export_history_file(history_file, output)
            except OSError as exc:
                QMessageBox.critical(
                    self,
                    "Export Failed",
                    f"{APP_NAME} could not export the download history.\n\n{exc}",
                )
                return
            if exported == 0:
                QMessageBox.information(
                    self,
                    "Export Download History",
                    "There is no download history to export.",
                )
                return
            QMessageBox.information(
                self,
                "History Exported",
                f"Exported {exported} history record(s).\n\n{output}",
            )
