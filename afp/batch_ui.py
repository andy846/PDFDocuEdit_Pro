"""Modeless batch tools with shared source, output and results controls."""
from collections import Counter
from pathlib import Path
from threading import Event

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from styles.tokens import S

from .batch_job import BatchReport, _Background
from .batch_report import enumerate_sources
from .models import Rows
from .snapshot import capture_signatures


class BatchDialog(QDialog):
    title = "Batch AFP Report"
    start_label = "Generate Excel report"
    output_label = "Excel report (required)"
    initial_status = ""
    active_status = "Processing"
    job_class = BatchReport
    columns = (("File", "filename"), ("Result", "status"), ("Source pages", "pages"), ("Groups", "groups"),
               ("Sheets", "sheets"), ("Details", "note"))

    def __init__(self, host):
        super().__init__(host)
        self.setWindowTitle(self.title)
        available = self.screen().availableGeometry()
        self.resize(min(900, available.width() * 94 // 100), min(610, available.height() * 92 // 100))
        self.host = host
        self.job = self.job_class(host.supervisor, self)
        self.job.progress.connect(self._progress)
        self.job.finished.connect(self._finished)
        self.form_defs = ()

        layout = QVBoxLayout(self)
        layout.setSpacing(S.SM)
        self.setup = QScrollArea()
        self.setup.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setup.setWidgetResizable(True)
        settings = self.settings = QWidget()
        self.setup.setWidget(settings)
        form = QFormLayout(settings)
        form.setContentsMargins(0, 0, 0, 0)
        form.setVerticalSpacing(S.XS)
        self.folder, self.folder_button, _ = self.path_row(form, "Source folder (required)", self._choose_folder)
        self._add_output(form)
        self.source_options = QPushButton("Source options")
        self.source_options.setCheckable(True)
        form.addRow(self.source_options)
        advanced = QWidget()
        advanced_form = QFormLayout(advanced)
        advanced_form.setContentsMargins(0, 0, 0, 0)
        self.framing = QComboBox()
        for name, value in (("Auto detect", "auto"), ("Standard", "standard"), ("RDW (unspanned)", "rdw")):
            self.framing.addItem(name, value)
        format_label = QLabel("Input format")
        format_label.setBuddy(self.framing)
        advanced_form.addRow(format_label, self.framing)
        self.forms_status = QLineEdit("Optional")
        self.forms_status.setReadOnly(True)
        self.forms_button = QPushButton("Browse…")
        self.forms_button.setAccessibleName("Choose external FormDefs")
        self.forms_button.clicked.connect(self._choose_forms)
        forms = QHBoxLayout()
        forms.addWidget(self.forms_status, 1)
        forms.addWidget(self.forms_button)
        advanced_form.addRow("External FormDefs", forms)
        form.addRow(advanced)
        advanced.hide()
        self.source_options.toggled.connect(advanced.setVisible)
        self.source_options.toggled.connect(self._fit_setup)
        layout.addWidget(self.setup)

        self.source_status = QLabel("Choose a source folder to list its AFP files.")
        self.source_status.setTextFormat(Qt.TextFormat.PlainText)
        self.source_status.setWordWrap(True)
        layout.addWidget(self.source_status)
        self.files = Rows(self.columns, self)
        self.results = QTableView()
        self.results.setAccessibleName("AFP batch results")
        self.results.setModel(self.files)
        self.results.setAlternatingRowColors(True)
        self.results.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.results.verticalHeader().hide()
        self.results.verticalHeader().setDefaultSectionSize(max(24, self.fontMetrics().height() + 8))
        self.results.horizontalHeader().setStretchLastSection(True)
        self.results.setColumnWidth(0, 175)
        self.results.setColumnWidth(1, 115)
        for index in range(2, len(self.columns) - 1):
            self.results.setColumnWidth(index, 83)
        self.results.selectionModel().currentChanged.connect(self._show_details)
        self.job.sources_ready.connect(self._sources_ready)
        self.job.file_progress.connect(self._file_progress)
        self.job.row_added.connect(self._file_finished)
        layout.addWidget(self.results, 1)
        self.detail = QLineEdit(readOnly=True)
        self.detail.setAccessibleName("Selected AFP batch result details or output path")
        self.detail.setPlaceholderText("Select a file to view its details or output path")
        layout.addWidget(self.detail)

        self.status = QLabel(self.initial_status)
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.hide()
        layout.addWidget(self.progress)
        buttons = QHBoxLayout()
        buttons.addStretch()
        self.start_button = QPushButton(self.start_label)
        self.start_button.clicked.connect(self._start)
        buttons.addWidget(self.start_button)
        self.cancel_button = QPushButton("Cancel batch")
        self.cancel_button.clicked.connect(self.job.cancel)
        self.cancel_button.hide()
        buttons.addWidget(self.cancel_button)
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.reject)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)
        self._inventory_cancel = Event()
        self._inventory_timer = QTimer(self, singleShot=True, interval=180)
        self._inventory_timer.timeout.connect(self._inventory)
        self.folder.textChanged.connect(self._queue_inventory)
        self._fit_setup()

    def _queue_inventory(self):
        self._inventory_cancel.set()
        self._inventory_timer.stop()
        if self.job.busy:
            return
        self.files.replace([])
        self.detail.clear()
        if self.folder.text().strip():
            self.source_status.setText("Looking for AFP files…")
            self._inventory_timer.start()
        else:
            self.source_status.setText("Choose a source folder to list its AFP files.")

    def _inventory(self):
        folder, forms = self.folder.text().strip(), self.form_defs
        cancelled = self._inventory_cancel = Event()

        def check():
            if cancelled.is_set():
                raise InterruptedError("AFP file listing cancelled.")

        def scan():
            sources, _ = enumerate_sources(folder, forms, check)
            return self._source_rows(sources, "Found")

        def show(rows, error):
            if cancelled.is_set() or self.job.busy:
                return
            if error:
                self.source_status.setText(f"Could not list AFP files · {error}")
                return
            self._show_source_count(len(rows))
            self.files.replace(rows)

        self.job.supervisor.pool.start(_Background(scan, show, self))

    @staticmethod
    def _source_rows(sources, status):
        return [
            {"filename": path.name, "status": status if signature else "Unavailable",
             "note": str(path) if signature else "The source file could not be verified."}
            for path, signature in sources
        ]

    def _sources_ready(self, sources):
        rows = self._source_rows(sources, "Queued")
        previous = self.files.rows
        self._show_source_count(len(rows))
        if len(previous) == len(rows) and all(old["filename"] == new["filename"]
                                             for old, new in zip(previous, rows, strict=True)):
            self._update_results(0, rows)
            return
        selected = self.results.currentIndex()
        name = previous[selected.row()]["filename"] if selected.isValid() else None
        self.files.replace(rows)
        for index, row in enumerate(rows):
            if row["filename"] == name:
                self.results.selectRow(index)
                break

    def _update_results(self, start, rows):
        self.files.update_rows(start, rows)
        selected = self.results.currentIndex()
        if start <= selected.row() < start + len(rows):
            self._show_details(selected)

    def _file_progress(self, index, message):
        row = self.files.rows[index]
        self._update_results(index, [{**row, "status": self.active_status, "note": message}])

    def _file_finished(self, index, row):
        self._update_results(index, [row])

    def _show_source_count(self, count):
        suffix = "file found" if count == 1 else "files found"
        self.source_status.setText(f"{count:,} AFP {suffix}")

    @staticmethod
    def path_row(form, name, browse):
        field = QLineEdit()
        button = QPushButton("Browse…")
        button.setAccessibleName(f"Choose {name.removesuffix(' (required)').lower()}")
        button.clicked.connect(browse)
        wrapper = QWidget()
        row = QHBoxLayout(wrapper)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(field, 1)
        row.addWidget(button)
        label = QLabel(name)
        label.setBuddy(field)
        form.addRow(label, wrapper)
        return field, button, wrapper

    def _fit_setup(self):
        self.settings.layout().activate()
        self.setup.setFixedHeight(min(self.settings.sizeHint().height(), 235))

    def _add_output(self, form):
        self.output_path, self.output_button, _ = self.path_row(form, self.output_label, self._choose_output)

    def _choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose folder with AFP documents", self.folder.text())
        if folder == self.folder.text():
            self._queue_inventory()
        elif folder:
            self.folder.setText(folder)

    def _choose_output(self):
        initial = self.output_path.text() or str(Path(self.folder.text()) / "AFP Batch Report.xlsx")
        target, _ = QFileDialog.getSaveFileName(
            self, "Save AFP batch report", initial, "Excel report (*.xlsx)",
            options=QFileDialog.Option.DontConfirmOverwrite,
        )
        if target:
            self.output_path.setText(target)

    def _choose_forms(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Select shared external FormDefs", self.folder.text(), "AFP resources (*.afp *.fdef);;All files (*)"
        )
        if len(paths) > 16:
            self.status.setText("Choose at most sixteen FormDefs.")
            return
        self.form_defs = tuple(paths)
        self.forms_status.setText(f"{len(paths)} selected" if paths else "Optional")
        self.forms_status.setToolTip("\n".join(paths))
        self._queue_inventory()

    def _required_fields(self):
        return ((self.folder, "Choose a source folder containing AFP files."),
                (self.output_path, "Choose where to save the Excel report."))

    def _start(self):
        if self.job.busy:
            return
        for field, message in self._required_fields():
            if not field.text().strip():
                self.status.setText(message)
                field.setFocus()
                return
        options = {"input_format": self.framing.currentData(), "form_defs": self.form_defs}
        try:
            if not self._start_job(self.folder.text().strip(), self.output_path.text().strip(), options):
                return
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
            return
        self._inventory_timer.stop()
        self._inventory_cancel.set()
        if not self.files.rows:
            self.source_status.setText("Checking the source folder…")
        self._update_results(0, [
            {"filename": row["filename"], "status": "Queued", "note": "Checking the source folder."}
            for row in self.files.rows
        ])
        self._controls(True)
        self.host.activityChanged.emit()

    def _start_job(self, folder, target, options):
        target = Path(target).with_suffix(".xlsx")
        signature = capture_signatures((target,)) if target.exists() else ()
        if signature and QMessageBox.question(
            self, "Replace AFP batch report", "Replace the existing Excel report?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return False
        self.job.start(folder, target, options, bool(signature), replacement_signature=signature)
        return True

    def _controls(self, running):
        self.settings.setEnabled(not running)
        self.start_button.setEnabled(not running)
        self.progress.setVisible(running)
        self.cancel_button.setVisible(running)

    def _progress(self, done, total, status):
        self.status.setText(f"{status} · {done:,} / {total:,} files finished" if total else status)
        self.progress.setRange(0, total)
        self.progress.setValue(done)

    def _show_details(self, index):
        note = self.files.rows[index.row()].get("note", "") if index.isValid() else ""
        if self.detail.text() != note:
            self.detail.setText(note)
            self.detail.setToolTip(note)

    def _finished(self, ok, message):
        self._controls(False)
        counts = Counter(row["status"] for row in self.job.rows)
        failed = counts["Failed"] + counts["Blocked"]
        successful = sum(counts.values()) - failed - counts["Skipped"] - counts["Cancelled"]
        cancelled = counts["Cancelled"] + self.job.unstarted_cancelled
        summary = (f"{successful:,} processed · {counts['Skipped']:,} skipped · "
                   f"{failed:,} failed · {cancelled:,} cancelled")
        headline = self._finish_message(ok, message)
        if self.job.unstarted_cancelled:
            start = len(self.job.rows)
            self._update_results(start, [
                {**row, "status": "Cancelled", "note": "The batch was cancelled before this file started."}
                for row in self.files.rows[start:]
            ])
        elif not self.job.sources:
            if self.files.rows:
                self._show_source_count(self.files.rowCount())
                self._update_results(0, [
                    {**row, "status": "Not started", "note": message} for row in self.files.rows
                ])
            else:
                self._queue_inventory()
        self.status.setText(f"{headline}\n{summary}" if self.job.rows or cancelled else headline)
        self.status.setToolTip(self.status.text())
        self.host.activityChanged.emit()

    def _finish_message(self, ok, message):
        return message if ok else "Report not saved · " + message

    def reject(self):
        if self.job.busy:
            self.hide()
        else:
            super().reject()
