from __future__ import annotations

import json
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QAction, QCursor
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
)

RULE_KEY = "transfer/after_download"
REMOVE_KEY = "transfer/remove_after_send"


@dataclass
class SendJob:
    """One thing waiting to be sent, shown in the same rows as the downloads."""

    key: int  # negative, so it can never clash with a download's queue index
    paths: list[Path]
    target: dict
    remove: bool
    state: str = "waiting"  # waiting | sending
    attempt: int = 0
    done: int = 0
    total: int = 0
    marked: list[Path] = field(default_factory=list)
    # What each file looked like when this attempt started: (size, mtime_ns, file id).
    snapshot: dict[str, tuple[int, int, int]] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return str(self.target.get("name") or "the other device")

    @property
    def title(self) -> str:
        first = self.paths[0].name if self.paths else "files"
        extra = len(self.paths) - 1
        return f"Sending {first}" + (f" and {extra} more" if extra > 0 else "") + f" to {self.name}"


class SendAfterDownloadMixin:
    """Sends finished downloads to a nearby device or a saved server.

    Nothing leaves this computer unless a place was chosen: either an
    "after every download" rule (off by default) or the Send to... button.
    """

    _recent_downloads: list[str]

    # -- settings ----------------------------------------------------------
    def after_download_rule(self) -> dict:
        try:
            rule = json.loads(str(self.settings.value(RULE_KEY, "") or "null"))  # type: ignore[attr-defined]
        except ValueError:
            return {}
        return rule if isinstance(rule, dict) and rule.get("kind") in {"device", "site"} else {}

    def set_after_download_rule(self, rule: dict | None) -> None:
        self.settings.setValue(RULE_KEY, json.dumps(rule) if rule else "")  # type: ignore[attr-defined]
        self._refresh_after_label()

    def _refresh_after_label(self) -> None:
        """Keep the location step's after-download button in step with the rule."""
        home = self.pages.get("home")  # type: ignore[attr-defined]
        if home is None:
            return
        if not self._transfer_available():
            home.set_after_download_text(None)
            return
        rule = self.after_download_rule()
        name = str(rule.get("name") or "") if rule else ""
        home.set_after_download_text(f"After: send to {name}" if name else "After: keep here")

    def _choose_after_download(self) -> None:
        """The After button in the location step: pick where finished downloads go."""
        self.transfer.start_discovery()  # type: ignore[attr-defined]
        menu = QMenu(self)  # type: ignore[arg-type]
        current = self.after_download_rule()
        keep = QAction("Keep on this computer", menu)
        keep.setCheckable(True)
        keep.setChecked(not current)
        keep.triggered.connect(lambda _c=False: self.set_after_download_rule(None))
        menu.addAction(keep)
        for label, target in self._places_for_sending():
            action = QAction(f"Send to {label}", menu)
            action.setCheckable(True)
            action.setChecked(bool(current) and current.get("id") == target["id"])
            action.triggered.connect(lambda _c=False, t=target: self.set_after_download_rule(t))
            menu.addAction(action)
        menu.addSeparator()
        remove = QAction("Remove my copy once it has arrived", menu)
        remove.setCheckable(True)
        remove.setChecked(self.remove_after_send())
        remove.triggered.connect(lambda checked=False: self.settings.setValue(REMOVE_KEY, bool(checked)))  # type: ignore[attr-defined]
        menu.addAction(remove)
        button = self.pages["home"].folder_picker.after_button  # type: ignore[attr-defined]
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def remove_after_send(self) -> bool:
        return str(self.settings.value(REMOVE_KEY, False)).lower() in {"1", "true", "yes"}  # type: ignore[attr-defined]

    def _transfer_available(self) -> bool:
        home = self.pages["home"]  # type: ignore[attr-defined]
        if getattr(self, "transfer", None) is None or getattr(self, "servers", None) is None:
            return False  # its packages are not installed
        return bool(home._mode_available("transfer"))

    # -- hooks used by the download flow -----------------------------------
    def _note_download_success(self, output_path: str) -> None:
        if not output_path:
            return
        if not hasattr(self, "_recent_downloads"):
            self._recent_downloads = []
        if output_path not in self._recent_downloads:
            self._recent_downloads.append(output_path)
            del self._recent_downloads[:-100]
        self.pages["home"].transfer_panel.set_recent(self._recent_downloads, getattr(self, "_sent_marks", {}))  # type: ignore[attr-defined]
        rule = self.after_download_rule()
        # Only a finished single file is ever sent (and so possibly removed): a
        # folder that stood in for a missing output path never is.
        if rule and self._transfer_available() and Path(output_path).is_file():
            self._send_outputs([Path(output_path)], rule, self.remove_after_send())

    def _remember_completion(self, paths: list[str]) -> None:
        self._completion_paths = [p for p in paths if p and Path(p).is_file()]

    # -- sending: one queue, shared with the download rows ----------------------
    def _outbox(self) -> list[SendJob]:
        if not hasattr(self, "_outbox_jobs"):
            self._outbox_jobs: list[SendJob] = []
            self._outbox_next_key = 0
            self._sent_marks: dict[str, str] = {}
        return self._outbox_jobs

    def _send_outputs(self, paths: list[Path], target: dict, remove: bool) -> None:
        paths = [p for p in paths if p.exists()]
        if not paths:
            return
        jobs = self._outbox()
        self._outbox_next_key -= 1
        jobs.append(SendJob(self._outbox_next_key, paths, target, remove))
        self._outbox_changed()
        self._pump_outbox()

    def _outbox_changed(self) -> None:
        refresh = getattr(self, "_refresh_parallel_card", None)
        if refresh is not None:
            refresh()

    def _panel(self):
        return self.pages["home"].transfer_panel  # type: ignore[attr-defined]

    def _pump_outbox(self) -> None:
        jobs = self._outbox()
        if any(job.state == "sending" for job in jobs):
            return
        job = next((j for j in jobs if j.state == "waiting"), None)
        if job is None:
            return
        job.state = "sending"
        job.attempt += 1
        job.done = job.total = 0
        self._outbox_changed()
        self._start_job(job)

    def _finish_job(self, job: SendJob, attempt: int, ok: bool, arrived: list[Path],
                    remote_sizes: dict[str, int | None] | None = None) -> None:
        """One attempt reported back.

        ``arrived`` is item-level evidence: only the files the other side confirmed.
        A local copy is removed only when the whole job succeeded, the file is in
        ``arrived``, it has not changed since the attempt started and, for a server,
        the server reports the same size for its copy (see ``_remove_local``).
        """
        jobs = self._outbox()
        if job not in jobs or job.state != "sending" or job.attempt != attempt:
            self._pump_outbox()  # a stopped attempt reports back late
            return
        jobs.remove(job)
        done_paths = [Path(p) for p in (arrived or [])]
        note = ""
        if ok:
            for path in done_paths:
                self._sent_marks[str(path)] = job.name
            self._panel().set_recent(self._recent_downloads, self._sent_marks)
            if job.remove:
                results = self._remove_local(
                    done_paths, job.snapshot,
                    (remote_sizes or {}) if job.target.get("kind") == "site" else None,
                )
                note = self._cleanup_note(results, len(job.paths))
        self._append_message_log(  # type: ignore[attr-defined]
            f"Send after download to {job.name}: {'done' if ok else 'not completed'}" + (note or ".")
        )
        self._outbox_changed()
        self._pump_outbox()

    @staticmethod
    def _cleanup_note(results: list[tuple[Path, str]], expected: int) -> str:
        removed = [p for p, status in results if status == "removed"]
        kept = [(p, status) for p, status in results if status != "removed"]
        missing = max(0, expected - len(results))
        if not kept and not missing:
            return " (local copy removed)." if len(removed) == 1 else f" ({len(removed)} local copies removed)."
        reasons = {
            "gone": "it was no longer there",
            "changed": "it changed after sending",
            "not a file": "it is not a single file",
            "size differs": "the server reports a different size",
            "size unknown": "the server could not report its size",
            "not confirmed": "the other side did not confirm it",
            "failed": "it could not be removed",
        }
        parts = [f"{p.name} ({reasons.get(status, status)})" for p, status in kept]
        if missing:
            parts.append(f"{missing} more not confirmed")
        removed_text = f"{len(removed)} local cop{'y' if len(removed) == 1 else 'ies'} removed, " if removed else ""
        return f". {removed_text}local copy kept for: " + "; ".join(parts) + "."

    def _fail_job(self, job: SendJob, message: str) -> None:
        jobs = self._outbox()
        if job in jobs:
            jobs.remove(job)
        self._panel().set_status(message)
        self._outbox_changed()
        self._pump_outbox()

    def _start_job(self, job: SendJob) -> None:
        transfer = self.transfer  # type: ignore[attr-defined]
        servers = self.servers  # type: ignore[attr-defined]
        panel = self._panel()
        target, paths, attempt = job.target, job.paths, job.attempt

        job.snapshot = {str(p): snap for p in paths if (snap := self._file_snapshot(p)) is not None}

        def done(ok: bool, arrived: list[Path], remote_sizes: dict[str, int | None] | None = None) -> None:
            self._finish_job(job, attempt, ok, arrived, remote_sizes)

        if target["kind"] == "device":
            def found(peer) -> None:
                if job.state != "sending" or job.attempt != attempt:
                    return
                if peer is None:
                    self._fail_job(job, f"{job.name} was not found on the network, so the files stayed here.")
                    return
                transfer.send(peer, paths, done)

            transfer.find_peer(str(target["id"]), found)
            return
        site = next((s for s in servers.sites.list() if s.id == target["id"]), None)
        if site is None:
            self._fail_job(job, "That server is no longer saved, so the files stayed here.")
            return
        password = servers.credentials_for(site)
        if password is None:
            from . import server_dialogs

            dialog = server_dialogs.PasswordDialog(site, "", servers.vault_available(), self)  # type: ignore[arg-type]
            if not dialog.exec():
                self._fail_job(job, f"Sending to {job.name} was cancelled.")
                return
            password = dialog.password.text()
            servers.remember_for_run(site.id, password)
            if dialog.remember.isChecked():
                from .servers.sites import PasswordVault

                PasswordVault.store(site.id, password)
        servers.upload_background(site, password, paths, str(target.get("dir") or ""), done)
        panel.set_status(f"Sending to {job.name}...")

    def _sending_job(self) -> SendJob | None:
        return next((j for j in self._outbox() if j.state == "sending"), None)

    def _send_progress(self, done: int, total: int) -> None:
        job = self._sending_job()
        if job is not None:
            job.done, job.total = done, total
            self._outbox_changed()

    def _send_rows(self) -> list[dict]:
        """Rows for the function bar's progress card, one per job in the shared queue."""
        jobs = self._outbox()
        waiting = [j for j in jobs if j.state == "waiting"]
        rows = []
        for job in jobs:
            if job.state != "sending":
                continue
            percent = (100.0 * job.done / job.total) if job.total else None
            rows.append({
                "key": job.key,
                "kind": "send",
                "title": job.title,
                "percent": percent,
                "detail": "Sending" + (f"  \u2022  {len(waiting)} waiting" if waiting else ""),
                "can_return": bool(waiting),
                "cancellable": True,
            })
        return rows

    def _outbox_summary(self) -> str:
        count = len(self._outbox())
        return f"{count} sending" if count else ""

    def _send_row_action(self, key: int, action: str) -> None:
        jobs = self._outbox()
        job = next((j for j in jobs if j.key == key), None)
        if job is None:
            return
        was_sending = job.state == "sending"
        if action == "return" and any(j is not job and j.state == "waiting" for j in jobs):
            job.state = "waiting"
            jobs.remove(job)
            jobs.append(job)  # to the back of the line
        else:
            jobs.remove(job)
        if was_sending:
            self._stop_backends()
        self._outbox_changed()
        if not was_sending:
            return
        # The stopped attempt reports back on its own and starts the next job.
        if not any(j.state == "sending" for j in jobs):
            QTimer.singleShot(0, self._pump_outbox)

    def _stop_backends(self) -> None:
        self.transfer.cancel_send()  # type: ignore[attr-defined]
        self.servers.cancel_background()  # type: ignore[attr-defined]

    def _cancel_active_send(self) -> None:
        job = self._sending_job()
        if job is not None:
            self._send_row_action(job.key, "remove")

    @staticmethod
    def _file_snapshot(path: Path) -> tuple[int, int, int] | None:
        """Size, modification time and file id of a regular file, or None."""
        try:
            info = os.stat(path, follow_symlinks=False)
        except OSError:
            return None
        if not stat.S_ISREG(info.st_mode):
            return None
        return (int(info.st_size), int(info.st_mtime_ns), int(getattr(info, "st_ino", 0) or 0))

    @classmethod
    def _remove_local(cls, paths: list[Path], snapshot: dict[str, tuple[int, int, int]],
                      remote_sizes: dict[str, int | None] | None) -> list[tuple[Path, str]]:
        """Remove sent files only; never a folder. Returns (path, outcome) per file.

        Outcomes: removed, gone, not a file, changed, size differs, size unknown,
        not confirmed, failed. ``remote_sizes`` is None for nearby sends, whose
        receiver confirms each file itself; for a server every file needs a size.
        """
        results: list[tuple[Path, str]] = []
        for path in paths:
            before = snapshot.get(str(path))
            if before is None:
                results.append((path, "not confirmed"))
                continue
            try:
                exists = os.path.lexists(path)
            except OSError:
                exists = False
            if not exists:
                results.append((path, "gone"))
                continue
            now = cls._file_snapshot(path)
            if now is None:
                results.append((path, "not a file"))
                continue
            if now != before:
                results.append((path, "changed"))
                continue
            if remote_sizes is not None:
                reported = remote_sizes.get(str(path))
                if reported is None:
                    results.append((path, "size unknown"))
                    continue
                if int(reported) != before[0]:
                    results.append((path, "size differs"))
                    continue
            try:
                path.unlink()
            except OSError:
                results.append((path, "failed"))
                continue
            results.append((path, "removed"))
        return results

    # -- choosing a place ----------------------------------------------------
    def _places_for_sending(self) -> list[tuple[str, dict]]:
        transfer = self.transfer  # type: ignore[attr-defined]
        servers = self.servers  # type: ignore[attr-defined]
        places: list[tuple[str, dict]] = []
        seen = set()
        for peer in transfer.devices():
            seen.add(peer.fingerprint)
            places.append((f"{peer.alias} (nearby)", {"kind": "device", "id": peer.fingerprint, "name": peer.alias}))
        for fingerprint, alias in transfer.trusted().items():
            if fingerprint not in seen:
                places.append((f"{alias or 'Trusted device'} (nearby, if found)",
                               {"kind": "device", "id": fingerprint, "name": alias or "the device"}))
        for site in servers.sites.list():
            places.append((f"{site.name} ({site.protocol})", {"kind": "site", "id": site.id, "name": site.name}))
        return places

    def _choose_send_target(self, paths: list[Path]) -> None:
        """The Send to... button on the completion card."""
        self.transfer.start_discovery()  # type: ignore[attr-defined]
        menu = QMenu(self)  # type: ignore[arg-type]
        places = self._places_for_sending()
        if not places:
            menu.addAction("No devices or servers yet. Open Transfer to add one.").setEnabled(False)
        remove = QAction("Remove my copy once it has arrived", menu)
        remove.setCheckable(True)
        remove.setChecked(self.remove_after_send())
        for label, target in places:
            menu.addAction(label).triggered.connect(
                lambda _c=False, t=target: self._send_outputs(paths, t, remove.isChecked())
            )
        if places:
            menu.addSeparator()
            menu.addAction(remove)
        menu.exec(QCursor.pos())

    def _edit_after_download(self) -> None:
        """Settings for sending automatically after each download (off by default)."""
        self.transfer.start_discovery()  # type: ignore[attr-defined]
        dialog = QDialog(self)  # type: ignore[arg-type]
        dialog.setWindowTitle("After each download")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("When a download finishes, send it to:", dialog))
        combo = QComboBox(dialog)
        combo.addItem("Nowhere (keep it on this computer)", None)
        current = self.after_download_rule()
        for label, target in self._places_for_sending():
            combo.addItem(label, target)
            if current and current.get("id") == target["id"]:
                combo.setCurrentIndex(combo.count() - 1)
        layout.addWidget(combo)
        remove = QCheckBox("Remove my copy once it has arrived", dialog)
        remove.setChecked(self.remove_after_send())
        layout.addWidget(remove)
        layout.addWidget(QLabel(
            "Your copy is only removed after the other side has received every file. "
            "If anything fails, the file stays where it is. The other device still has to accept "
            "(or trust this device) when sending to a nearby device.", dialog))
        for widget in dialog.findChildren(QLabel):
            widget.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dialog)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec():
            self.set_after_download_rule(combo.currentData())
            self.settings.setValue(REMOVE_KEY, remove.isChecked())  # type: ignore[attr-defined]
            panel = self.pages["home"].transfer_panel  # type: ignore[attr-defined]
            panel.set_status("Finished downloads will be sent automatically." if combo.currentData() else
                             "Finished downloads stay on this computer.")

    def _edit_trusted_devices(self) -> None:
        transfer = self.transfer  # type: ignore[attr-defined]
        dialog = QDialog(self)  # type: ignore[arg-type]
        dialog.setWindowTitle("Trusted devices")
        layout = QVBoxLayout(dialog)
        devices = transfer.trusted()
        if not devices:
            layout.addWidget(QLabel("No device is trusted. Devices you choose to always trust appear here.", dialog))
        for fingerprint, alias in devices.items():
            row = QPushButton(f"Stop trusting {alias or fingerprint[:12]}", dialog)

            def forget(_c=False, fp=fingerprint, button=row) -> None:
                transfer.forget_device(fp)
                button.setEnabled(False)
                button.setText("Removed")

            row.clicked.connect(forget)
            layout.addWidget(row)
        close = QPushButton("Close", dialog)
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()
