"""Format options for the shared AFP batch dialog."""
from PyQt6.QtWidgets import QComboBox, QFileDialog, QLabel

from .batch_pdf_job import BatchPdf
from .batch_ui import BatchDialog


class BatchPdfDialog(BatchDialog):
    title = "Convert AFP to PDF"
    start_label = "Convert AFP files"
    output_label = "Output folder (required)"
    initial_status = "The Canon press profile maps AFP paper settings to the JDF."
    active_status = "Converting"
    job_class = BatchPdf
    columns = (("File", "filename"), ("Result", "status"), ("PDF pages", "pages"), ("Sheets", "sheets"),
               ("Details / output path", "note"))

    def _add_output(self, form):
        self.output_mode = QComboBox()
        self.output_mode.addItem("PDF + Canon JDF", "jdf")
        self.output_mode.addItem("PDF only", "pdf")
        mode_label = QLabel("Output format")
        mode_label.setBuddy(self.output_mode)
        form.addRow(mode_label, self.output_mode)
        super()._add_output(form)
        self.output_folder = self.output_path
        self.profile_path, self.profile_button, profile_row = self.path_row(
            form, "Canon press profile (required)", self._choose_profile,
        )
        self.profile_path.setPlaceholderText("Press profile JSON")
        self.output_mode.currentIndexChanged.connect(lambda: self._mode_changed(form, profile_row))

    def _pdf_only(self):
        return self.output_mode.currentData() == "pdf"

    def _mode_changed(self, form, profile_row):
        pdf_only = self._pdf_only()
        form.setRowVisible(profile_row, not pdf_only)
        self.results.setColumnHidden(3, pdf_only)
        self.profile_button.setEnabled(not pdf_only)
        self.profile_path.setEnabled(not pdf_only)
        self.status.setText("Exports source pages as 300 DPI PDFs. Set paper and sides when printing."
                            if pdf_only else self.initial_status)
        self._fit_setup()

    def _choose_output(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a local output folder",
                                                self.output_path.text() or self.folder.text())
        if path:
            self.output_path.setText(path)

    def _choose_profile(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose Canon press profile", self.profile_path.text(), "JSON (*.json)")
        if path:
            self.profile_path.setText(path)

    def _required_fields(self):
        fields = ((self.folder, "Choose a source folder containing AFP files."), (self.output_path, "Choose an output folder."))
        if not self._pdf_only():
            fields += ((self.profile_path, "A Canon press profile is required for this PDF + JDF export."),)
        return fields

    def _start_job(self, folder, target, options):
        self.job.start(folder, target, options, None if self._pdf_only() else self.profile_path.text().strip())
        return True

    def _finish_message(self, _ok, message):
        return message
