from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QDir, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QFileDialog,
    QFrame,
    QHeaderView,
    QLabel,
    QMenu,
    QProgressBar,
    QPushButton,
    QStyle,
    QTreeWidget,
    QTreeWidgetItem,
    QWidget,
)

from .nearby.protocol import DeviceInfo
from .pages import GhostbloodStoneButton, ToggleSwitch
from .servers.base import RemoteEntry
from .servers.sites import SavedSite

PANEL_WIDTH = 680
PANEL_HEIGHT = 356
MAX_LOCAL_ENTRIES = 3000
MAX_QUEUE_ROWS = 60

TEXT = "#F1EAE4"
MUTED = "#C9C0B9"
RED = "#B3262E"
GREEN = "#7FD18B"
AMBER = "#E0A35A"


def _size_text(size: int | None) -> str:
    if size is None:
        return "--"
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


def _when_text(stamp: float) -> str:
    if not stamp or stamp <= 0:
        return "--"
    try:
        return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return "--"


class Row(QTreeWidgetItem):
    """One line of a FileTable. Folders always sort before files, and ".." stays on top."""

    UP, FOLDER, FILE = 0, 1, 2

    def __init__(self, texts: list[str], rank: int = FILE, keys: dict[int, object] | None = None) -> None:
        super().__init__([str(t) for t in texts])
        self.rank = rank
        self.keys = keys or {}
        self.path: str = ""
        self.entry: object = None
        self.fingerprint: str = ""

    def text(self, column: int = 0) -> str:  # noqa: D102 - the first column is the usual question
        return super().text(column)

    def __lt__(self, other: "QTreeWidgetItem") -> bool:
        tree = self.treeWidget()
        column = tree.sortColumn() if tree is not None else 0
        descending = tree is not None and tree.header().sortIndicatorOrder() == Qt.SortOrder.DescendingOrder
        mine, theirs = self.rank, getattr(other, "rank", Row.FILE)
        if mine != theirs:
            return mine > theirs if descending else mine < theirs
        a = self.keys.get(column, self.text(column).casefold())
        b = getattr(other, "keys", {}).get(column, other.text(column).casefold())
        try:
            return a < b
        except TypeError:
            return str(a) < str(b)


class FileTable(QTreeWidget):
    """A sortable table of files or devices, with the few list calls the panel and its tests use."""

    row_opened = Signal(object)  # double click or Enter on a row

    def __init__(self, headers: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setColumnCount(len(headers))
        self.setHeaderLabels(headers)
        self.setRootIsDecorated(False)
        self.setItemsExpandable(False)
        self.setIndentation(0)
        self.setUniformRowHeights(True)
        self.setAllColumnsShowFocus(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.row_height = 21
        header = self.header()
        header.setStretchLastSection(False)
        header.setSectionsMovable(False)
        header.setSortIndicatorShown(True)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, len(headers)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        self.itemDoubleClicked.connect(lambda item, _column: self.row_opened.emit(item))
        self.setSortingEnabled(True)
        self.sortByColumn(0, Qt.SortOrder.AscendingOrder)

    # -- the list calls the page uses ------------------------------------
    def count(self) -> int:
        return self.topLevelItemCount()

    def item(self, row: int) -> QTreeWidgetItem | None:
        return self.topLevelItem(row)

    def addItem(self, item: QTreeWidgetItem) -> None:  # noqa: N802
        item.setSizeHint(0, QSize(0, self.row_height))
        self.addTopLevelItem(item)

    def setCurrentRow(self, row: int) -> None:  # noqa: N802
        item = self.topLevelItem(row)
        if item is not None:
            self.setCurrentItem(item)

    def fill(self, rows: list[Row]) -> None:
        """Replace everything at once (sorting is paused so a long folder stays quick)."""
        column, order = self.sortColumn(), self.header().sortIndicatorOrder()
        self.setSortingEnabled(False)
        self.clear()
        for row in rows:
            row.setSizeHint(0, QSize(0, self.row_height))
            self.addTopLevelItem(row)
        self.setSortingEnabled(True)
        self.sortByColumn(max(0, column), order)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in {Qt.Key.Key_Return, Qt.Key.Key_Enter} and self.currentItem() is not None:
            self.row_opened.emit(self.currentItem())
            event.accept()
            return
        super().keyPressEvent(event)


class Crumbs(QWidget):
    """A path as clickable steps: home > folder > folder. Long paths drop their left end."""

    chosen = Signal(object)  # whatever target the step carries

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._parts: list[tuple[str, object]] = []
        self._buttons: list[QWidget] = []
        self._scale = 1.0

    def set_parts(self, parts: list[tuple[str, object]]) -> None:
        self._parts = list(parts)
        self._rebuild()

    def set_scale(self, scale: float) -> None:
        self._scale = scale
        self._rebuild()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._rebuild()

    def _rebuild(self) -> None:
        for widget in self._buttons:
            widget.deleteLater()
        self._buttons = []
        if not self._parts or self.width() <= 0:
            return
        size = max(9, round(11 * self._scale))
        style = (
            "QPushButton { color: %s; background: transparent; border: 0; padding: 0 3px; "
            "font-family: Georgia; font-size: %dpx; } QPushButton:hover { color: #FFF8F2; "
            "text-decoration: underline; }" % (TEXT, size)
        )
        plain = "color: %s; background: transparent; font-family: Georgia; font-size: %dpx;" % (MUTED, size)
        font = self.font()
        font.setFamily("Georgia")
        font.setPixelSize(size)
        metrics = QFontMetrics(font)
        gap = metrics.horizontalAdvance(">") + round(10 * self._scale)
        widths = [metrics.horizontalAdvance(label) + round(8 * self._scale) for label, _t in self._parts]
        shown = list(range(len(self._parts)))
        dots = False

        def total(indices: list[int], with_dots: bool) -> int:
            extra = (metrics.horizontalAdvance("...") + gap) if with_dots else 0
            return sum(widths[i] for i in indices) + gap * max(0, len(indices) - 1) + extra

        while len(shown) > 2 and total(shown, dots) > self.width():
            shown.pop(1)  # keep the home step and the folder you are in
            dots = True
        x = 0
        for position, index in enumerate(shown):
            if position == 1 and dots:
                label = QLabel("...", self)
                label.setStyleSheet(plain)
                label.setGeometry(x, 0, metrics.horizontalAdvance("..."), self.height())
                label.show()
                self._buttons.append(label)
                x += label.width()
                sep = QLabel(">", self)
                sep.setStyleSheet(plain)
                sep.setGeometry(x + 2, 0, gap, self.height())
                sep.show()
                self._buttons.append(sep)
                x += gap
            elif position > 0:
                sep = QLabel(">", self)
                sep.setStyleSheet(plain)
                sep.setGeometry(x + 2, 0, gap, self.height())
                sep.show()
                self._buttons.append(sep)
                x += gap
            label_text, target = self._parts[index]
            width = min(widths[index], max(10, self.width() - x))
            button = QPushButton(label_text, self)
            button.setFlat(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setStyleSheet(style)
            button.setToolTip(label_text if label_text != "⌂" else "Top folder")
            button.setGeometry(x, 0, width, self.height())
            button.clicked.connect(lambda _c=False, t=target: self.chosen.emit(t))
            button.show()
            self._buttons.append(button)
            x += width


class TransferPanel(QWidget):
    """Two panes and a queue.

    This computer is on the left. The right is either the list of nearby devices to
    send to (Ghostblood or LocalSend; devices are not browsed) or a saved FTP, FTPS
    or SFTP server's folders. The buttons between move the selection across. In
    Nearby mode the Receive button tells other devices this one is ready to receive;
    in server mode that spot is Download. Every incoming transfer waits for Accept.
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
        self._conflict = "rename"
        self._receive_folder = ""
        self._queue: dict[str, dict] = {}
        self._frames: list[QRect] = []
        self._last_place = "nearby"
        self._last_server = ""

        style = self.style()
        self._icon_folder = style.standardIcon(QStyle.StandardPixmap.SP_DirIcon)
        self._icon_file = style.standardIcon(QStyle.StandardPixmap.SP_FileIcon)
        self._icon_up = style.standardIcon(QStyle.StandardPixmap.SP_ArrowUp)
        self._icon_device = style.standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)

        # left pane
        self.local_source = QComboBox(self)
        self.local_source.setObjectName("TransferLocalSource")
        self.local_source.addItem("This computer", "folder")
        self.local_source.addItem("Recently downloaded", "recent")
        self.local_source.activated.connect(lambda _i: self._load_local())
        self.local_crumbs = Crumbs(self)
        self.local_crumbs.chosen.connect(lambda target: self.set_local_dir(Path(str(target)), notify=True) if target else None)
        self.local_list = FileTable(["Name", "Size", "Modified"], self)
        self.local_list.setObjectName("TransferLocal")
        self.local_list.row_opened.connect(self._open_local)
        self.local_list.itemSelectionChanged.connect(self._sync_enabled)

        # right pane: which kind of place, then devices or a server's folders
        self.nearby_button = QPushButton("Nearby device", self)
        self.server_button = QPushButton("FTP / Server", self)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        for button in (self.nearby_button, self.server_button):
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self._mode_group.addButton(button)
        self.nearby_button.setChecked(True)
        self.nearby_button.clicked.connect(lambda _c=False: self._mode_clicked("nearby"))
        self.server_button.clicked.connect(lambda _c=False: self._mode_clicked("server"))
        self.place = QComboBox(self)
        self.place.setObjectName("TransferPlace")
        self.place.activated.connect(self._place_activated)
        self.hint = QLabel("Pick a device to send to", self)
        self.remote_crumbs = Crumbs(self)
        self.remote_crumbs.chosen.connect(lambda target: self.go_requested.emit(str(target)))
        self.empty_note = QLabel("", self)
        self.empty_note.setWordWrap(True)
        self.empty_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.devices = FileTable(["Device", "Address", "Type"], self)
        self.devices.setObjectName("TransferDevices")
        self.devices.itemSelectionChanged.connect(self._sync_enabled)
        self.remote_list = FileTable(["Name", "Size", "Modified"], self)
        self.remote_list.setObjectName("TransferRemote")
        self.remote_list.row_opened.connect(self._open_remote)
        self.remote_list.itemSelectionChanged.connect(self._sync_enabled)

        # buttons between the panes
        self.send_button = GhostbloodStoneButton(GhostbloodStoneButton.PRIMARY, "Send →", self)
        self.get_button = GhostbloodStoneButton(GhostbloodStoneButton.SECONDARY, "← Receive", self)
        self.refresh_button = GhostbloodStoneButton(GhostbloodStoneButton.SECONDARY, "Refresh", self)
        self.more_button = GhostbloodStoneButton(GhostbloodStoneButton.SECONDARY, "More", self)
        self.send_button.clicked.connect(lambda _c=False: self._send_selected())
        self.get_button.clicked.connect(lambda _c=False: self._get_clicked())
        self.refresh_button.clicked.connect(lambda _c=False: self._refresh())
        self.more_button.clicked.connect(lambda _c=False: self._more_menu())

        # receiving
        self.receive_toggle = ToggleSwitch(self)
        self.receive_label = QLabel("Receive from nearby devices", self)
        self.receive_label.setWordWrap(True)
        self.receive_badge = QLabel("Receiving", self)
        self.receive_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.receive_badge.hide()
        self.receive_toggle.toggled.connect(self._receiving_changed)

        # approval: a card over the tables while a device waits for an answer
        self.approval_box = QFrame(self)
        self.approval_box.setObjectName("TransferApproval")
        self.approval_label = QLabel("", self.approval_box)
        self.approval_label.setWordWrap(True)
        self.approval_label.setTextFormat(Qt.TextFormat.PlainText)  # device names come from the network
        self.accept_button = GhostbloodStoneButton(GhostbloodStoneButton.PRIMARY, "Accept", self.approval_box)
        self.decline_button = GhostbloodStoneButton(GhostbloodStoneButton.SECONDARY, "Decline", self.approval_box)
        self.trust_combo = QComboBox(self.approval_box)
        self.trust_combo.setObjectName("TransferTrust")
        # GB-009: Ghostblood cannot prove which device is sending, so it asks every
        # time; choices that would skip the question are not offered.
        self.trust_combo.addItem("Just this time", "once")
        self.trust_combo.hide()
        self.accept_button.clicked.connect(lambda _c=False: self._answer(True))
        self.decline_button.clicked.connect(lambda _c=False: self._answer(False))
        self.approval_box.hide()

        # queue
        self.queue_title = QLabel("Transfer Queue (0)", self)
        self.status = QLabel("", self)
        self.status.setWordWrap(False)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.clear_button = GhostbloodStoneButton(GhostbloodStoneButton.SECONDARY, "Clear Completed", self)
        self.clear_button.clicked.connect(lambda _c=False: self.clear_completed())
        self.queue_list = QTreeWidget(self)
        self.queue_list.setObjectName("TransferQueue")
        self.queue_list.setColumnCount(7)
        self.queue_list.setHeaderLabels(["File Name", "Direction", "Destination", "Size", "Progress", "Status", ""])
        self.queue_list.setRootIsDecorated(False)
        self.queue_list.setIndentation(0)
        self.queue_list.setUniformRowHeights(True)
        self.queue_list.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.queue_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.queue_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        queue_header = self.queue_list.header()
        queue_header.setStretchLastSection(False)
        queue_header.setSectionsMovable(False)
        queue_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in range(1, 7):
            queue_header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)

        self.approval_box.setStyleSheet(
            "QFrame#TransferApproval { background: #1a1111; border: 1px solid #7A1018; border-radius: 8px; }"
        )
        self.set_places([])
        self.set_local_dir(self._local_dir)
        self._sync_enabled()
        self.hide()

    # -- appearance --------------------------------------------------------
    def _buttons(self) -> tuple[GhostbloodStoneButton, ...]:
        return (
            self.send_button, self.get_button, self.refresh_button, self.more_button, self.clear_button,
            self.accept_button, self.decline_button,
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

    def _file_row(self, name: str, is_dir: bool, size: int, stamp: float, path: str = "") -> Row:
        row = Row(
            [name, "--" if is_dir else _size_text(size), _when_text(stamp)],
            Row.FOLDER if is_dir else Row.FILE,
            {0: name.casefold(), 1: size if size is not None else -1, 2: stamp or 0.0},
        )
        row.setIcon(0, self._icon_folder if is_dir else self._icon_file)
        row.path = path
        row.setToolTip(0, path or name)
        return row

    def _up_row(self) -> Row:
        row = Row(["..", "--", "--"], Row.UP)
        row.setIcon(0, self._icon_up)
        row.setData(0, Qt.ItemDataRole.UserRole + 1, "up")
        return row

    def _local_parts(self, folder: Path) -> list[tuple[str, object]]:
        parts: list[tuple[str, object]] = [("⌂", str(Path.home()))]
        current = Path(folder.anchor) if folder.anchor else Path("/")
        if folder.anchor:
            parts.append((folder.anchor.rstrip("\\/") or "/", str(current)))
        for name in folder.parts[1:] if folder.anchor else folder.parts:
            current = current / name
            parts.append((name, str(current)))
        return parts

    def _load_local(self) -> None:
        rows: list[Row] = []
        if self.local_source.currentData() == "recent":
            self.local_crumbs.set_parts([("Downloaded in this session", str(self._local_dir))])
            for raw in reversed(self._recent):
                path = Path(raw)
                if not path.exists():
                    continue
                try:
                    info = path.stat()
                except OSError:
                    continue
                row = self._file_row(path.name, path.is_dir(), info.st_size, info.st_mtime, str(path))
                if str(path) in self._sent:
                    row.setText(0, f"{path.name}   ✓ sent to {self._sent[str(path)]}")
                rows.append(row)
            self.local_list.fill(rows)
            if not rows:
                note = Row(["Nothing downloaded yet in this session.", "", ""], Row.FILE)
                note.setFlags(Qt.ItemFlag.NoItemFlags)
                self.local_list.addItem(note)
            self._sync_enabled()
            return
        folder = self._local_dir
        self.local_crumbs.set_parts(self._local_parts(folder))
        if folder.parent != folder or sys.platform == "win32":
            rows.append(self._up_row())
        try:
            entries = sorted(os.scandir(folder), key=lambda e: (not e.is_dir(follow_symlinks=False), e.name.casefold()))
        except OSError:
            entries = []
        for entry in entries[:MAX_LOCAL_ENTRIES]:
            if entry.name.startswith("."):
                continue
            try:
                is_dir = entry.is_dir()
                info = entry.stat()
            except OSError:
                continue
            rows.append(self._file_row(entry.name, is_dir, 0 if is_dir else info.st_size, info.st_mtime, entry.path))
        self.local_list.fill(rows)
        self._sync_enabled()

    def _open_local(self, item: QTreeWidgetItem) -> None:
        if item.data(0, Qt.ItemDataRole.UserRole + 1) == "up":
            parent = self._local_dir.parent
            if parent == self._local_dir and sys.platform == "win32":
                self._show_drives()
                return
            self.set_local_dir(parent, notify=True)
            return
        path = getattr(item, "path", "")
        if path and getattr(item, "rank", Row.FILE) == Row.FOLDER:
            self.set_local_dir(Path(path), notify=True)

    def _show_drives(self) -> None:
        rows = []
        for info in QDir.drives():
            row = self._file_row(info.absoluteFilePath(), True, 0, 0.0, info.absoluteFilePath())
            rows.append(row)
        self.local_crumbs.set_parts([("Drives", "")])
        self.local_list.fill(rows)

    def refresh_local(self) -> None:
        self._load_local()

    def selected_local(self) -> list[Path]:
        paths = [getattr(i, "path", "") for i in self.local_list.selectedItems()]
        return [Path(p) for p in paths if p]

    # -- right pane: nearby devices ---------------------------------------
    def set_devices(self, peers: list[DeviceInfo]) -> None:
        selected = self.selected_device()
        key = selected.fingerprint if selected else ""
        self._peers = list(peers)
        self.devices.blockSignals(True)
        rows: list[Row] = []
        for peer in self._peers:
            row = Row(
                [peer.alias, peer.address, peer.device_model or peer.device_type],
                Row.FILE,
                {0: peer.alias.casefold()},
            )
            row.setIcon(0, self._icon_device)
            row.fingerprint = peer.fingerprint
            rows.append(row)
        self.devices.fill(rows)
        for row in rows:
            if row.fingerprint == key:
                row.setSelected(True)
                self.devices.setCurrentItem(row)
        self.devices.blockSignals(False)
        self.empty_note.setVisible(not self._peers and self._mode == "nearby")
        self._sync_enabled()

    def device_count(self) -> int:
        return len(self._peers)

    def select_first(self) -> None:
        if self.devices.count():
            self.devices.setCurrentRow(0)
            first = self.devices.item(0)
            if first is not None:
                first.setSelected(True)

    def selected_device(self) -> DeviceInfo | None:
        item = self.devices.currentItem()
        if item is None or not item.isSelected():
            return None
        key = getattr(item, "fingerprint", "")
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

    def _mode_clicked(self, mode: str) -> None:
        if mode == "nearby":
            if self._mode != "nearby":
                self.select_place("nearby")
                self.place_changed.emit("nearby")
            return
        if not self._sites:
            self.nearby_button.setChecked(True)
            self.add_server_requested.emit()
            return
        known = {site.id for site in self._sites}
        target = self._last_server if self._last_server in known else self._sites[0].id
        if self._mode == "server" and self.current_place() == target:
            return
        self.select_place(target)
        self.place_changed.emit(target)

    def _place_activated(self, _index: int) -> None:
        data = self.place.currentData()
        if data == "add":
            self.select_place(self._last_place)
            self.add_server_requested.emit()
            return
        self._set_mode("nearby" if data == "nearby" else "server")
        self.place_changed.emit(str(data))

    def _set_mode(self, mode: str) -> None:
        self._mode = mode
        self._last_place = self.current_place()
        if mode == "server":
            self._last_server = self._last_place
        self.nearby_button.setChecked(mode == "nearby")
        self.server_button.setChecked(mode == "server")
        self.remote_list.clear()
        self.remote_crumbs.set_parts([])
        self.apply_scale(self._scale)
        self._sync_enabled()

    def set_listing(self, path: str, entries: list[RemoteEntry]) -> None:
        self._remote_path = path
        rows: list[Row] = []
        if path not in {"", "/"}:
            rows.append(self._up_row())
        for entry in entries:
            row = self._file_row(entry.name, entry.is_dir, entry.size, entry.modified, f"{path.rstrip('/')}/{entry.name}")
            row.entry = entry
            rows.append(row)
        self.remote_list.fill(rows)
        parts: list[tuple[str, object]] = [("⌂", "/")]
        current = ""
        for name in [p for p in path.split("/") if p]:
            current += "/" + name
            parts.append((name, current))
        self.remote_crumbs.set_parts(parts)
        self._sync_enabled()

    def selected_remote(self) -> list[RemoteEntry]:
        found = [getattr(i, "entry", None) for i in self.remote_list.selectedItems()]
        return [e for e in found if isinstance(e, RemoteEntry)]

    def _open_remote(self, item: QTreeWidgetItem) -> None:
        if item.data(0, Qt.ItemDataRole.UserRole + 1) == "up":
            parent = self._remote_path.rstrip("/").rpartition("/")[0] or "/"
            self.go_requested.emit(parent)
            return
        entry = getattr(item, "entry", None)
        if isinstance(entry, RemoteEntry) and entry.is_dir:
            self.go_requested.emit(f"{self._remote_path.rstrip('/')}/{entry.name}")

    # -- state ---------------------------------------------------------------
    def _receiving_changed(self, active: bool) -> None:
        self._show_receiving(active)
        self.receiving_toggled.emit(bool(active))

    def _show_receiving(self, active: bool) -> None:
        self.receive_badge.setVisible(bool(active))
        if self._mode == "nearby":
            self.get_button.setText("Stop receiving" if active else "← Receive")

    def set_receiving(self, active: bool) -> None:
        self.receive_toggle.blockSignals(True)
        self.receive_toggle.setChecked(bool(active))
        self.receive_toggle.blockSignals(False)
        self._show_receiving(active)

    def set_folder(self, folder: Path) -> None:
        self._receive_folder = str(folder)
        for widget in (self.receive_toggle, self.receive_label, self.get_button):
            widget.setToolTip(f"Received files are saved to {folder}")

    def set_unavailable(self, reason: str) -> None:
        """Transfer cannot run (a package is missing): turn its controls off."""
        self.setAcceptDrops(False)
        for widget in self.findChildren(QWidget):
            if isinstance(widget, (QPushButton, QComboBox)):
                widget.setEnabled(False)
        self.status.setToolTip(reason)

    def set_status(self, text: str) -> None:
        self.status.setText(text)
        self.status.setToolTip(text)

    def show_approval(self, who: str, what: str) -> None:
        self.approval_label.setText(f"{who} wants to send you {what}.")
        self.approval_box.show()
        self.approval_box.raise_()
        self.apply_scale(self._scale)

    def hide_approval(self) -> None:
        self.approval_box.hide()

    def approval_visible(self) -> bool:
        return not self.approval_box.isHidden()

    def _sync_enabled(self) -> None:
        local = bool(self.selected_local())
        if self._mode == "nearby":
            self.send_button.setEnabled(local and self.selected_device() is not None)
            self.get_button.setEnabled(True)
        else:
            self.send_button.setEnabled(local)
            self.get_button.setEnabled(bool(self.selected_remote()))

    # -- queue ---------------------------------------------------------------
    def queue_count(self) -> int:
        return len(self._queue)

    def queue_rows(self) -> list[dict]:
        return [dict(info, key=key) for key, info in self._queue.items()]

    def _bar(self) -> QProgressBar:
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setTextVisible(True)
        bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bar.setFormat("%p%")
        bar.setStyleSheet(
            "QProgressBar { background: #2A2020; border: 0; border-radius: 4px; color: #FFF8F2; "
            "font-family: Georgia; font-size: 9px; } "
            "QProgressBar::chunk { background: %s; border-radius: 4px; }" % RED
        )
        return bar

    def _cancel_widget(self, key: str) -> QPushButton:
        button = QPushButton("✕")
        button.setFlat(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip("Stop this transfer")
        button.setStyleSheet(
            "QPushButton { color: %s; background: transparent; border: 0; font-size: 12px; } "
            "QPushButton:hover { color: #FFF8F2; }" % MUTED
        )
        button.clicked.connect(lambda _c=False, k=key: self._queue_x(k))
        return button

    def _queue_x(self, key: str) -> None:
        info = self._queue.get(key)
        if info is None:
            return
        if info["state"] == "active":
            self.cancel_requested.emit()
        else:
            self._remove_queue_row(key)

    def _remove_queue_row(self, key: str) -> None:
        info = self._queue.pop(key, None)
        if info is not None:
            index = self.queue_list.indexOfTopLevelItem(info["row"])
            if index >= 0:
                self.queue_list.takeTopLevelItem(index)
        self._queue_changed()

    def _queue_changed(self) -> None:
        self.queue_title.setText(f"Transfer Queue ({len(self._queue)})")

    def _set_queue_state(self, key: str, state: str, status: str) -> None:
        info = self._queue[key]
        info["state"], info["status"] = state, status
        row = info["row"]
        row.setText(5, status)
        colour = {"active": RED, "done": GREEN, "failed": AMBER}.get(state, MUTED)
        row.setForeground(5, QColor(colour))
        row.setToolTip(5, status)
        if state == "done":
            info["bar"].setValue(100)
        info["x"].setToolTip("Stop this transfer" if state == "active" else "Remove from the list")

    def queue_progress(self, direction: str, who: str, name: str, done: int, total: int,
                       where: str = "", key_name: str = "") -> None:
        """One file moving. direction is "to" or "from"; who is the device or server.

        key_name keeps one row for a whole operation whose current file changes (servers).
        """
        key = f"{direction}:{who}:{key_name or name}"
        info = self._queue.get(key)
        if info is None or info["state"] != "active":
            if info is not None:
                self._remove_queue_row(key)
            where = where or ("LocalSend" if self._mode == "nearby" else who)
            row = Row([name, "", where, _size_text(total) if total > 0 else "", "", "", ""], Row.FILE)
            arrow, colour = ("→ To", RED) if direction == "to" else ("← From", "#7FC8E8")
            row.setText(1, f"{arrow} {who}")
            row.setForeground(1, QColor(colour))
            row.setIcon(0, self._icon_file)
            row.setSizeHint(0, QSize(0, round(21 * self._scale)))
            self.queue_list.addTopLevelItem(row)
            bar, x = self._bar(), self._cancel_widget(key)
            self.queue_list.setItemWidget(row, 4, bar)
            self.queue_list.setItemWidget(row, 6, x)
            self._queue[key] = info = {
                "row": row, "bar": bar, "x": x, "direction": direction, "who": who, "name": name,
                "state": "active", "status": "", "percent": 0,
            }
            self._trim_queue()
            self._queue_changed()
            self.queue_list.scrollToBottom()
        if info["name"] != name:
            info["name"] = name
            info["row"].setText(0, name)
        percent = 0 if total <= 0 else max(0, min(100, int(100 * done / total)))
        info["percent"] = percent
        info["bar"].setValue(percent)
        if total > 0 and done >= total:
            self._set_queue_state(key, "done", "Completed")
        else:
            self._set_queue_state(key, "active", "Transferring...")

    def queue_finish(self, who: str, ok: bool, message: str) -> None:
        """A transfer with this device or server ended; whatever was still moving did not finish."""
        for key, info in list(self._queue.items()):
            if info["who"] == who and info["state"] == "active":
                if ok:
                    self._set_queue_state(key, "done", "Completed")
                else:
                    cancelled = "cancel" in message.lower()
                    self._set_queue_state(key, "failed", "Cancelled" if cancelled else "Failed")
                    info["row"].setToolTip(5, message)

    def clear_completed(self) -> None:
        for key, info in list(self._queue.items()):
            if info["state"] != "active":
                self._remove_queue_row(key)

    def _trim_queue(self) -> None:
        while len(self._queue) > MAX_QUEUE_ROWS:
            old = next((k for k, i in self._queue.items() if i["state"] != "active"), None)
            if old is None:
                break
            self._remove_queue_row(old)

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
            self.upload_requested.emit(list(paths), self._conflict)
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

    def _get_clicked(self) -> None:
        if self._mode == "nearby":
            self.receive_toggle.setChecked(not self.receive_toggle.isChecked())
        else:
            self._download()

    def _download(self) -> None:
        entries = self.selected_remote()
        if entries:
            self.download_requested.emit(entries, self._conflict)

    def _refresh(self) -> None:
        self._load_local()
        self.refresh_requested.emit()

    def _choose_folder(self) -> None:
        name = QFileDialog.getExistingDirectory(self, "Choose where received files are saved", self._receive_folder)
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
            exists = menu.addMenu("If a file already exists")
            for label, rule in (("Keep both", "rename"), ("Replace it", "overwrite"),
                                ("Skip it", "skip"), ("Replace if newer", "newer")):
                action = exists.addAction(label)
                action.setCheckable(True)
                action.setChecked(self._conflict == rule)
                action.triggered.connect(lambda _c=False, r=rule: setattr(self, "_conflict", r))
        menu.addSeparator()
        menu.addAction("Choose receive folder...").triggered.connect(lambda _c=False: self._choose_folder())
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
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor("#4A3A3A"), 1))
        painter.setBrush(QColor(12, 9, 9, 175))
        radius = 8 * self._scale
        for frame in self._frames:
            painter.drawRoundedRect(QRectF(frame).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

    def _style_table(self, table: QTreeWidget, scale: float) -> None:
        px = max(9, round(11 * scale))
        table.setStyleSheet(
            "QTreeWidget { background: rgba(10,8,8,170); color: %s; border: 1px solid #3A2C2C; "
            "font-family: Georgia; font-size: %dpx; outline: 0; } "
            "QTreeWidget::item { padding: 0 2px; } "
            "QTreeWidget::item:selected { background: #5A0E14; color: #FFF8F2; } "
            "QHeaderView::section { background: #1B1414; color: %s; border: 0; "
            "border-right: 1px solid #3A2C2C; padding: 1px 5px; font-family: Georgia; font-size: %dpx; } "
            "QScrollBar:vertical { background: #120D0D; width: %dpx; margin: 0; } "
            "QScrollBar::handle:vertical { background: #6A3A3A; border-radius: 3px; min-height: 16px; } "
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; } "
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }"
            % (TEXT, px, MUTED, max(8, round(10 * scale)), max(7, round(9 * scale)))
        )
        table.setIconSize(QSize(max(10, round(14 * scale)), max(10, round(14 * scale))))

    def apply_scale(self, scale: float) -> None:
        self._scale = s = max(0.5, float(scale))
        w, h = self.width(), self.height()
        server = self._mode == "server"

        def S(value: float) -> int:
            return round(value * s)

        # text and widget styles
        for label, px, colour in (
            (self.receive_label, 10, MUTED), (self.approval_label, 12, TEXT), (self.status, 11, MUTED),
            (self.empty_note, 12, MUTED), (self.hint, 11, MUTED), (self.queue_title, 14, TEXT),
        ):
            label.setStyleSheet(
                f"color: {colour}; background: transparent; font-family: Georgia; font-size: {max(8, S(px))}px;"
            )
        self.receive_badge.setStyleSheet(
            "color: #FFF8F2; background: #7A1018; border-radius: 4px; padding: 1px 7px; "
            f"font-family: Georgia; font-size: {max(9, S(11))}px;"
        )
        combo_style = (
            "QComboBox { background: #120d0d; color: #F1EAE4; border: 1px solid #4A3A3A; border-radius: 6px; "
            f"padding: 2px 8px; font-family: Georgia; font-size: {max(10, S(13))}px; }}"
            "QComboBox QAbstractItemView { background: #120d0d; color: #F1EAE4; selection-background-color: #5A0E14; }"
        )
        for combo in (self.local_source, self.place, self.trust_combo):
            combo.setStyleSheet(combo_style)
        mode_style = (
            "QPushButton { background: #120d0d; color: #C9C0B9; border: 1px solid #4A3A3A; border-radius: 6px; "
            f"font-family: Georgia; font-size: {max(10, S(13))}px; }}"
            "QPushButton:hover { color: #FFF8F2; }"
            "QPushButton:checked { background: #7A1018; color: #FFF8F2; border-color: #A32A34; }"
        )
        for button in (self.nearby_button, self.server_button):
            button.setStyleSheet(mode_style)
        for table in (self.local_list, self.devices, self.remote_list, self.queue_list):
            self._style_table(table, s)
        for table in (self.local_list, self.devices, self.remote_list):
            table.row_height = S(21)
        for button in self._buttons():
            button.set_visual_scale(s)
        self.receive_toggle.set_visual_scale(s)
        self.local_crumbs.set_scale(s)
        self.remote_crumbs.set_scale(s)

        # what shows in each mode
        self.send_button.setText("Upload →" if server else "Send →")
        self.get_button.setText("← Download" if server else ("Stop receiving" if self.receive_toggle.isChecked() else "← Receive"))
        for widget in (self.remote_list, self.place, self.remote_crumbs):
            widget.setVisible(server)
        for widget in (self.devices, self.hint, self.receive_toggle, self.receive_label):
            widget.setVisible(not server)
        self.receive_badge.setVisible(self.receive_toggle.isChecked())
        self.empty_note.setVisible(not server and not self._peers)

        # geometry
        m, gap, center = S(10), S(8), S(108)
        pane = (w - 2 * m - 2 * gap - center) // 2
        left_x, cx = m, m + pane + gap
        right_x = cx + center + gap
        row_h = S(26)
        top = S(8)
        crumb_y = top + row_h + S(4)
        crumb_h = S(20)
        table_y = crumb_y + crumb_h + S(4)
        tables_bottom = S(206)
        table_h = tables_bottom - table_y
        pane_frame_y, pane_frame_h = S(4), tables_bottom + S(4) - S(4)
        queue_y = tables_bottom + S(12)
        queue_h = h - queue_y - S(6)
        self._frames = [
            QRect(left_x - S(4), pane_frame_y, pane + S(8), pane_frame_h),
            QRect(right_x - S(4), pane_frame_y, pane + S(8), pane_frame_h),
            QRect(m - S(4), queue_y, w - 2 * m + S(8), queue_h),
        ]

        self.local_source.setGeometry(left_x, top, pane, row_h)
        self.local_crumbs.setGeometry(left_x + S(2), crumb_y, pane - S(4), crumb_h)
        self.local_list.setGeometry(left_x, table_y, pane, table_h)
        half = (pane - S(6)) // 2
        self.nearby_button.setGeometry(right_x, top, half, row_h)
        self.server_button.setGeometry(right_x + half + S(6), top, pane - half - S(6), row_h)
        self.place.setGeometry(right_x, crumb_y - S(2), pane, S(24))
        self.hint.setGeometry(right_x + S(4), crumb_y, pane - S(8), crumb_h)
        server_crumb_y = crumb_y - S(2) + S(24) + S(3)
        self.remote_crumbs.setGeometry(right_x + S(2), server_crumb_y, pane - S(4), crumb_h)
        if server:
            remote_y = server_crumb_y + crumb_h + S(4)
            self.remote_list.setGeometry(right_x, remote_y, pane, tables_bottom - remote_y)
        self.devices.setGeometry(right_x, table_y, pane, table_h)
        self.empty_note.setGeometry(right_x + S(14), table_y + S(34), pane - S(28), S(80))
        self.empty_note.setText(
            "No devices found yet. Open Ghostblood or LocalSend on another device on this "
            "network, then press Refresh."
        )
        for table in (self.local_list, self.devices, self.remote_list):
            header = table.header()
            header.setFixedHeight(S(20))
            if table is self.devices:
                header.resizeSection(1, S(92))
                header.resizeSection(2, S(60))
            else:
                header.resizeSection(1, S(54))
                header.resizeSection(2, S(100))

        # between the panes
        bh = S(26)
        self.receive_badge.setGeometry(cx + S(10), top + S(4), center - S(20), S(20))
        first = top + row_h + S(4)
        self.send_button.setGeometry(cx, first, center, bh)
        self.get_button.setGeometry(cx, first + S(30), center, bh)
        self.receive_toggle.setGeometry(cx + S(2), first + S(70), S(38), S(22))
        self.receive_label.setGeometry(cx + S(44), first + S(62), center - S(44), S(40))
        self.refresh_button.setGeometry(cx, tables_bottom - S(56), center, bh)
        self.more_button.setGeometry(cx, tables_bottom - S(26), center, bh)

        # approval card over the tables
        box_w, box_h = min(w - 2 * m, S(470)), S(100)
        self.approval_box.setGeometry((w - box_w) // 2, table_y + S(10), box_w, box_h)
        self.approval_label.setGeometry(S(12), S(8), box_w - S(24), S(36))
        self.trust_combo.setGeometry(S(12), box_h - S(32), box_w - S(190), S(24))
        self.accept_button.setGeometry(box_w - S(172), box_h - S(36), S(78), S(28))
        self.decline_button.setGeometry(box_w - S(90), box_h - S(36), S(78), S(28))

        # queue
        self.queue_title.setGeometry(m + S(6), queue_y + S(4), S(190), S(22))
        self.status.setGeometry(m + S(196), queue_y + S(4), w - 2 * m - S(196) - S(130), S(22))
        self.clear_button.setGeometry(w - m - S(122), queue_y + S(4), S(118), S(24))
        queue_table_y = queue_y + S(30)
        self.queue_list.setGeometry(m + S(2), queue_table_y, w - 2 * m - S(4), queue_y + queue_h - queue_table_y - S(4))
        header = self.queue_list.header()
        header.setFixedHeight(S(18))
        widths = (None, 100, 96, 52, 92, 100, 24)
        for column, width in enumerate(widths):
            if width is not None:
                header.resizeSection(column, S(width))
        for info in self._queue.values():
            info["row"].setSizeHint(0, QSize(0, S(21)))
        self.update()
