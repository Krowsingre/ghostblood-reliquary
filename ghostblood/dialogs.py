from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)


@dataclass(frozen=True)
class RedownloadOptions:
    mode: str
    quality: str
    destination: Path


class CustomRedownloadDialog(QDialog):
    def __init__(self, record: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ProfileDialog")
        self.setWindowTitle("Custom Redownload")
        self.setModal(True)
        self.setMinimumWidth(430)
        self.result_options: RedownloadOptions | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 20)
        root.setSpacing(12)

        heading = QLabel("Custom Redownload")
        heading.setObjectName("DialogHeading")
        root.addWidget(heading)

        url = QLabel(str(record.get("url", "")))
        url.setObjectName("PageDescription")
        url.setWordWrap(True)
        url.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(url)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(18)
        self.audio_radio = QRadioButton("Audio")
        self.video_radio = QRadioButton("Video")
        group = QButtonGroup(self)
        group.setExclusive(True)
        group.addButton(self.audio_radio)
        group.addButton(self.video_radio)
        if str(record.get("mode", "video")).lower() == "audio":
            self.audio_radio.setChecked(True)
        else:
            self.video_radio.setChecked(True)
        mode_row.addWidget(self.audio_radio)
        mode_row.addWidget(self.video_radio)
        mode_row.addStretch(1)
        root.addLayout(mode_row)

        quality_label = QLabel("Download quality")
        quality_label.setObjectName("FieldLabel")
        root.addWidget(quality_label)
        self.quality_combo = QComboBox()
        self.quality_combo.setObjectName("SettingsCombo")
        self.quality_combo.addItems(["Lowest", "Low", "Medium", "High", "Highest"])
        quality = str(record.get("quality", "Highest"))
        index = self.quality_combo.findText(quality)
        self.quality_combo.setCurrentIndex(index if index >= 0 else 4)
        root.addWidget(self.quality_combo)

        destination_label = QLabel("Download folder")
        destination_label.setObjectName("FieldLabel")
        root.addWidget(destination_label)
        destination_row = QHBoxLayout()
        destination_row.setSpacing(8)
        self.destination_edit = QLineEdit(str(record.get("destination", "")))
        self.destination_edit.setObjectName("SettingsInput")
        browse = QPushButton("Browse")
        browse.setObjectName("SecondaryButton")
        browse.clicked.connect(self._browse)
        destination_row.addWidget(self.destination_edit, 1)
        destination_row.addWidget(browse)
        root.addLayout(destination_row)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("SecondaryButton")
        cancel.clicked.connect(self.reject)
        start = QPushButton("Redownload")
        start.setObjectName("PrimaryButton")
        start.clicked.connect(self._accept_options)
        buttons.addWidget(cancel)
        buttons.addWidget(start)
        root.addLayout(buttons)

    def _browse(self) -> None:
        start = self.destination_edit.text().strip() or str(Path.home() / "Downloads")
        selected = QFileDialog.getExistingDirectory(self, "Choose Download Folder", start)
        if selected:
            self.destination_edit.setText(selected)

    def _accept_options(self) -> None:
        destination_text = self.destination_edit.text().strip()
        if not destination_text:
            return
        self.result_options = RedownloadOptions(
            mode="audio" if self.audio_radio.isChecked() else "video",
            quality=self.quality_combo.currentText(),
            destination=Path(destination_text),
        )
        self.accept()
