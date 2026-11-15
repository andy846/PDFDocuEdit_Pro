"""Native profile editor over the existing AFP profile schema; engine validates saves."""
import copy
import json
from pathlib import Path

from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .snapshot import local_file


class ProfileDialog(QDialog):
    def __init__(self, workspace):
        super().__init__(workspace)
        self.workspace = workspace
        self.setWindowTitle("AFP printer profiles")
        self.resize(1040, 720)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("AFP printer profiles map media names to paper stock and trays.\nThey do not authorize production or verify a physical printer."))
        splitter = QSplitter()
        self.library = QListWidget()
        splitter.addWidget(self.library)
        self.tabs = QTabWidget()
        form = QWidget()
        fields = QVBoxLayout(form)
        metadata = QFormLayout()
        self.name, self.filename = QLineEdit(), QLineEdit()
        metadata.addRow("Profile name", self.name)
        metadata.addRow("Library file name", self.filename)
        fields.addLayout(metadata)
        self.mapping = QTableWidget(0, 6)
        self.mapping.setHorizontalHeaderLabels(["Media map", "Paper stock", "Tray", "Width mm", "Height mm", "Printing mode"])
        self.mapping.horizontalHeader().setStretchLastSection(True)
        fields.addWidget(self.mapping)
        row = QHBoxLayout()
        add, remove = QPushButton("Add media mapping"), QPushButton("Remove selected mapping")
        add.clicked.connect(lambda: self.mapping.insertRow(self.mapping.rowCount()))
        remove.clicked.connect(lambda: self.mapping.removeRow(self.mapping.currentRow()))
        row.addWidget(add)
        row.addWidget(remove)
        fields.addLayout(row)
        fields.addWidget(QLabel("Printing mode: unknown / simplex / duplex-long-edge / duplex-short-edge.\nEmpty paper dimensions mean Not Available."))
        self.tabs.addTab(form, "Media & printer")
        self.rules = QPlainTextEdit()
        self.rules.setAccessibleName("Advanced AFP profile rules JSON")
        self.tabs.addTab(self.rules, "Advanced rules")
        splitter.addWidget(self.tabs)
        splitter.setSizes([210, 780])
        layout.addWidget(splitter, 1)
        self.status = QLabel("Profiles are validated by the AFP engine before saving and applying.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        for label, callback in (("New", lambda: self.load({"schema_version": "1.0", "printer_profile": "New profile", "media_maps": {}, "rules": []})),
                                ("Import…", self.import_profile)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        buttons.addStretch()
        self.save = QPushButton("Save & Apply")
        self.save.clicked.connect(self.apply)
        buttons.addWidget(self.save)
        close = QPushButton("Close")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        directory = workspace.profile_directory
        if directory.is_dir():
            for path in sorted(directory.glob("*.json"))[:500]:
                self.library.addItem(path.stem)
        self.library.currentTextChanged.connect(self.select)
        self.load({"schema_version": "1.0", "printer_profile": "New profile", "media_maps": {}, "rules": []})

    def load(self, data):
        if not isinstance(data, dict) or not isinstance(data.get("media_maps", {}), dict):
            raise ValueError("Invalid AFP profile.")
        if len(data.get("media_maps", {})) > 256:
            raise ValueError("This native editor supports up to 256 mappings; the original profile was not changed.")
        self.original = copy.deepcopy(data)
        self.name.setText(data.get("printer_profile", ""))
        self.filename.setText("New profile")
        self.mapping.setRowCount(0)
        for key, value in data.get("media_maps", {}).items():
            row = self.mapping.rowCount()
            self.mapping.insertRow(row)
            values = [key, value.get("stock_name", ""), value.get("tray", ""),
                      value.get("paper_size", {}).get("width_mm", ""), value.get("paper_size", {}).get("height_mm", ""), value.get("duplex", "unknown")]
            for column, text in enumerate(values):
                self.mapping.setItem(row, column, QTableWidgetItem(str(text)))
        self.rules.setPlainText(json.dumps(data.get("rules", []), ensure_ascii=False, indent=2))

    def select(self, name):
        if not name:
            return
        try:
            self.load(self.read(self.workspace.profile_directory / (name + ".json")))
            self.filename.setText(name)
        except (ValueError, OSError, TypeError, AttributeError) as error:
            self.status.setText(str(error))

    @staticmethod
    def read(path):
        path = local_file(path)
        if path.stat().st_size > 1024 * 1024:
            raise ValueError("AFP profile exceeds the 1 MiB limit.")
        return json.loads(path.read_text(encoding="utf-8"))

    def import_profile(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import AFP printer profile", "", "AFP printer profile (*.json)")
        if path:
            try:
                self.load(self.read(path))
                self.filename.setText(Path(path).stem)
            except (ValueError, OSError, TypeError, AttributeError) as error:
                self.status.setText(str(error))

    def apply(self):
        try:
            data = copy.deepcopy(self.original)
            data["printer_profile"] = self.name.text().strip()
            data["media_maps"] = {}
            data["rules"] = json.loads(self.rules.toPlainText())
            for row in range(self.mapping.rowCount()):
                values = [self.mapping.item(row, column).text().strip() if self.mapping.item(row, column) else "" for column in range(6)]
                key, stock, tray, width, height, duplex = values
                if key in data["media_maps"] or not key:
                    raise ValueError("Each media mapping needs a different name.")
                value = {"stock_name": stock, "duplex": duplex or "unknown"}
                if tray:
                    value["tray"] = tray
                if width or height:
                    value["paper_size"] = {"width_mm": float(width), "height_mm": float(height)}
                data["media_maps"][key] = value
            target = self.workspace.profile_directory / (self.filename.text() + ".json")
            overwrite = target.exists()
            if overwrite and QMessageBox.question(self, "Replace AFP profile", "Replace this saved AFP profile?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            self.workspace.apply_profile(data, save_name=self.filename.text(), overwrite=overwrite, dialog=self)
            self.status.setText("Checking profile and saving…")
            self.save.setEnabled(False)
        except (ValueError, TypeError) as error:
            self.status.setText(str(error))
