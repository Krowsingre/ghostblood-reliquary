from __future__ import annotations

import os
import sys
from pathlib import Path

from PySide6.QtCore import QDir, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QWidget,
)

from .nearby.protocol import DeviceInfo
from .pages import DownloadProgressTrack, GhostbloodStoneButton, ToggleSwitch
from .servers.base import RemoteEntry
from .servers.sites import SavedSite

PANEL_WIDTH = 660
PANEL_HEIGHT = 330
MAX_LOCAL_ENTRIES = 3000
_ROLE_PATH = Qt.ItemDataRole.UserRole + 2


def _size_text(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def _percent(done: int, total: int) -> float | None:
    return None if total <= 0 else 100.0 * done / total


def _short(path: str) -> str:
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    return path if len(parts) <= 1 else ".../" + parts[-1]


class TransferPanel(QWidget):
    """Two panes: this computer on the left, a place on the right.

    The right pane is either a nearby device (Ghostblood or LocalSend) or a
    saved FTP, FTPS or SFTP server. The buttons between the panes move the
    selected items across. Receiving is off until the person turns it on, a
    badge shows while it is on, and each incoming transfer waits for Accept.
    """

    receiving_toggled = Signal(bool)
    send_requested = Signal(object, list)  # DeviceInfo, [Path]
    refresh_requested = Signal()
    approval_answered = Signal(bool, str)  # accepted, once / session / always
    cancel_requested = Signal()
    folder_chosen = Signal(str)  # where received files are saved
    place_changed = Signal(str)  # "nearby" or a saved site id
    add_server_requested = Signal()
    remove_server_requested = Signal(str)
    disconnect_requested = Signal()
    go_requested = Signal(str)
    download_requested = Signal(list, str)  # [RemoteEntry], conflict rule
    upload_requested = Signal(list, str)  # [Path], conflict rule
    after_download_requested = Signal()
    trusted_requested = Signal()
    compare_requested = Signal()
    local_dir_changed = Signal(str)
    key_file_requested = Signal(str)  # site id

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TransferPanel")
        self.setAcceptDrops(True)
        self._scale = 1.0
        self._peers: list[DeviceInfo] = []
        self._mode = "nearby"
        self._remote_path = "/"
        self._sites: list[SavedSite] = []
        self._local_dir = Path.home()
        self._recent: list[str] = []
        self._sent: dict[str, str] = {}

        # left pane
        self.local_source = QComboBox(self)
        self.local_source.setObjectName("TransferLocalSource")
        self.local_source.addItem("This computer", "folder")
        self.local_source.addItem("Recently downloaded", "recent")
        self.local_source.activated.connect(lambda _i: self._load_local())
        self.local_path = QLabel("", self)
        self.local_list = QListWidget(self)
        self.local_list.setObjectName("TransferLocal")
        self.local_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.local_list.itemDoubleClicked.connect(self._open_local)
        self.local_list.itemSelectionChanged.connect(self._sync_enabled)

        # right pane
        self.place = QComboBox(self)
        self.place.setObjectName("TransferPlace")
        self.place.activated.connect(self._place_activated)
        self.remote_path = QLabel("", self)
        self.empty_note = QLabel("", self)
        self.empty_note.setWordWrap(True)
        self.devices = QListWidget(self)
        self.devices.setObjectName("TransferDevices")
        self.devices.itemSelectionChanged.connect(self._sync_enabled)
        self.remote_list = QListWidget(self)
        self.remote_list.setObjectName("TransferRemote")
        self.remote_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.remote_list.itemDoubleClicked.connect(self._open_remote)
        self.remote_list.itemSelectionChanged.connect(self._sync_enabled)

        # buttons between the panes
        self.send_button = GhostbloodStoneButton(GhostbloodStoneButton.PRIMARY, "Send →", self)
        self.get_button = GhostbloodStoneButton(GhostbloodStoneButton.PRIMARY, "← Download", self)
        self.refresh_button = GhostbloodStoneButton(GhostbloodStoneButton.SECONDARY, "Refresh", self)
        self.more_button = GhostbloodStoneButton(GhostbloodStoneButton.SECONDARY, "More", self)
        self.send_button.clicked.connect(lambda _c=False: self._send_selected())
        self.get_button.clicked.connect(lambda _c=False: self._download())
        self.refresh_button.clicked.connect(lambda _c=False: self._refresh())
        self.more_button.clicked.connect(lambda _c=False: self._more_menu())

        self.conflict = QComboBox(self)
        self.conflict.setObjectName("TransferConflict")
        for label, rule in (("If a file exists: keep both", "rename"), ("If a file exists: replace", "overwrite"),
                            ("If a file exists: skip", "skip"), ("If a file exists: replace if newer", "newer")):
            self.conflict.addItem(label, rule)

        # receiving
        self.receive_toggle = ToggleSwitch(self)
        self.receive_label = QLabel("Receive from nearby devices", self)
        self.receive_badge = QLabel("Receiving", self)
        self.receive_badge.hide()
        self.receive_toggle.toggled.connect(self.receiving_toggled)
        self.folder_label = QLabel("", self)
        self.folder_button = GhostbloodStoneButton(GhostbloodStoneButton.SECONDARY, "Change", self)
        self.folder_button.clicked.connect(lambda _c=False: self._choose_folder())

        # approval
        self.approval_label = QLabel("", self)
        self.approval_label.setWordWrap(True)
        self.accept_button = GhostbloodStoneButton(GhostbloodStoneButton.PRIMARY, "Accept", self)
        self.decline_button = GhostbloodStoneButton(GhostbloodStoneButton.SECONDARY, "Decline", self)
        self.trust_combo = QComboBox(self)
        self.trust_combo.setObjectName("TransferTrust")
        for label, mode in (("Just this time", "once"),
                            ("Everything from this device until I stop receiving", "session"),
                            ("Always trust this device", "always")):
            self.trust_combo.addItem(label, mode)
        self.accept_button.clicked.connect(lambda _c=False: self._answer(True))
        self.decline_button.clicked.connect(lambda _c=False: self._answer(False))

        # progress and status
        self.progress_label = QLabel("", self)
        self.progress = DownloadProgressTrack(self)
        self.cancel_button = GhostbloodStoneButton(GhostbloodStoneButton.SECONDARY, "Cancel", self)
        self.cancel_button.clicked.connect(lambda _c=False: self.cancel_requested.emit())
        self.status = QLabel("", self)
        self.status.setWordWrap(True)

        for widget in (
            self.approval_label, self.accept_button, self.decline_button, self.trust_combo,
            self.progress_label, self.progress, self.cancel_button,
        ):
            widget.hide()
        self.set_places([])
        self.set_local_dir(self._local_dir)
        self._sync_enabled()
        self.hide()

    # -- appearance --------------------------------------------------------
    def _buttons(self) -> tuple[GhostbloodStoneButton, ...]:
        return (
            self.send_button, self.get_button, self.refresh_button, self.more_button, self.folder_button,
            self.accept_button, self.decline_button, self.cancel_button,
        )

    def set_texture(self, dark_path: Path, red_path: Path) -> None:
        for button in self._buttons():
            button.set_textures(dark_path, red_path)

    # -- left pane: this computer ----------------------------------------
    def set_local_dir(self, folder: Path, *, notify: bool = False) -> None:
        folder = Path(folder)
        if not folder.is_dir():
            folder = Path.home()
        self._local_dir = folder
        self.local_source.setCurrentIndex(0)
        self._load_local()
        if notify:
            self.local_dir_changed.emit(str(folder))

    def local_dir(self) -> Path:
        return self._local_dir

    def set_recent(self, paths: list[str], sent: dict[str, str] | None = None) -> None:
        self._recent = [p for p in paths if p]
        self._sent = dict(sent or {})
        if self.local_source.currentData() == "recent":
            self._load_local()

    def _load_local(self) -> None:
        self.local_list.clear()
        if self.local_source.currentData() == "recent":
            self.local_path.setText("This session")
            self.local_path.setToolTip("Files Ghostblood downloaded since it was opened")
            for raw in reversed(self._recent):
                path = Path(raw)
                if path.exists():
                    text = path.name + (f"   {_size_text(path.stat().st_size)}" if path.is_file() else "")
                    if str(path) in self._sent:
                        text += f"   \u2713 sent to {self._sent[str(path)]}"
                    item = QListWidgetItem(text)
                    item.setData(_ROLE_PATH, str(path))
                    item.setToolTip(str(path))
                    self.local_list.addItem(item)
            if self.local_list.count() == 0:
                note = QListWidgetItem("Nothing downloaded yet in this session.")
                note.setFlags(Qt.ItemFlag.NoItemFlags)
                self.local_list.addItem(note)
            self._sync_enabled()
            return
        folder = self._local_dir
        self.local_path.setText(_short(str(folder)))
        self.local_path.setToolTip(str(folder))
        if folder.parent != folder or sys.platform == "win32":
            up = QListWidgetItem("..   (up one folder)")
            up.setData(Qt.ItemDataRole.UserRole + 1, "up")
            self.local_list.addItem(up)
        try:
            entries = sorted(os.scandir(folder), key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.casefold()))
        except OSError:
            entries = []
        for entry in entries[:MAX_LOCAL_ENTRIES]:
            if entry.name.startswith("."):
                continue
            try:
                is_dir = entry.is_dir()
                size = 0 if is_dir else entry.stat().st_size
            except OSError:
                continue
            item = QListWidgetItem(f"[{entry.name}]" if is_dir else f"{entry.name}   {_size_text(size)}")
            item.setData(_ROLE_PATH, entry.path)
            item.setData(Qt.ItemDataRole.UserRole + 3, is_dir)
            self.local_list.addItem(item)
        self._sync_enabled()

    def _open_local(self, item: QListWidgetItem) -> None:
        if item.data(Qt.ItemDataRole.UserRole + 1) == "up":
            parent = self._local_dir.parent
            if parent == self._local_dir and sys.platform == "win32":
                self._show_drives()
                return
            self.set_local_dir(parent, notify=True)
            return
        path = item.data(_ROLE_PATH)
        if path and item.data(Qt.ItemDataRole.UserRole + 3):
            self.set_local_dir(Path(path), notify=True)

    def _show_drives(self) -> None:
        self.local_list.clear()
        self.local_path.setText("Drives")
        for info in QDir.drives():
            item = QListWidgetItem(f"[{info.absoluteFilePath()}]")
            item.setData(_ROLE_PATH, info.absoluteFilePath())
            item.setData(Qt.ItemDataRole.UserRole + 3, True)
            self.local_list.addItem(item)

    def refresh_local(self) -> None:
        self._load_local()

    def selected_local(self) -> list[Path]:
        paths = [i.data(_ROLE_PATH) for i in self.local_list.selectedItems()]
        return [Path(p) for p in paths if p]

    # -- right pane: nearby devices ---------------------------------------
    def set_devices(self, peers: list[DeviceInfo]) -> None:
        selected = self.selected_device()
        key = selected.fingerprint if selected else ""
        self._peers = list(peers)
        self.devices.blockSignals(True)
        self.devices.clear()
        for peer in self._peers:
            where = f" ({peer.address})" if peer.address else ""
            item = QListWidgetItem(f"{peer.alias}{where}")
            item.setData(Qt.ItemDataRole.UserRole, peer.fingerprint)
            self.devices.addItem(item)
            if peer.fingerprint == key:
                item.setSelected(True)
                self.devices.setCurrentItem(item)
        self.devices.blockSignals(False)
        self.empty_note.setVisible(not self._peers and self._mode == "nearby")
        self._sync_enabled()

    def device_count(self) -> int:
        return len(self._peers)

    def select_first(self) -> None:
        if self.devices.count():
            self.devices.setCurrentRow(0)

    def selected_device(self) -> DeviceInfo | None:
        item = self.devices.currentItem()
        if item is None or not item.isSelected():
            return None
        key = item.data(Qt.ItemDataRole.UserRole)
        return next((p for p in self._peers if p.fingerprint == key), None)

    # -- right pane: places and servers -----------------------------------
    def set_places(self, sites: list[SavedSite]) -> None:
        self._sites = list(sites)
        current = self.place.currentData() if self.place.count() else "nearby"
        self.place.blockSignals(True)
        self.place.clear()
        self.place.addItem("Nearby devices", "nearby")
        for site in self._sites:
            self.place.addItem(f"{site.name}  ({site.protocol})", site.id)
        self.place.addItem("Add server...", "add")
        index = self.place.findData(current)
        self.place.setCurrentIndex(index if index >= 0 else 0)
        self.place.blockSignals(False)

    def current_place(self) -> str:
        data = self.place.currentData()
        return str(data) if data and data != "add" else "nearby"

    def select_place(self, place: str) -> None:
        index = self.place.findData(place)
        if index >= 0:
            self.place.setCurrentIndex(index)
        self._set_mode("nearby" if place == "nearby" else "server")

    def _place_activated(self, _index: int) -> None:
        data = self.place.currentData()
        if data == "add":
            self.select_place(getattr(self, "_last_place", "nearby"))
            self.add_server_requested.emit()
            return
        self._set_mode("nearby" if data == "nearby" else "server")
        self.place_changed.emit(str(data))

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        self._last_place = self.current_place()
        self.remote_list.clear()
        self.remote_path.setText("")
        self.apply_scale(self._scale)
        self._sync_enabled()

    def set_listing(self, path: str, entries: list[RemoteEntry]) -> None:
        self._remote_path = path
        self.remote_list.clear()
        if path not in {"", "/"}:
            up = QListWidgetItem("..   (up one folder)")
            up.setData(Qt.ItemDataRole.UserRole + 1, "up")
            self.remote_list.addItem(up)
        for entry in entries:
            text = f"[{entry.name}]" if entry.is_dir else f"{entry.name}   {_size_text(entry.size)}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.remote_list.addItem(item)
        self.remote_path.setText(_short(path))
        self.remote_path.setToolTip(path)
        self._sync_enabled()

    def selected_remote(self) -> list[RemoteEntry]:
        found = [i.data(Qt.ItemDataRole.UserRole) for i in self.remote_list.selectedItems()]
        return [e for e in found if isinstance(e, RemoteEntry)]

    def _open_remote(self, item: QListWidgetItem) -> None:
        if item.data(Qt.ItemDataRole.UserRole + 1) == "up":
            parent = self._remote_path.rstrip("/").rpartition("/")[0] or "/"
            self.go_requested.emit(parent)
            return
        entry = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(entry, RemoteEntry) and entry.is_dir:
            self.go_requested.emit(f"{self._remote_path.rstrip('/')}/{entry.name}")

    # -- state ---------------------------------------------------------------
    def set_receiving(self, active: bool) -> None:
        self.receive_toggle.blockSignals(True)
        self.receive_toggle.setChecked(bool(active))
        self.receive_toggle.blockSignals(False)
        self.receive_badge.setVisible(bool(active))

    def set_folder(self, folder: Path) -> None:
        self.folder_label.setText(f"Saved to {folder}")
        self.folder_label.setToolTip(str(folder))

    def set_unavailable(self, reason: str) -> None:
        """Transfer cannot run (a package is missing): turn its controls off."""
        self.setAcceptDrops(False)
        for widget in self.findChildren(QWidget):
            if isinstance(widget, (QPushButton, QComboBox)):
                widget.setEnabled(False)
        self.status.setToolTip(reason)

    def set_status(self, text: str) -> None:
        self.status.setText(text)

    def show_approval(self, who: str, what: str) -> None:
        self.approval_label.setText(f"{who} wants to send you {what}.")
        for widget in (self.approval_label, self.accept_button, self.decline_button, self.trust_combo):
            widget.show()
        self.apply_scale(self._scale)

    def hide_approval(self) -> None:
        for widget in (self.approval_label, self.accept_button, self.decline_button, self.trust_combo):
            widget.hide()

    def approval_visible(self) -> bool:
        return not self.approval_label.isHidden()

    def show_progress(self, label: str, done: int, total: int) -> None:
        self.progress_label.setText(label)
        self.progress.set_percent(_percent(done, total))
        for widget in (self.progress_label, self.progress, self.cancel_button):
            widget.show()

    def hide_progress(self) -> None:
        for widget in (self.progress_label, self.progress, self.cancel_button):
            widget.hide()

    def _sync_enabled(self) -> None:
        local = bool(self.selected_local())
        if self._mode == "nearby":
            self.send_button.setEnabled(local and self.selected_device() is not None)
            self.get_button.setEnabled(False)
        else:
            self.send_button.setEnabled(local)
            self.get_button.setEnabled(bool(self.selected_remote()))

    # -- actions ---------------------------------------------------------------
    def _answer(self, accepted: bool) -> None:
        mode = str(self.trust_combo.currentData())
        self.trust_combo.setCurrentIndex(0)
        self.hide_approval()
        self.approval_answered.emit(accepted, mode)

    def request_send(self, paths: list[Path]) -> bool:
        """Send to the selected device, or upload into the open server folder."""
        if not paths:
            return False
        if self._mode == "server":
            self.upload_requested.emit(list(paths), str(self.conflict.currentData()))
            return True
        peer = self.selected_device()
        if peer is None:
            self.set_status("Choose a device first.")
            return False
        self.send_requested.emit(peer, list(paths))
        return True

    def _send_selected(self) -> None:
        paths = self.selected_local()
        if not paths:
            self.set_status("Select files or folders on the left first.")
            return
        self.request_send(paths)

    def _download(self) -> None:
        entries = self.selected_remote()
        if entries:
            self.download_requested.emit(entries, str(self.conflict.currentData()))

    def _refresh(self) -> None:
        self._load_local()
        self.refresh_requested.emit()

    def _choose_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(self, "Choose where received files are saved")
        if name:
            self.folder_chosen.emit(name)

    def _more_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("Add server...").triggered.connect(lambda _c=False: self.add_server_requested.emit())
        site_id = self.current_place()
        if site_id != "nearby":
            menu.addAction("Disconnect").triggered.connect(lambda _c=False: self.disconnect_requested.emit())
            menu.addAction("Compare this folder...").triggered.connect(lambda _c=False: self.compare_requested.emit())
            menu.addAction("Use an SSH key file...").triggered.connect(
                lambda _c=False: self.key_file_requested.emit(site_id)
            )
            menu.addAction("Remove this server").triggered.connect(
                lambda _c=False: self.remove_server_requested.emit(site_id)
            )
        menu.addSeparator()
        menu.addAction("After each download...").triggered.connect(lambda _c=False: self.after_download_requested.emit())
        menu.addAction("Trusted devices...").triggered.connect(lambda _c=False: self.trusted_requested.emit())
        menu.exec(self.more_button.mapToGlobal(self.more_button.rect().bottomLeft()))

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        paths = [Path(u.toLocalFile()) for u in event.mimeData().urls() if u.isLocalFile()]
        if paths and self.request_send(paths):
            event.acceptProposedAction()

    # -- layout ----------------------------------------------------------------
    def apply_scale(self, scale: float) -> None:
        self._scale = s = max(0.5, float(scale))
        w, h = self.width(), self.height()
        server = self._mode == "server"
        m = round(18 * s)
        gap = round(8 * s)
        center = round(108 * s)
        pane = (w - 2 * m - 2 * gap - center) // 2
        small = max(9, round(12 * s))
        for label, px, bold in (
            (self.local_path, 11, False), (self.remote_path, 11, False), (self.receive_label, 13, False),
            (self.folder_label, 11, False), (self.approval_label, 12, False), (self.progress_label, 12, False),
            (self.status, 12, False), (self.empty_note, 12, False),
        ):
            label.setStyleSheet(
                "color: #C9C0B9; background: transparent; font-family: Georgia; "
                f"font-size: {max(9, round(px * s))}px; font-weight: {'700' if bold else '400'};"
            )
        self.receive_label.setStyleSheet(self.receive_label.styleSheet().replace("#C9C0B9", "#F1EAE4"))
        self.receive_badge.setStyleSheet(
            "color: #FFF8F2; background: #7A1018; border-radius: 4px; padding: 1px 7px; "
            f"font-family: Georgia; font-size: {small}px;"
        )
        list_style = (
            "QListWidget { background: rgba(10,8,8,150); color: #F1EAE4; border: 1px solid #4A3A3A; "
            f"font-family: Georgia; font-size: {max(10, round(12 * s))}px; }}"
            "QListWidget::item:selected { background: #5A0E14; color: #FFF8F2; }"
        )
        for lst in (self.local_list, self.devices, self.remote_list):
            lst.setStyleSheet(list_style)
        combo_style = (
            "QComboBox { background: #120d0d; color: #F1EAE4; border: 1px solid #4A3A3A; border-radius: 6px; "
            f"padding: 2px 8px; font-family: Georgia; font-size: {max(10, round(13 * s))}px; }}"
            "QComboBox QAbstractItemView { background: #120d0d; color: #F1EAE4; selection-background-color: #5A0E14; }"
        )
        for combo in (self.local_source, self.place, self.conflict, self.trust_combo):
            combo.setStyleSheet(combo_style)
        for button in self._buttons():
            button.set_visual_scale(s)
        self.progress.set_visual_scale(s)

        self.send_button.setText("Upload →" if server else "Send →")
        for widget in (self.remote_list, self.get_button, self.conflict):
            widget.setVisible(server)
        for widget in (self.devices, self.receive_toggle, self.receive_label, self.folder_label, self.folder_button):
            widget.setVisible(not server)
        self.receive_badge.setVisible(self.receive_toggle.isChecked())
        self.empty_note.setVisible(not server and not self._peers)

        top = m - 6
        combo_h = round(28 * s)
        right_x = m + pane + 2 * gap + center
        self.local_source.setGeometry(m, top, pane, combo_h)
        self.place.setGeometry(right_x, top, pane, combo_h)
        path_y = top + combo_h + round(3 * s)
        self.local_path.setGeometry(m + 2, path_y, pane, round(16 * s))
        self.remote_path.setGeometry(right_x + 2, path_y, pane - round(96 * s), round(16 * s))
        list_y = path_y + round(18 * s)
        list_h = round(110 * s)
        self.local_list.setGeometry(m, list_y, pane, list_h)
        self.devices.setGeometry(right_x, list_y, pane, list_h)
        self.remote_list.setGeometry(right_x, list_y, pane, list_h)
        self.empty_note.setGeometry(right_x + 8, list_y + 6, pane - 16, round(70 * s))
        cx = m + pane + gap
        step = round(30 * s)
        bh = round(26 * s)
        self.send_button.setGeometry(cx, list_y, center, bh)
        self.get_button.setGeometry(cx, list_y + step, center, bh)
        self.refresh_button.setGeometry(cx, list_y + 2 * step, center, bh)
        self.more_button.setGeometry(cx, list_y + 3 * step, center, bh)
        # the badge stays in view in both modes, beside the right-hand path line
        badge_w = round(84 * s)
        if server:
            self.receive_badge.setGeometry(right_x + pane - badge_w, path_y - 2, badge_w, round(20 * s))
        else:
            self.receive_badge.setGeometry(m + round(310 * s), list_y + list_h + round(11 * s), badge_w, round(22 * s))

        y = list_y + list_h + round(10 * s)
        self.receive_toggle.setGeometry(m, y, round(44 * s), round(24 * s))
        self.receive_label.setGeometry(m + round(54 * s), y, round(250 * s), round(24 * s))
        self.conflict.setGeometry(m, y - 1, round(300 * s), round(26 * s))
        y += round(28 * s)
        self.folder_label.setGeometry(m, y, w - 2 * m - round(90 * s), round(20 * s))
        self.folder_button.setGeometry(w - m - round(80 * s), y - 3, round(80 * s), round(26 * s))
        y += round(28 * s)
        self.approval_label.setGeometry(m, y, w - 2 * m - round(190 * s), round(36 * s))
        self.trust_combo.setGeometry(m, y + round(38 * s), round(380 * s), round(24 * s))
        self.accept_button.setGeometry(w - m - round(180 * s), y, round(86 * s), round(30 * s))
        self.decline_button.setGeometry(w - m - round(88 * s), y, round(88 * s), round(30 * s))
        self.progress_label.setGeometry(m, y, w - 2 * m - round(100 * s), round(18 * s))
        self.progress.setGeometry(m, y + round(20 * s), w - 2 * m - round(100 * s), max(10, round(12 * s)))
        self.cancel_button.setGeometry(w - m - round(88 * s), y, round(88 * s), round(28 * s))
        self.status.setGeometry(m, h - m - round(8 * s), w - 2 * m, round(20 * s))
        self.empty_note.setText(
            "No devices found yet. Open Ghostblood (or LocalSend) on another device on this "
            "network and turn receiving on, then press Refresh."
        )
