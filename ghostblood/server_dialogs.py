from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .servers.base import ChangedIdentity, UnknownIdentity
from .servers.sites import PROTOCOL_LABELS, PROTOCOLS, SavedSite
from .servers import sync as folder_sync


class AddServerDialog(QDialog):
    """Name, protocol, host, port and user. A password is optional and only saved if asked."""

    def __init__(self, vault_available: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add a server")
        self.name = QLineEdit(self)
        self.protocol = QComboBox(self)
        for key in ("sftp", "ftps", "ftp"):
            self.protocol.addItem(PROTOCOL_LABELS[key], key)
        self.host = QLineEdit(self)
        self.port = QSpinBox(self)
        self.port.setRange(1, 65535)
        self.port.setValue(PROTOCOLS["sftp"])
        self.user = QLineEdit(self)
        self.password = QLineEdit(self)
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_file = QLineEdit(self)
        self.key_file.setPlaceholderText("Optional: a private key file for SFTP")
        self.key_browse = QPushButton("Browse...", self)
        self.key_browse.clicked.connect(self._browse_key)
        self.key_file.textChanged.connect(lambda _text: self._key_changed())
        key_row = QHBoxLayout()
        key_row.addWidget(self.key_file)
        key_row.addWidget(self.key_browse)
        self.password_label = QLabel("Password (optional)", self)
        self.remember = QCheckBox("Save the password in the Windows credential vault", self)
        self.remember.setVisible(vault_available)
        self.note = QLabel("", self)
        self.note.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("Type", self.protocol)
        form.addRow("Host", self.host)
        form.addRow("Port", self.port)
        form.addRow("User", self.user)
        self.key_label = QLabel("SSH key file", self)
        form.addRow(self.key_label, key_row)
        form.addRow(self.password_label, self.password)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.remember)
        layout.addWidget(self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.protocol.currentIndexChanged.connect(self._protocol_changed)
        self._protocol_changed()

    def _browse_key(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Choose a private key file", str(Path.home() / ".ssh"))
        if name:
            self.key_file.setText(name)

    def _protocol_changed(self) -> None:
        key = str(self.protocol.currentData())
        self.port.setValue(PROTOCOLS[key])
        sftp = key == "sftp"
        self.key_file.setVisible(sftp)
        self.key_browse.setVisible(sftp)
        self.key_label.setVisible(sftp)
        self._key_changed()
        self.note.setText(
            "Plain FTP sends your password and files without encryption. Use it only on a network you trust."
            if key == "ftp"
            else "Ghostblood saves the host and user name. The password is only saved if you tick the box above."
        )

    def _key_changed(self) -> None:
        using_key = self.protocol.currentData() == "sftp" and bool(self.key_file.text().strip())
        self.password_label.setText("Key passphrase (optional)" if using_key else "Password (optional)")
        self.remember.setText(
            "Save the passphrase in the Windows credential vault" if using_key
            else "Save the password in the Windows credential vault"
        )

    def _accept(self) -> None:
        if not self.host.text().strip():
            self.note.setText("Enter the server's address.")
            return
        self.accept()

    def result_site(self) -> tuple[SavedSite, str | None]:
        host = self.host.text().strip()
        site = SavedSite(
            name=self.name.text().strip() or host,
            protocol=str(self.protocol.currentData()),
            host=host,
            port=self.port.value(),
            user=self.user.text().strip(),
            key_file=self.key_file.text().strip() if self.protocol.currentData() == "sftp" else "",
        )
        password = self.password.text() if self.remember.isChecked() and self.password.text() else None
        return site, password


class PasswordDialog(QDialog):
    def __init__(self, site: SavedSite, reason: str, vault_available: bool, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Sign in to {site.name}")
        layout = QVBoxLayout(self)
        if reason:
            layout.addWidget(QLabel(reason, self))
        what = "Passphrase for the key file" if site.key_file else "Password"
        layout.addWidget(QLabel(f"{what} for {site.user or 'anonymous'}@{site.host}", self))
        self.password = QLineEdit(self)
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addWidget(self.password)
        self.remember = QCheckBox("Remember it in the Windows credential vault", self)
        self.remember.setVisible(vault_available)
        layout.addWidget(self.remember)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


def confirm_identity(parent: QWidget | None, error: UnknownIdentity | ChangedIdentity) -> bool:
    changed = isinstance(error, ChangedIdentity)
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning if changed else QMessageBox.Icon.Question)
    box.setWindowTitle("The server's identity changed" if changed else "New server")
    if changed:
        box.setText(str(error))
        box.setInformativeText(f"New fingerprint:\n{error.fingerprint}\n\nOnly continue if you know the server was reinstalled.")
        accept = box.addButton("Trust the new one", QMessageBox.ButtonRole.DestructiveRole)
    else:
        box.setText(f"Connect to {error.host} for the first time?")
        box.setInformativeText(
            f"Its {error.kind} fingerprint is:\n{error.fingerprint}\n\n"
            "If you can, compare it with what the server's owner gives you."
        )
        accept = box.addButton("Trust and connect", QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(cancel)
    box.exec()
    return box.clickedButton() is accept


class KeyFileDialog(QDialog):
    """Choose, change or remove the SSH key file of a saved server."""

    def __init__(self, site: SavedSite, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"SSH key for {site.name}")
        layout = QVBoxLayout(self)
        note = QLabel(
            "Ghostblood reads the key file only when it connects. The file stays where it is and is never copied. "
            "If the key has a passphrase, Ghostblood asks for it.", self)
        note.setWordWrap(True)
        layout.addWidget(note)
        row = QHBoxLayout()
        self.path = QLineEdit(site.key_file, self)
        self.path.setPlaceholderText("No key file: Ghostblood uses the password")
        browse = QPushButton("Browse...", self)
        browse.clicked.connect(self._browse)
        row.addWidget(self.path)
        row.addWidget(browse)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, self)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _browse(self) -> None:
        name, _ = QFileDialog.getOpenFileName(self, "Choose a private key file", str(Path.home() / ".ssh"))
        if name:
            self.path.setText(name)

    def key_file(self) -> str:
        return self.path.text().strip()


def _size_text(size: int | None) -> str:
    if size is None:
        return "size unknown"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def _date_text(when: float | None) -> str:
    from datetime import datetime

    return datetime.fromtimestamp(when).strftime("%Y-%m-%d %H:%M") if when else ""


class CompareDialog(QDialog):
    """Shows how a local folder and a server folder differ and copies what the person chooses.

    Nothing is ever deleted. With rows selected only those rows are copied;
    with none selected every difference is.
    """

    compare_requested = Signal(str)  # "time" or "size"
    sync_requested = Signal(list)  # [Action]

    def __init__(self, local_dir: str, remote_dir: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Compare folders")
        self.resize(720, 460)
        self._differences: list[folder_sync.Difference] = []
        self.local_dir, self.remote_dir = local_dir, remote_dir
        self.heading = QLabel(f"This computer: {local_dir}\nServer: {remote_dir}", self)
        self.heading.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.by = QComboBox(self)
        self.by.addItem("Compare size and date", folder_sync.BY_TIME)
        self.by.addItem("Compare size only", folder_sync.BY_SIZE)
        self.by.currentIndexChanged.connect(lambda _i: self.start())
        self.show_same = QCheckBox("Show files that match", self)
        self.show_same.toggled.connect(lambda _on: self._fill())
        self.table = QTableWidget(0, 4, self)
        self.table.setHorizontalHeaderLabels(["File", "Difference", "This computer", "Server"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 260)
        self.table.setColumnWidth(1, 170)
        self.table.setColumnWidth(2, 140)
        self.summary = QLabel("Looking at both folders...", self)
        self.upload_button = QPushButton("Copy to server", self)
        self.download_button = QPushButton("Copy to this computer", self)
        self.both_button = QPushButton("Make both match", self)
        self.close_button = QPushButton("Close", self)
        self.upload_button.clicked.connect(lambda _c=False: self._sync(folder_sync.UPLOAD))
        self.download_button.clicked.connect(lambda _c=False: self._sync(folder_sync.DOWNLOAD))
        self.both_button.clicked.connect(lambda _c=False: self._sync(folder_sync.BOTH))
        self.close_button.clicked.connect(self.reject)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.note = QLabel(
            "Nothing is deleted. \"Make both match\" copies new and newer files each way; "
            "files with the same date but a different size are left for you to decide.",
            self,
        )
        self.note.setWordWrap(True)
        options = QHBoxLayout()
        options.addWidget(self.by)
        options.addWidget(self.show_same)
        options.addStretch(1)
        buttons = QHBoxLayout()
        buttons.addWidget(self.upload_button)
        buttons.addWidget(self.download_button)
        buttons.addWidget(self.both_button)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.heading)
        layout.addLayout(options)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.summary)
        layout.addWidget(self.note)
        layout.addLayout(buttons)
        self._update_buttons()

    def start(self) -> None:
        self._set_busy(True)
        self.compare_requested.emit(str(self.by.currentData()))

    def _set_busy(self, busy: bool) -> None:
        self.summary.setText("Looking at both folders..." if busy else self.summary.text())
        for button in (self.upload_button, self.download_button, self.both_button):
            button.setEnabled(not busy)
        self.by.setEnabled(not busy)

    def set_results(self, differences: list) -> None:
        self._differences = list(differences)
        self.by.setEnabled(True)
        self._fill()

    def _visible(self) -> list[folder_sync.Difference]:
        return [d for d in self._differences if self.show_same.isChecked() or d.kind != folder_sync.SAME]

    def _fill(self) -> None:
        rows = self._visible()
        self.table.setRowCount(len(rows))
        for row, diff in enumerate(rows):
            local = f"{_size_text(diff.local_size)}  {_date_text(diff.local_mtime)}" if diff.kind != folder_sync.ONLY_REMOTE else ""
            remote = f"{_size_text(diff.remote_size)}  {_date_text(diff.remote_mtime)}" if diff.kind != folder_sync.ONLY_LOCAL else ""
            for column, text in enumerate((diff.rel, folder_sync.describe(diff), local, remote)):
                item = QTableWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, diff.rel)
                self.table.setItem(row, column, item)
        differing = [d for d in self._differences if d.kind != folder_sync.SAME]
        if not self._differences:
            self.summary.setText("No files found in either folder.")
        elif not differing:
            self.summary.setText("Both folders match.")
        else:
            self.summary.setText(f"{len(differing)} of {len(self._differences)} files differ.")
        self._update_buttons()

    def _chosen(self) -> list[folder_sync.Difference]:
        selected = {self.table.item(i.row(), 0).data(Qt.ItemDataRole.UserRole) for i in self.table.selectedIndexes()}
        pool = self._visible()
        if selected:
            return [d for d in pool if d.rel in selected]
        return [d for d in self._differences if d.kind != folder_sync.SAME]

    def _update_buttons(self) -> None:
        chosen = self._chosen()
        for button, direction in (
            (self.upload_button, folder_sync.UPLOAD),
            (self.download_button, folder_sync.DOWNLOAD),
            (self.both_button, folder_sync.BOTH),
        ):
            count = len(folder_sync.plan_sync(chosen, direction))
            button.setEnabled(count > 0)
            base = {"upload": "Copy to server", "download": "Copy to this computer", "both": "Make both match"}[direction]
            button.setText(f"{base} ({count})" if count else base)

    def _sync(self, direction: str) -> None:
        actions = folder_sync.plan_sync(self._chosen(), direction)
        if actions:
            self.sync_requested.emit(actions)
            self.accept()
