from __future__ import annotations

import json
import shutil
from pathlib import Path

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

    def remove_after_send(self) -> bool:
        return str(self.settings.value(REMOVE_KEY, False)).lower() in {"1", "true", "yes"}  # type: ignore[attr-defined]

    def _transfer_available(self) -> bool:
        home = self.pages["home"]  # type: ignore[attr-defined]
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
        self.pages["home"].transfer_panel.set_recent(self._recent_downloads)  # type: ignore[attr-defined]
        rule = self.after_download_rule()
        if rule and self._transfer_available():
            self._send_outputs([Path(output_path)], rule, self.remove_after_send())

    def _remember_completion(self, paths: list[str]) -> None:
        self._completion_paths = [p for p in paths if p]

    # -- sending -----------------------------------------------------------
    def _send_outputs(self, paths: list[Path], target: dict, remove: bool) -> None:
        paths = [p for p in paths if p.exists()]
        if not paths:
            return
        transfer = self.transfer  # type: ignore[attr-defined]
        servers = self.servers  # type: ignore[attr-defined]
        panel = self.pages["home"].transfer_panel  # type: ignore[attr-defined]
        name = str(target.get("name") or "the other device")

        def done(ok: bool, arrived: list[Path]) -> None:
            if ok and remove:
                self._remove_local(arrived or paths)
            self._append_message_log(  # type: ignore[attr-defined]
                f"Send after download to {name}: {'done' if ok else 'not completed'}"
                + (" (local copy removed)." if ok and remove else ".")
            )

        if target["kind"] == "device":
            def found(peer) -> None:
                if peer is None:
                    panel.set_status(f"{name} was not found on the network, so the files stayed here.")
                    return
                transfer.send(peer, paths, done)

            transfer.find_peer(str(target["id"]), found)
            return
        site = next((s for s in servers.sites.list() if s.id == target["id"]), None)
        if site is None:
            panel.set_status("That server is no longer saved, so the files stayed here.")
            return
        password = servers.credentials_for(site)
        if password is None:
            from . import server_dialogs

            dialog = server_dialogs.PasswordDialog(site, "", servers.vault_available(), self)  # type: ignore[arg-type]
            if not dialog.exec():
                return
            password = dialog.password.text()
            servers.remember_for_run(site.id, password)
            if dialog.remember.isChecked():
                from .servers.sites import PasswordVault

                PasswordVault.store(site.id, password)
        servers.upload_background(site, password, paths, str(target.get("dir") or ""), done)
        panel.set_status(f"Sending to {name}...")

    @staticmethod
    def _remove_local(paths: list[Path]) -> None:
        for path in paths:
            try:
                if path.is_dir():
                    shutil.rmtree(path)
                elif path.exists():
                    path.unlink()
            except OSError:
                pass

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
