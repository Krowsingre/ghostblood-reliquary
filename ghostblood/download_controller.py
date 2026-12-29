from __future__ import annotations

import re
import shutil
import threading
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlparse

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from .acceleration import DEFAULT_ACCELERATION_LEVEL, acceleration_connections
from .audio_extraction import DEFAULT_AUDIO_FORMAT, normalize_audio_format
from .config import APP_NAME
from .diagnostics import attempt_started, failure_line, resolution_lines
from .dialogs import CustomRedownloadDialog
from .download_queue import QueueItem, QueueRun
from .parallel_queue import MAX_PARALLEL, ParallelPlan, looks_throttled, partial_key, source_host
from .download_location import DownloadLocationPlan, safe_output_component
from .operation_registry import CACHE_CLEAR_SET, DOWNLOAD_SET, INSPECT_SET, CoordinationMixin
from .downloader import (
    DownloadFailureKind, DownloadRequest, DownloadResult, DownloadWorker, PlayerInspector, ProgressUpdate, SourceInspector,
    append_history_record, append_history_records, cancelled_history_record, clear_history_file,
    export_history_file, failed_history_record, history_record, read_history,
    update_completed_history_output,
)
from .maintenance import clear_disposable_cache, disposable_cache_usage
from .profiles import is_probable_url
from .signin_worker import SignInWorker
from .site_login import Outcome, installed_cookie_browsers
from .hidden_browser import find_browser
from .site_sessions import CookieImportError, browser_cookie_source, set_browser_cookie_source
from .preview_stream import PreviewInput, PreviewResolution
from .source_resolver import ResolutionState, ResolvedSource
from .media_capabilities import compatibility_error, media_capability_decision
from .execution_plan import (
    PlanningError,
    build_execution_plan,
    queue_items_from_source,
    select_source_item,
)

_PASSCODE_TRIGGER = "password"



def _format_duration(seconds: object) -> str:
    try:
        total = int(round(float(seconds)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return ""
    if total <= 0:
        return ""
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


_DIRECT_KINDS = {"direct-media", "hls", "dash"}


def snatch_needs_confirmation(result: ResolvedSource) -> bool:
    """True when Ghostblood found media on a page the user did not name directly.

    A recognised site (yt-dlp or gallery-dl) is trusted. Media lifted out of an
    ordinary web page, or several distinct files found on one page, is shown to
    the user first. A pasted direct media URL resolves with no failed attempts
    before it, so it never asks.
    """
    if not result.success:
        return False
    if len(_page_candidates(result)) > 1:
        return True
    if result.restrictions or result.discovery_incomplete:
        # Players were skipped or not checked: say so before downloading.
        return True
    return result.method in _DIRECT_KINDS and bool(result.diagnostics)


def _page_candidates(result: ResolvedSource) -> tuple[ResolvedSource, ...]:
    if result.candidates:
        return tuple(result.candidates)
    return ()


def _snatch_title(result: ResolvedSource, descriptor: dict | None = None) -> str:
    descriptor = descriptor or {}
    title = " ".join(
        str(
            descriptor.get("title")
            or (result.source_title if result.is_grouped else "")
            or result.media_title
            or ""
        ).split()
    )
    if title:
        return title
    url = str(descriptor.get("url") or result.resolved_url or result.original_url)
    return url.rstrip("/").rsplit("/", 1)[-1].split("?", 1)[0] or url


def snatch_variants(result: ResolvedSource) -> list[tuple[str, ResolvedSource]]:
    """One (title, complete ResolvedSource) per file found on the page.

    Each candidate is used exactly as discovery built it: its own handler,
    entries, headers, cookie file and formats. Nothing is copied from the first
    candidate to the others.
    """
    candidates = _page_candidates(result)
    descriptors = tuple(result.target_candidates or ())
    if len(candidates) <= 1:
        single = replace(result, target_candidates=(), requires_target_selection=False)
        return [(_snatch_title(result), single)]
    variants: list[tuple[str, ResolvedSource]] = []
    for index, candidate in enumerate(candidates):
        descriptor = dict(descriptors[index]) if index < len(descriptors) else {}
        title = _snatch_title(candidate, descriptor)
        if candidate.is_grouped:
            count = len(candidate.media_items or candidate.entries or ())
            if count > 1:
                title = f"{title} ({count} files)"
        variants.append((title, candidate))
    return variants


def snatch_notes(result: ResolvedSource, count: int) -> list[str]:
    """The informational lines under the picker (no actions in this update)."""
    lines: list[str] = []
    if count > 1:
        lines.append(f"{count} videos available")
    sign_in = sum(1 for state, _host in result.restrictions if state != ResolutionState.DRM_PROTECTED.value)
    drm = sum(1 for state, _host in result.restrictions if state == ResolutionState.DRM_PROTECTED.value)
    if sign_in:
        lines.append(
            "1 additional player requires sign-in."
            if sign_in == 1
            else f"{sign_in} additional players require sign-in."
        )
    if drm:
        lines.append(
            "1 additional player is DRM protected."
            if drm == 1
            else f"{drm} additional players are DRM protected."
        )
    if result.discovery_incomplete:
        lines.append("Some players could not be checked.")
    return lines


_SIGN_IN_STATES = {
    ResolutionState.AUTHENTICATION_REQUIRED.value,
    ResolutionState.SESSION_EXPIRED.value,
}


def snatch_sign_in_player(result: ResolvedSource) -> str:
    """The first player on the page that a sign-in could open, or "".

    A DRM-protected player never qualifies: signing in can't make it
    downloadable, so the picker never offers it.
    """
    for state, url in getattr(result, "restricted_players", ()) or ():
        if state in _SIGN_IN_STATES and urlparse(str(url or "")).scheme in {"http", "https"}:
            return str(url)
    return ""


def snatch_sign_in_line(result: ResolvedSource, notes: list[str]) -> int:
    """Index of the note that gets the "Sign in" link, or -1."""
    if not snatch_sign_in_player(result):
        return -1
    for index, line in enumerate(notes):
        if "sign-in" in line:
            return index
    return -1


def merge_player_files(saved: ResolvedSource, player_url: str, found: ResolvedSource) -> ResolvedSource:
    """The picker's page result with the files of one player added to it.

    Every file already offered stays, in the same place, so whatever the user
    was looking at stays selected. The player's restriction is taken away.
    """
    existing = list(_page_candidates(saved)) or [replace(saved, candidates=())]
    descriptors = list(saved.target_candidates or ())
    while len(descriptors) < len(existing):
        descriptors.append({})
    known = {c.selection_key for c in existing if str(c.selection_key or "").startswith("v3:")}
    new_files = list(_page_candidates(found)) or [replace(found, candidates=())]
    new_descriptors = list(found.target_candidates or ())
    for index, candidate in enumerate(new_files):
        if candidate.selection_key and candidate.selection_key in known:
            continue
        existing.append(replace(candidate, original_url=saved.original_url, candidates=()))
        descriptors.append(dict(new_descriptors[index]) if index < len(new_descriptors) else {})
    host = (urlparse(player_url).hostname or "").casefold()
    players = tuple(
        (state, url) for state, url in (saved.restricted_players or ()) if url != player_url
    )
    still_restricted_hosts = {
        (urlparse(url).hostname or "").casefold() for _state, url in players
    }
    restrictions = tuple(
        (state, item_host)
        for state, item_host in (saved.restrictions or ())
        if not (item_host.casefold() == host and host not in still_restricted_hosts)
    )
    primary = existing[0]
    return replace(
        primary,
        candidates=tuple(existing),
        target_candidates=tuple(descriptors),
        requires_target_selection=len(existing) > 1,
        restrictions=restrictions,
        restricted_players=players,
        discovery_incomplete=saved.discovery_incomplete,
    )


def snatch_preview_direct(variant: ResolvedSource) -> bool:
    """True when the found file itself can be played (no engine needed)."""
    return variant.method in _DIRECT_KINDS and not variant.is_grouped


def snatch_preview_resolution(variant: ResolvedSource, mode: str, title: str) -> PreviewResolution:
    """Preview the exact file that was found, with the headers it needs."""
    url = str(variant.resolved_url or variant.original_url)
    audio_only = variant.has_video is False
    return PreviewResolution(
        inputs=(
            PreviewInput(
                url=url,
                headers=dict(variant.request_headers),
                has_video=variant.has_video is not False,
                has_audio=variant.has_audio is not False,
            ),
        ),
        mode="audio" if (mode == "audio" or audio_only) else "video",
        profile_id=variant.profile_id,
        profile_name=variant.profile_name,
        is_live=bool(variant.is_live),
        title=title,
        source_url=variant.original_url,
    )


def _display_site(url: str) -> str:
    host = (urlparse(str(url or "")).hostname or "").casefold()
    host = host[4:] if host.startswith("www.") else host
    return host or "this site"


class DownloadWorkflowMixin(CoordinationMixin):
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
        if self._tools_update_blocks_start():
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
        if self._tools_update_blocks_start():
            return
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

    def _show_download_complete_actions(
        self, output_path: str, *, heading: str = "", detail: str = ""
    ) -> None:
        path = Path(output_path)
        if not path.exists():
            return
        self.show_home()
        self.pages["home"].show_download_complete(  # type: ignore[attr-defined]
            path, heading=heading, detail=detail
        )

    def _handle_download_complete_action(self, action: str, output_path: str) -> None:
        path = Path(output_path)
        chosen = str(action).strip().lower()
        if chosen == "internal":
            self._open_in_ghostblood(path)
        elif chosen == "external" and path.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        elif chosen == "send" and self._transfer_available():
            paths = [Path(p) for p in getattr(self, "_completion_paths", [])] or ([path] if path.is_file() else [])
            if paths:  # a folder that stood in for a missing output is never offered for sending
                self._choose_send_target(paths)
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

        if self._tools_update_blocks_start():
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
        # A parallel queue is busy for its whole life: while items run, in the gaps
        # between items, and while it is cancelling or finishing (GB-007).
        parallel_active = getattr(self, "_parallel_plan", None) is not None or any(
            worker is not None and worker.isRunning()
            for worker in getattr(self, "_parallel_workers", {}).values()
        )
        return worker_active or inspector_active or preview_active or parallel_active

    def _tools_update_blocks_start(self) -> bool:
        """True (and says so) while Ghostblood checks or replaces its tools.

        The update side already refuses to start during a download; this is the
        other direction, so a download, inspection or Preview never starts while
        a runtime executable may be replaced (GB-007, V7A-019).
        """
        active = getattr(self, "_profile_update_active", None)
        if active is None or not active():
            return False
        self._post_download_failure(
            "Ghostblood is checking or updating its tools. Try again when that finishes."
        )
        return True

    def _default_download_quality(self) -> str:
        default = str(self.settings.value("downloads/default_quality", "Highest"))
        return default if default in ("Lowest", "Low", "Medium", "High", "Highest") else "Highest"

    def _choose_download_quality(self) -> str | None:
        default = self._default_download_quality()
        choices = ["Lowest", "Low", "Medium", "High", "Highest"]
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
        self._attempt_serial = getattr(self, "_attempt_serial", 0) + 1
        self._attempt_id = f"d{self._attempt_serial}"
        self._append_message_log(
            attempt_started(
                self._attempt_id,
                self.pages["home"].media_mode(),  # type: ignore[attr-defined]
                list(urls),
            )
        )
        self._inspection_urls = list(urls)
        self._inspection_index = 0
        self._inspection_items = []
        self._inspection_profiles = []
        self._inspection_titles = []
        self._inspection_notes = []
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
        if not self._own(f"inspect-{id(inspector)}", INSPECT_SET):
            inspector.deleteLater()
            self._post_download_failure("Another task is using what this one needs (Stricter Task Coordination is on). Try again when it finishes.")
            return
        inspector.finished.connect(lambda owner=f"inspect-{id(inspector)}": self._disown(owner))
        self.source_inspector = inspector
        inspector.start()

    # ----- confirm-and-pick for media found on a page -----------------------

    def _begin_snatch_confirmation(
        self,
        source_url: str,
        result: ResolvedSource,
        *,
        start_index: int = 0,
        extra_notes: tuple[str, ...] = (),
    ) -> None:
        variants = snatch_variants(result)
        mode = self.pages["home"].media_mode()  # type: ignore[attr-defined]
        self._snatch = {
            "source_url": source_url,
            "variants": variants,
            "mode": mode,
            "result": result,
        }
        start_index = start_index if 0 <= start_index < len(variants) else 0
        self._append_message_log(
            f"[{getattr(self, '_attempt_id', 'd0')}] Found {len(variants)} file(s) on a page; asking the user to confirm."
        )
        page = self.preview_page
        self._cancel_preview_worker()  # type: ignore[attr-defined]
        self._stop_preview_stream()  # type: ignore[attr-defined]
        page.clear_media()  # type: ignore[attr-defined]
        self._preview_items = [(title, str(v.resolved_url or v.original_url)) for title, v in variants]
        self._preview_index = start_index
        self._preview_context = "snatch"
        self._preview_media_mode = mode
        self._preview_overrides = {}
        self._sync_preview_preferences()  # type: ignore[attr-defined]
        if self._current_page_id != "preview":
            self.show_page("preview", remember=True)
        notes = snatch_notes(result, len(variants)) + [str(n) for n in extra_notes if n]
        page.set_snatch_mode(  # type: ignore[attr-defined]
            True, notes, sign_in_line=snatch_sign_in_line(result, notes)
        )
        page.set_queue([title for title, _v in variants], start_index, "Highest")  # type: ignore[attr-defined]
        self._play_snatch_item(start_index)

    # ----- signing in to an embedded player's own site, from the picker -----

    def _snatch_sign_in(self) -> None:
        """The picker's "Sign in": sign in to one player's site, keep the rest."""
        snatch = getattr(self, "_snatch", None)
        worker = getattr(self, "_signin_worker", None)
        if snatch is None or (worker is not None and worker.isRunning()):
            return
        result = snatch["result"]
        player = snatch_sign_in_player(result)
        if not player:
            return
        self._picker_sign_in = {
            "result": result,
            "source_url": snatch["source_url"],
            "index": self._preview_index,
            "player": player,
        }
        # Put the picker away without losing it: the inspection that found
        # these files is still waiting for the user's choice.
        self._snatch = None
        self._cancel_preview_worker()  # type: ignore[attr-defined]
        self._stop_preview_stream()  # type: ignore[attr-defined]
        self.preview_page.clear_media()  # type: ignore[attr-defined]
        self.preview_page.set_snatch_mode(False)  # type: ignore[attr-defined]
        host = _display_site(player)
        self._signin_url = player
        self._signin_urls = [player]
        self._append_message_log(
            f"[{getattr(self, '_attempt_id', 'd0')}] A player on the page is hosted on {host}; "
            "the user asked to sign in there."
        )
        self.show_home()
        home = self.pages["home"]
        home.end_progress("Ready")  # type: ignore[attr-defined]
        browsers = installed_cookie_browsers()
        home.show_sign_in(  # type: ignore[attr-defined]
            host,
            f"This sign-in is for {host}, where one of the page's players is hosted. "
            "Nothing is sent to the page's own site.",
            browsers,
            browsers[0] if browsers else "",
            find_browser() is not None,
        )

    def _picker_sign_in_active(self) -> bool:
        return getattr(self, "_picker_sign_in", None) is not None

    def _restore_picker(self, extra_notes: tuple[str, ...] = (), result: ResolvedSource | None = None) -> None:
        saved = getattr(self, "_picker_sign_in", None)
        self._picker_sign_in = None
        if saved is None:
            return
        self._begin_snatch_confirmation(
            saved["source_url"],
            result or saved["result"],
            start_index=saved["index"],
            extra_notes=extra_notes,
        )

    def _recheck_picker_player(self) -> None:
        """After signing in: check only that player again, then reopen the picker."""
        saved = getattr(self, "_picker_sign_in", None)
        if saved is None:
            return
        home = self.pages["home"]
        self._set_download_controls(False)
        home.begin_progress("Checking the player again")  # type: ignore[attr-defined]
        inspector = PlayerInspector(
            self.profile_store,
            saved["source_url"],
            saved["player"],
            home.media_mode(),  # type: ignore[attr-defined]
            self,
            session_store=self.site_session_store,
        )
        inspector.status_changed.connect(home.set_progress_stage)  # type: ignore[attr-defined]
        inspector.finished_result.connect(self._picker_player_checked)
        inspector.finished.connect(inspector.deleteLater)
        self.source_inspector = inspector
        inspector.start()

    def _picker_player_checked(self, result: ResolvedSource) -> None:
        self.source_inspector = None
        saved = getattr(self, "_picker_sign_in", None)
        if saved is None:
            return
        player = saved["player"]
        host = _display_site(player)
        attempt = getattr(self, "_attempt_id", "d0")
        home = self.pages["home"]
        home.end_progress("Ready")  # type: ignore[attr-defined]
        if result.success:
            merged = merge_player_files(saved["result"], player, result)
            added = len(_page_candidates(merged) or (merged,)) - len(
                _page_candidates(saved["result"]) or (saved["result"],)
            )
            self._append_message_log(f"[{attempt}] Signed in to {host}; the player gave {added} more file(s).")
            self._restore_picker(result=merged)
            return
        if result.state == ResolutionState.CANCELLED:
            self._append_message_log(f"[{attempt}] Checking the player on {host} again was cancelled.")
            self._restore_picker()
            return
        self._append_message_log(f"[{attempt}] Signed in to {host}, but its player still gave no file.")
        self._restore_picker((f"Signed in, but {host} still would not give access.",))

    def _play_snatch_item(self, index: int) -> None:
        snatch = getattr(self, "_snatch", None)
        if snatch is None or not 0 <= index < len(snatch["variants"]):
            return
        self._cancel_preview_worker()  # type: ignore[attr-defined]
        self._stop_preview_stream()  # type: ignore[attr-defined]
        self._preview_index = index
        self._preview_start_ms = 0
        page = self.preview_page
        page.clear_media()  # type: ignore[attr-defined]
        title, variant = snatch["variants"][index]
        if snatch_preview_direct(variant):
            resolution = snatch_preview_resolution(variant, snatch["mode"], title)
            self._preview_resolved(resolution, self._preview_token)  # type: ignore[attr-defined]
            return
        # A player or gallery found on the page: Preview goes through its own
        # engine, exactly as normal Preview does. A failure shows on this file
        # only; the other files stay available.
        page.set_loading(True, "Resolving original source")  # type: ignore[attr-defined]
        self._launch_preview_resolver(  # type: ignore[attr-defined]
            str(variant.resolved_url or variant.original_url), "Highest", source=variant
        )

    def _finish_snatch(self, download_all: bool, index: int) -> None:
        snatch = self._snatch
        self._snatch = None
        variants = snatch["variants"]
        chosen = variants if download_all else [variants[index]]
        self._cancel_preview_worker()  # type: ignore[attr-defined]
        self._stop_preview_stream()  # type: ignore[attr-defined]
        self.preview_page.clear_media()  # type: ignore[attr-defined]
        self.preview_page.set_snatch_mode(False)  # type: ignore[attr-defined]
        self.show_home()
        try:
            items = [
                item
                for _title, variant in chosen
                for item in queue_items_from_source(variant)
            ]
        except PlanningError as exc:
            self._reset_source_inspection()
            self._show_target_not_found(str(exc))
            return
        names = [variant.profile_name for _t, variant in chosen if variant.profile_name]
        for name in names:
            if name not in self._inspection_profiles:
                self._inspection_profiles.append(name)
        if len(chosen) > 1:
            self._inspection_titles.append(f"{len(chosen)} files from one page")
        self._append_message_log(
            f"[{getattr(self, '_attempt_id', 'd0')}] User confirmed {len(items)} found file(s)."
        )
        self._inspection_items.extend(items)
        self._inspection_index += 1
        QTimer.singleShot(0, self._inspect_next_download_source)

    def _decline_snatch(self, *, navigate: bool = True) -> None:
        if getattr(self, "_snatch", None) is None:
            return
        self._snatch = None
        self._cancel_preview_worker()  # type: ignore[attr-defined]
        self._stop_preview_stream()  # type: ignore[attr-defined]
        self.preview_page.clear_media()  # type: ignore[attr-defined]
        self.preview_page.set_snatch_mode(False)  # type: ignore[attr-defined]
        self._reset_source_inspection()
        self._append_message_log(
            f"[{getattr(self, '_attempt_id', 'd0')}] User declined the file found on the page."
        )
        if navigate and self._current_page_id == "preview":
            self.show_home()
        self._set_download_controls(False)
        self.pages["home"].request_progress_acknowledgement(  # type: ignore[attr-defined]
            "That was not the file you wanted.", self._acknowledge_target_not_found
        )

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
        for line in resolution_lines(getattr(self, "_attempt_id", "d0"), source_url, result):
            self._append_message_log(line)

        if not result.success:
            message = result.error or f"{APP_NAME} could not inspect this URL."
            if self._offer_sign_in(source_url, result):
                return
            self._reset_source_inspection()
            if result.error == "Inspection cancelled.":
                self._set_download_controls(True)
                home.end_progress("Download cancelled")  # type: ignore[attr-defined]
            else:
                self._show_target_not_found(message)
            return

        if snatch_needs_confirmation(result):
            self._begin_snatch_confirmation(source_url, result)
            return

        self._accept_inspection_result(source_url, result)

    # ----- signing in to sites that need it (hidden browser, nothing stored) ----

    def _offer_sign_in(self, source_url: str, result: ResolvedSource) -> bool:
        """Turn the function bar into the sign-in card when a site needs a login."""
        if getattr(result, "state", None) != ResolutionState.AUTHENTICATION_REQUIRED:
            return False
        tried = getattr(self, "_signin_tried", None)
        if tried is None:
            tried = self._signin_tried = set()
        host = (urlparse(source_url).hostname or "").casefold()
        if host.startswith("www."):
            host = host[4:]
        if source_url in tried:
            # Signed in (or used the browser's sign-in) and still refused.
            used_browser = browser_cookie_source(source_url)
            set_browser_cookie_source("", [source_url])
            tried.discard(source_url)
            if used_browser:
                name = used_browser.title()
                self._signin_card_message = (
                    f"{name} did not give access to {host or 'this site'}. Make sure you are "
                    f"signed in there, close {name} and try again, pick another browser, "
                    "or type your details instead."
                )
            else:
                self._reset_source_inspection()
                self._show_target_not_found(
                    f"Signed in, but {host or 'the site'} still would not give access."
                )
                return True
        self._signin_url = source_url
        self._signin_urls = list(self._inspection_urls)
        self._append_message_log(
            f"[{getattr(self, '_attempt_id', 'd0')}] {host or 'The site'} needs a sign-in; asking the user."
        )
        home = self.pages["home"]
        home.end_progress("Ready")  # type: ignore[attr-defined]
        browsers = installed_cookie_browsers()
        # 5a: ask once whether typing details can work here (needs a
        # Chromium-based browser) so the card never asks for a password it
        # cannot use.
        can_type = find_browser() is not None
        home.show_sign_in(  # type: ignore[attr-defined]
            host or "this site", getattr(self, "_signin_card_message", ""), browsers,
            browsers[0] if browsers else "", can_type,
        )
        self._signin_card_message = ""
        return True

    def _sign_in_submitted(self, username: str, password: str) -> None:
        worker = getattr(self, "_signin_worker", None)
        if worker is not None and worker.isRunning():
            return
        home = self.pages["home"]
        # 4.4: the browser picked in the card drives the hidden browser when it can.
        worker = SignInWorker(
            self._signin_url, username, password, self,
            browser=home.sign_in.selected_browser(),  # type: ignore[attr-defined]
        )
        worker.status_changed.connect(lambda text: home.sign_in.show_busy(text))  # type: ignore[attr-defined]
        worker.code_needed.connect(lambda prompt: home.sign_in.ask_code(prompt))  # type: ignore[attr-defined]
        worker.finished_result.connect(self._sign_in_finished)
        worker.finished.connect(worker.deleteLater)
        self._signin_worker = worker
        home.sign_in.show_busy("Starting a hidden browser")  # type: ignore[attr-defined]
        worker.start()

    def _sign_in_code_submitted(self, code: str) -> None:
        worker = getattr(self, "_signin_worker", None)
        if worker is not None:
            self.pages["home"].sign_in.show_busy("Checking the code")  # type: ignore[attr-defined]
            worker.provide_code(code)

    def _sign_in_finished(self, result) -> None:
        self._signin_worker = None
        home = self.pages["home"]
        log = f"[{getattr(self, '_attempt_id', 'd0')}] Sign-in finished: {result.outcome.value}"
        if result.heading:
            log += f" (page said: {result.heading[:80]})"
        self._append_message_log(log)
        if result.outcome is Outcome.CANCELLED:
            return
        if result.outcome is Outcome.SIGNED_IN and self._picker_sign_in_active():
            # Only the player's own site keeps this sign-in.
            self.site_session_store.add_browser_cookies(result.cookies, only_for=[self._signin_url])
            home.hide_sign_in(on_finished=self._recheck_picker_player)  # type: ignore[attr-defined]
            return
        if result.outcome is Outcome.SIGNED_IN:
            self.site_session_store.add_browser_cookies(result.cookies)
            self._signin_tried.add(self._signin_url)
            urls = list(self._signin_urls)
            home.hide_sign_in(on_finished=lambda: self._inspect_download_sources(urls))  # type: ignore[attr-defined]
            return
        messages = {
            Outcome.WRONG_CREDENTIALS: "The site did not accept that username and password.",
            Outcome.WAITING_APPROVAL: "Nobody approved the sign-in in time. Try again.",
            Outcome.CAPTCHA: (
                "The site asked for a captcha, which a hidden browser cannot answer. "
                "Try \"Use my browser's sign-in\"."
            ),
            Outcome.PASSKEY_ONLY: (
                "This account only offers a passkey or fingerprint sign-in. "
                "Try \"Use my browser's sign-in\"."
            ),
            Outcome.UNSUPPORTED: (
                "The site asked for something Ghostblood cannot fill in"
                + (f" (\"{result.heading[:40]}\")." if result.heading else ".")
            ),
            Outcome.LOCKED: (
                "The site is warning about this sign-in"
                + (f" (\"{result.message[:60]}\")" if result.message else "")
                + ". Ghostblood stopped so it does not make things worse. Sign in on the site "
                "yourself first, then try \"Use my browser's sign-in\"."
            ),
            Outcome.NO_BROWSER: (
                "Typing your details needs Edge, Chrome, Brave or Vivaldi, and none was found "
                "(Firefox cannot be used for this). Try \"Use my browser's sign-in\"; Firefox works there."
            ),
            Outcome.ERROR: "The sign-in did not finish. Try again.",
        }
        home.sign_in.show_error(  # type: ignore[attr-defined]
            messages.get(result.outcome, "The sign-in did not finish.")
        )

    def _sign_in_use_browser(self, browser: str = "") -> None:
        home = self.pages["home"]
        browsers = installed_cookie_browsers()
        if not browsers:
            home.sign_in.show_error("No supported browser was found on this computer.")  # type: ignore[attr-defined]
            return
        choice = browser if browser in browsers else browsers[0]
        if self._picker_sign_in_active():
            set_browser_cookie_source(choice, [self._signin_url])
            self._append_message_log(
                f"[{getattr(self, '_attempt_id', 'd0')}] Using the sign-in of {choice} for "
                f"{_display_site(self._signin_url)} only."
            )
            home.hide_sign_in(on_finished=self._recheck_picker_player)  # type: ignore[attr-defined]
            return
        # GB-016: only for the sites that asked for a sign-in, not every later item.
        set_browser_cookie_source(choice, [self._signin_url, *self._signin_urls])
        self._signin_tried.add(self._signin_url)
        self._append_message_log(
            f"[{getattr(self, '_attempt_id', 'd0')}] Using the sign-in of {choice} for this run."
        )
        urls = list(self._signin_urls)
        home.hide_sign_in(on_finished=lambda: self._inspect_download_sources(urls))  # type: ignore[attr-defined]

    # ----- a cookies.txt file instead of a sign-in -----

    def _ask_cookie_file_path(self) -> str:
        """The file picker for "Use a cookies file…" (patched in tests)."""
        start = str(Path.home() / "Downloads") if (Path.home() / "Downloads").is_dir() else str(Path.home())
        selected, _filter = QFileDialog.getOpenFileName(
            self,
            "Choose a cookies file",
            start,
            "Cookies files (*.txt);;All files (*)",
        )
        return str(selected or "")

    def _sign_in_choose_cookie_file(self) -> None:
        worker = getattr(self, "_signin_worker", None)
        if worker is not None and worker.isRunning():
            return
        path = self._ask_cookie_file_path()
        if path:
            self._sign_in_use_cookie_file(path)

    def _sign_in_use_cookie_file(self, path: str) -> None:
        home = self.pages["home"]
        source_url = getattr(self, "_signin_url", "")
        urls = [source_url, *getattr(self, "_signin_urls", [])]
        host = _display_site(source_url)
        try:
            result = self.site_session_store.import_cookie_file(Path(path), [u for u in urls if u])
        except CookieImportError as exc:
            messages = {
                "format": "That file isn't a cookies.txt file.",
                "no_match": f"That file has no cookies for {host}.",
                "expired": f"Every cookie for {host} in that file has expired. Export a fresh one.",
            }
            home.sign_in.show_error(  # type: ignore[attr-defined]
                messages.get(exc.reason, f"{APP_NAME} couldn't read that file.")
            )
            return
        if not hasattr(self, "_signin_tried"):
            self._signin_tried = set()
        self._signin_tried.add(source_url)
        attempt = getattr(self, "_attempt_id", "d0")
        # Never the file's contents: only the site and the counts.
        log = f"[{attempt}] Using a cookies file for {host}"
        if result.ignored_other_sites:
            log += f"; ignored {result.ignored_other_sites} cookies for other sites"
        self._append_message_log(log + ".")
        notice = f"Loaded sign-in for {host} from {Path(path).name}."
        if result.ignored_other_sites:
            count = result.ignored_other_sites
            notice += f" Ignored {count} cookie{'s' if count != 1 else ''} for other sites."
        home.sign_in.show_loaded(notice)  # type: ignore[attr-defined]
        retry_urls = list(getattr(self, "_signin_urls", []))
        picker = self._picker_sign_in_active()
        QTimer.singleShot(
            self.COOKIE_NOTICE_MS,
            lambda: home.hide_sign_in(  # type: ignore[attr-defined]
                on_finished=(
                    self._recheck_picker_player
                    if picker
                    else (lambda: self._inspect_download_sources(retry_urls))
                )
            ) if home.sign_in_active() else None,  # type: ignore[attr-defined]
        )

    COOKIE_NOTICE_MS = 1200

    def clear_sign_ins(self) -> None:
        """Settings > Maintenance > Clear Sign-ins: forget every sign-in now."""
        worker = getattr(self, "_signin_worker", None)
        if worker is not None:
            worker.cancel()
            worker.wait(4000)
            self._signin_worker = None
        if self.pages["home"].sign_in_active():  # type: ignore[attr-defined]
            self._sign_in_cancelled()
        self.site_session_store.sign_out()
        getattr(self, "_signin_tried", set()).clear()
        downloads_running = (
            self.download_worker is not None and self.download_worker.isRunning()
        ) or any(
            worker is not None and worker.isRunning()
            for worker in getattr(self, "_parallel_workers", {}).values()
        )
        self._append_message_log("Sign-ins cleared.")
        preferences = self.pages.get("preferences")
        if preferences is not None:
            preferences.show_sign_ins_cleared(downloads_running)  # type: ignore[attr-defined]

    def _sign_in_cancelled(self) -> None:
        worker = getattr(self, "_signin_worker", None)
        if worker is not None:
            worker.cancel()
        self._signin_worker = None
        if self._picker_sign_in_active():
            # Cancelling a player's sign-in goes back to the picker with every
            # file it offered, and the same one in view.
            self.pages["home"].hide_sign_in(on_finished=self._restore_picker)  # type: ignore[attr-defined]
            return
        self._reset_source_inspection()
        home = self.pages["home"]
        home.hide_sign_in(  # type: ignore[attr-defined]
            on_finished=lambda: (
                self._set_download_controls(True),
                home.end_progress("Ready"),  # type: ignore[attr-defined]
            )
        )

    def cancel_sign_in(self) -> None:
        self._sign_in_cancelled()

    def _accept_inspection_result(self, source_url: str, result: ResolvedSource) -> None:
        home = self.pages["home"]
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
        notes = list(self._inspection_notes)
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
        if notes:
            # Name the chosen video before the next step replaces the message.
            home.finish_progress_notice(" ".join(notes[:1]), display_ms=2600)  # type: ignore[attr-defined]
            ready_delay = 2600
        else:
            home.finish_progress_notice("Host signature confirmed.", display_ms=700)  # type: ignore[attr-defined]
            ready_delay = 450
        QTimer.singleShot(
            ready_delay,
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
        self._inspection_notes = []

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
            audio_format = (
                normalize_audio_format(
                    self.settings.value("downloads/audio_format", DEFAULT_AUDIO_FORMAT)
                )
                if self._pending_download_mode == "audio"
                else ""
            )
            home.begin_download_quality_step(default_quality, audio_format)  # type: ignore[attr-defined]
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

    def _download_location_plans(self) -> list[DownloadLocationPlan]:
        """One plan per queued item, so each can be named and placed separately."""
        destination = self._default_download_destination()
        plans: list[DownloadLocationPlan] = []
        for item in self._pending_queue_items:
            detected = str(item.artist_name or "").strip()
            plans.append(
                DownloadLocationPlan(
                    source_url=str(item.source_url or item.url).strip(),
                    media_mode=self._pending_download_mode,
                    destination_directory=Path(item.destination).expanduser()
                    if item.destination
                    else destination,
                    queue_name=self._pending_queue_name,
                    item_count=1,
                    resolved_title=str(item.title or "").strip(),
                    detected_artist=detected,
                    artist_information_missing=not bool(detected),
                    original_filename=str(item.title or "").strip(),
                    artist_name=str(item.artist_override or item.artist_name or "").strip(),
                    filename=str(item.filename_override or item.title or "").strip(),
                    resolver_profile_id=str(item.resolver_profile_id or "").strip(),
                    resolver_profile_name=str(item.resolver_profile_name or "").strip(),
                )
            )
        return plans

    def _download_quality_selected(self, quality: str, audio_format: str = "") -> None:
        if not self._pending_queue_items:
            return
        # Set only when the quality card offered Audio Format (Ask every time).
        self._pending_audio_format = normalize_audio_format(audio_format) if audio_format else ""
        choices = ["Lowest", "Low", "Medium", "High", "Highest"]
        selected = str(quality).strip()
        if selected not in choices:
            selected = "Highest"
        self._pending_download_quality = selected

        # Location confirmation is a required stage of the normal download
        # pipeline. Transfer one coherent plan into the location state instead
        # of reconstructing destination, artist, and filename independently.
        home = self.pages["home"]
        if len(self._pending_queue_items) > 1:
            home.begin_download_location_step(  # type: ignore[attr-defined]
                self._download_location_plans()
            )
            return
        plan = self._download_location_plan()
        home.begin_download_location_step(plan)  # type: ignore[attr-defined]

    def _download_item_locations_selected(self, plans: list[DownloadLocationPlan]) -> None:
        """Apply one confirmed plan per queued item: its folder, artist and name."""
        items = self._pending_queue_items
        if len(plans) != len(items) or any(
            not isinstance(plan, DownloadLocationPlan) for plan in plans
        ):
            self._post_download_failure(
                "The download queue changed while the location state was open."
            )
            self._cancel_inline_download_setup()
            return
        first_destination: Path | None = None
        for item, plan in zip(items, plans):
            if plan.source_url != str(item.source_url or item.url).strip():
                self._post_download_failure(
                    "The download source changed while the location state was open."
                )
                self._cancel_inline_download_setup()
                return
            destination = self._ensure_download_destination(plan.destination_directory)
            if destination is None:
                return
            first_destination = first_destination or destination
            item.destination = str(destination)
            artist = self._safe_completion_name(plan.artist_name)
            filename = self._safe_completion_name(plan.filename)
            detected_artist = self._safe_completion_name(plan.detected_artist)
            original_filename = self._safe_completion_name(plan.original_filename)
            item.artist_override = (
                artist
                if artist and artist.casefold() != "unknown" and artist != detected_artist
                else ""
            )
            item.filename_override = (
                filename if filename and filename != original_filename else ""
            )
        self._complete_inline_download_setup(first_destination or self._default_download_destination())

    def _download_location_selected(self, plan: object) -> None:
        if not self._pending_queue_items:
            return
        if isinstance(plan, list):
            self._download_item_locations_selected(plan)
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
        overrides = getattr(self, "_preview_overrides", {})
        if overrides:
            for item in items:
                level = overrides.get(item.source_url) or overrides.get(item.url)
                if level and level != quality:
                    item.quality = level
            self._preview_overrides = {}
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
            audio_format=getattr(self, "_pending_audio_format", "") if mode == "audio" else "",
        )
        self._pending_audio_format = ""
        self._set_download_controls(False)
        home = self.pages["home"]
        if self._parallel_limit() > 1 and self.queue_run.total > 1:
            self._start_parallel_run()
            return
        first = self.queue_run.current
        home.begin_progress(
            "Recording" if first is not None and first.is_live else "Preparing ritual",
            live=bool(first is not None and first.is_live),
        )  # type: ignore[attr-defined]
        self._start_next_queue_item()

    def _cancel_inline_download_setup(self) -> None:
        self._preview_overrides = {}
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
            quality=item.quality or run.quality,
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
                quality=item.quality or run.quality,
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

    # ----- simultaneous queue downloads (1 to 3 at once) ----------------------

    def _parallel_limit(self) -> int:
        try:
            value = int(self.settings.value("downloads/parallel_count", 1))
        except (TypeError, ValueError):
            value = 1
        return max(1, min(MAX_PARALLEL, value))

    def _start_parallel_run(self) -> None:
        run = self.queue_run
        if run is None:
            return
        if not self._own("parallel-queue", DOWNLOAD_SET):
            self._post_download_failure("Another task is using what this one needs (Stricter Task Coordination is on). Try again when it finishes.")
            return
        self._parallel_plan = ParallelPlan(run.items, self._parallel_limit())
        self._parallel_workers = {}
        self._parallel_requests = {}
        self._parallel_progress = {}
        self._parallel_stops = {}
        self._append_message_log(
            f"[{getattr(self, '_attempt_id', 'd0')}] Starting {run.total} downloads, "
            f"up to {self._parallel_plan.limit} at a time."
        )
        self.pages["home"].show_parallel_downloads(  # type: ignore[attr-defined]
            self._parallel_heading(), []
        )
        self._schedule_parallel()

    def _parallel_heading(self) -> str:
        run = self.queue_run
        if run is None:
            return "Downloading"
        done = sum(run.counts.values())
        sending = self._outbox_summary() if hasattr(self, "_outbox_summary") else ""
        suffix = f" \u00b7 {sending}" if sending else ""
        return f"Downloading \u00b7 {done} of {run.total} done{suffix}"

    def _schedule_parallel(self) -> None:
        run, plan = self.queue_run, self._parallel_plan
        if run is None or plan is None:
            return
        if not run.cancel_requested:
            while True:
                index = plan.pick_next()
                if index is None:
                    break
                self._start_parallel_item(index)
        if not plan.running and (run.cancel_requested or plan.is_idle()):
            self._finish_queue()
            return
        self._refresh_parallel_card()

    def _start_parallel_item(self, index: int) -> bool:
        run, plan = self.queue_run, self._parallel_plan
        if run is None or plan is None:
            return False
        item = run.items[index]
        home = self.pages["home"]
        destination = run.destination_for(item)
        try:
            destination.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            message = f"{APP_NAME} could not create the download folder: {exc}"
            self._parallel_fail_before_start(index, message, DownloadFailureKind.FILESYSTEM)
            return False
        try:
            request = self._download_request_from_item(
                item,
                mode=run.media_mode,
                quality=item.quality or run.quality,
                destination=destination,
                source_type=self._queue_item_source_type(item),
                queue_name=run.name,
                queue_index=index + 1,
                queue_total=run.total,
            )
        except PlanningError as exc:
            self._parallel_fail_before_start(index, str(exc), DownloadFailureKind.MEDIA)
            return False
        request = replace(
            request,
            partial_key=partial_key(run.name, index, item, run.media_mode, item.quality or run.quality),
        )
        request = self._configured_download_request(request)
        worker = DownloadWorker(
            self.profile_store, request, self, session_store=self.site_session_store
        )
        worker.progress_changed.connect(
            lambda update, i=index: self._parallel_progress_changed(i, update)
        )
        worker.status_changed.connect(
            lambda status, i=index: self._parallel_status_changed(i, status)
        )
        worker.finished_result.connect(
            lambda result, i=index: self._parallel_item_finished(i, result)
        )
        worker.finished.connect(worker.deleteLater)
        item.set_status("downloading")
        plan.mark_started(index)
        self._parallel_workers[index] = worker
        self._parallel_requests[index] = request
        home.set_queue_item_status(index, "Downloading")  # type: ignore[attr-defined]
        worker.start()
        return True

    def _parallel_fail_before_start(
        self, index: int, message: str, kind: DownloadFailureKind
    ) -> None:
        run = self.queue_run
        if run is None:
            return
        item = run.items[index]
        item.set_status("failed")
        item.error = message
        run.counts["failed"] += 1
        self.pages["home"].set_queue_item_status(index, "Failed")  # type: ignore[attr-defined]
        self._append_message_log(message)
        self._record_queue_failure_before_worker(
            item, run, index, run.destination_for(item), message, kind
        )

    def _parallel_progress_changed(self, index: int, update) -> None:
        self._parallel_progress[index] = update
        self._refresh_parallel_card()

    def _parallel_status_changed(self, index: int, status: str) -> None:
        self._refresh_parallel_card()

    def _refresh_parallel_card(self) -> None:
        timer = getattr(self, "_parallel_card_timer", None)
        if timer is None:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(200)
            timer.timeout.connect(self._paint_parallel_card)
            self._parallel_card_timer = timer
        if not timer.isActive():
            timer.start()

    def _paint_parallel_card(self) -> None:
        run, plan = self.queue_run, self._parallel_plan
        if run is None or plan is None:
            return
        rows = []
        for index in sorted(plan.running):
            item = run.items[index]
            update = self._parallel_progress.get(index)
            stopping = index in self._parallel_stops or run.cancel_requested
            percent = getattr(update, "percent", None)
            parts: list[str] = []
            if stopping:
                parts.append("Stopping")
            elif update is not None:
                stage = str(getattr(update, "stage", "") or "")
                if percent is None and stage:
                    parts.append(stage)
                if percent is not None:
                    parts.append(f"{max(0.0, min(100.0, float(percent))):.0f}%")
                speed = getattr(update, "speed_bytes", None)
                if speed:
                    parts.append(f"{float(speed) / 1048576:.1f} MB/s")
                eta = getattr(update, "eta_seconds", None)
                if eta is not None:
                    minutes, seconds = divmod(max(0, int(eta)), 60)
                    parts.append(f"{minutes}:{seconds:02d} left")
            else:
                parts.append("Preparing")
            rows.append(
                {
                    "key": index,
                    "title": item.title or item.url,
                    "percent": percent,
                    "detail": "  \u2022  ".join(parts),
                    "cancellable": not stopping and not item.is_live,
                }
            )
        if hasattr(self, "_send_rows"):
            rows.extend(self._send_rows())  # sends share the queue's rows
        self.pages["home"].update_parallel_downloads(  # type: ignore[attr-defined]
            self._parallel_heading(), rows
        )

    def _parallel_row_action(self, index: int, action: str) -> None:
        if index < 0:
            self._send_row_action(index, action)  # a send, not a download
            return
        worker = self._parallel_workers.get(index)
        run = self.queue_run
        if worker is None or run is None or index in self._parallel_stops:
            return
        keep = action == "return"
        self._parallel_stops[index] = "return" if keep else "remove"
        self._append_message_log(
            f"[{getattr(self, '_attempt_id', 'd0')}] "
            f"{'Returning' if keep else 'Removing'} \"{run.items[index].title}\" "
            f"{'to the queue' if keep else 'from the queue'}."
        )
        worker.cancel(keep_partial=keep)
        self._refresh_parallel_card()

    def _parallel_cancel_all(self) -> None:
        run = self.queue_run
        if run is None or self._parallel_plan is None:
            return
        run.cancel_requested = True
        self._cancel_unstarted_queue_items()
        for index, worker in list(self._parallel_workers.items()):
            self._parallel_stops[index] = "remove"
            worker.cancel(keep_partial=False)
        self._schedule_parallel()

    def _parallel_item_finished(self, index: int, result: DownloadResult) -> None:
        run, plan = self.queue_run, self._parallel_plan
        if run is None or plan is None:
            return
        self._parallel_workers.pop(index, None)
        request = self._parallel_requests.pop(index, None)
        self._parallel_progress.pop(index, None)
        stop = self._parallel_stops.pop(index, "")
        plan.mark_finished(index)
        item = run.items[index]
        home = self.pages["home"]
        result = self._validated_download_result(result)
        self._log_download_note(result)

        if result.cancelled and stop == "return" and not run.cancel_requested:
            item.set_status("waiting")
            plan.return_to_queue(index)
            home.set_queue_item_status(index, "Waiting")  # type: ignore[attr-defined]
            self._schedule_parallel()
            return

        if request is not None:
            history_file = self.paths.history / "download-history.json"
            try:
                if self._history_enabled():
                    if result.cancelled:
                        append_history_record(history_file, "cancelled", cancelled_history_record(request, result))
                    elif result.success:
                        append_history_record(history_file, "completed", history_record(request, result))
                    else:
                        append_history_record(history_file, "failed", failed_history_record(request, result))
            except Exception as exc:  # a history failure must never stall the queue
                self._append_message_log(f"Download history could not be saved: {exc}")

        if result.cancelled:
            item.error = result.error
            status, label = "cancelled", "Cancelled"
        elif result.success:
            item.output_path = result.output_path
            self._note_download_success(result.output_path or "")
            status, label = "completed", "Completed"
        else:
            item.error = result.error or "The selected URL could not be downloaded."
            status, label = "failed", "Failed"
            self._append_message_log(
                failure_line(
                    getattr(self, "_attempt_id", "d0"),
                    str(result.failure_kind or ""),
                    tuple(result.checked_profiles or ()),
                    item.error,
                )
            )
            if looks_throttled(item.error):
                host = source_host(item)
                plan.throttle(host)
                self._append_message_log(
                    f"[{getattr(self, '_attempt_id', 'd0')}] {host or 'The site'} is limiting "
                    "requests; it now runs one at a time for the rest of this queue."
                )
        item.set_status(status)
        run.counts[status] += 1
        home.set_queue_item_status(  # type: ignore[attr-defined]
            index, label, (result.title or item.title) if status == "completed" else ""
        )
        self._schedule_parallel()

    def _configured_download_request(self, request: DownloadRequest) -> DownloadRequest:
        level = str(self.settings.value("downloads/acceleration_level", DEFAULT_ACCELERATION_LEVEL))
        connections = acceleration_connections(level)
        enabled = connections > 1
        # The quality card's Audio Format applies to its own queue only;
        # everything else uses the setting.
        run = getattr(self, "queue_run", None)
        audio_format = str(getattr(run, "audio_format", "") or "") if run is not None else ""
        if not audio_format:
            audio_format = normalize_audio_format(
                self.settings.value("downloads/audio_format", DEFAULT_AUDIO_FORMAT)
            )
        return replace(
            request,
            acceleration_enabled=enabled,
            acceleration_connections=connections if enabled else 1,
            audio_format=normalize_audio_format(audio_format),
        )

    def _log_download_note(self, result: DownloadResult) -> None:
        note = str(getattr(result, "note", "") or "").strip()
        if note:
            self._append_message_log(f"[{getattr(self, '_attempt_id', 'd0')}] {note}")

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
        owner = f"download-{id(worker)}"
        if not self._own(owner, DOWNLOAD_SET):
            worker.deleteLater()
            self._post_download_failure("Another task is using what this one needs (Stricter Task Coordination is on). Try again when it finishes.")
            return
        worker.finished.connect(lambda owner=owner: self._disown(owner))
        self.download_worker = worker
        worker.start()

    def cancel_download(self) -> None:
        if self._parallel_plan is not None:
            self._parallel_cancel_all()
            return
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
        self._log_download_note(result)
        history_file = self.paths.history / "download-history.json"
        try:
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
        except Exception as exc:  # a history failure must never leave Home locked
            self._append_message_log(f"Download history could not be saved: {exc}")

        if self.queue_run is not None:
            self._queue_item_finished(result)
            return

        self._set_download_controls(True)
        home = self.pages["home"]
        if not result.success:
            home.invalidate_prepared_queue()  # type: ignore[attr-defined]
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
            self._note_download_success(output)
            self._remember_completion([output])
            self._show_download_complete_actions(output)
            return
        error_message = result.error or "The selected URL could not be downloaded."
        self._append_message_log(
            failure_line(
                getattr(self, "_attempt_id", "d0"),
                str(result.failure_kind or ""),
                tuple(result.checked_profiles or ()),
                error_message,
            )
        )
        home.end_progress("Download failed")  # type: ignore[attr-defined]
        self.pages["preferences"].refresh_history()  # type: ignore[attr-defined]
        QMessageBox.critical(
            self,
            "Download Failed",
            f"{error_message}\n\nDetails are in the message log:\n{self.message_log_file}",
        )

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
            self._note_download_success(result.output_path or "")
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
            self._append_message_log(
                failure_line(
                    getattr(self, "_attempt_id", "d0"),
                    str(result.failure_kind or ""),
                    tuple(result.checked_profiles or ()),
                    item.error,
                )
            )

        run.advance()
        if run.cancel_requested:
            self._cancel_unstarted_queue_items()
            self._finish_queue()
        else:
            QTimer.singleShot(0, self._start_next_queue_item)

    def _clear_cache_confirmed(self) -> None:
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

    def _cancel_unstarted_queue_items(self) -> None:
        run = self.queue_run
        if run is None:
            return
        history_file = self.paths.history / "download-history.json"
        home = self.pages["home"]
        keep_history = self._history_enabled()
        records: list[dict] = []
        # GB-025: items that never start are not planned; the queue is updated
        # in full first, and the history is written once, off the GUI thread,
        # so a failed write cannot leave the queue half-cancelled.
        for index, item in run.cancel_remaining():
            home.set_queue_item_status(index, "Cancelled")  # type: ignore[attr-defined]
            if not keep_history:
                continue
            request = self._queue_request_without_plan(item, run, index, run.destination_for(item))
            records.append(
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
        if records:
            def write() -> None:
                try:
                    append_history_records(history_file, "cancelled", records)
                except (OSError, ValueError):
                    pass  # the queue state is already correct; only the history entry is missing

            threading.Thread(target=write, name="history-cancelled", daemon=True).start()

    def _finish_queue(self) -> None:
        run = self.queue_run
        if run is None:
            return
        if self._parallel_plan is not None:
            self._parallel_plan = None
            self._disown("parallel-queue")
            self._parallel_workers.clear()
            self._parallel_requests.clear()
            self._parallel_progress.clear()
            self._parallel_stops.clear()
            home = self.pages["home"]
            if home.parallel_active():  # type: ignore[attr-defined]
                home.hide_parallel_downloads(on_finished=self._finish_queue)  # type: ignore[attr-defined]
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
        else:
            # Old targets, headers and cookies must not be reused on a retry.
            home.invalidate_prepared_queue()  # type: ignore[attr-defined]
            # Only what did not finish stays queued, visibly, so a retry never
            # repeats finished downloads or adds items the user cannot see.
            home.keep_unfinished_sources(  # type: ignore[attr-defined]
                [
                    (item.source_url or item.url, item.status)
                    for item in run.items
                    if item.status != "completed"
                ]
            )

        self.refresh_recent_menu()
        self.pages["preferences"].refresh_history()  # type: ignore[attr-defined]

        if total == 1:
            item = run.items[0]
            if counts["completed"]:
                output = item.output_path or str(run.destination_for(item))
                self._remember_completion([output])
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

        # A finished queue uses the same function-bar completion card as a
        # single download; no dialog.
        parts = [f"{counts['completed']} completed"]
        if counts["failed"]:
            parts.append(f"{counts['failed']} failed")
        if counts["cancelled"]:
            parts.append(f"{counts['cancelled']} cancelled")
        finished = [
            Path(item.output_path or run.destination_for(item))
            for item in run.items
            if item.status == "completed"
        ]
        finished = [path for path in finished if path.exists()]
        if finished:
            self._remember_completion([str(p) for p in finished])
            all_done = counts["completed"] == total
            self._show_download_complete_actions(
                str(finished[0]),
                heading="Downloads complete" if all_done else "Queue finished",
                detail=f"{total} downloads" if all_done else ", ".join(parts),
            )
        else:
            home.finish_progress_notice(  # type: ignore[attr-defined]
                "Queue finished: " + ", ".join(parts) + "."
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

    def _create_diagnostics_bundle(self) -> None:
        from .app_health import create_diagnostics_bundle

        try:
            target = create_diagnostics_bundle(self.paths)
        except Exception as exc:
            QMessageBox.warning(self, "Diagnostics Bundle", f"The bundle could not be created: {exc}")
            return
        self._append_message_log(f"Diagnostics bundle saved to {target}")
        answer = QMessageBox.question(
            self,
            "Diagnostics Bundle",
            f"Saved to:\n{target}\n\nShow it in its folder?",
        )
        if answer == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(target).parent)))

    def handle_history_action(self, action: str) -> None:
        if action == "diagnostics":
            self._create_diagnostics_bundle()
            return
        if action == "update_tools":
            self._begin_profile_update_check()
            return
        if action.startswith("install_tool:"):
            self._install_single_tool(action.partition(":")[2])
            return
        if action == "clear_sign_ins":
            self.clear_sign_ins()
            return
        if action == "clear_cache":
            if self._operation_active() or not self._own("clear-cache", CACHE_CLEAR_SET):
                QMessageBox.information(
                    self,
                    "Temporary Files & Cache",
                    "Temporary data cannot be cleared while a download, inspection, or Preview operation is active.",
                )
                return
            try:
                self._clear_cache_confirmed()
            finally:
                self._disown("clear-cache")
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
