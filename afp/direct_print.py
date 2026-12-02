"""Render a verified, private print input for the shared Windows print controller."""
from threading import Event

from PyQt6.QtCore import QObject, pyqtSignal

from core.printing import PrintJob

from .artifacts import MAX_PDF_BYTES, discard_pdf_artifact, pdf_artifact_path, pdf_digest
from .batch_job import _Background
from .batch_pdf import _verify_pdf


class DirectPrint(QObject):
    finished = pyqtSignal(object)

    def __init__(self, pane, details, start_jobs, parent):
        super().__init__(parent)
        self.pane = pane
        self.session = pane.session
        self.snapshot = self.session.snapshot
        self.source = self.session.source.name
        self.details = {**details, "require_printer": True}
        self.start_jobs = start_jobs
        self.cancel_requested = Event()
        self.phase = "waiting"
        self.reference = None
        self.controller = None
        self.failure = ""

    def start(self):
        if self.session.state != "ready":
            self.pane.print_status.setText("Waiting for the current AFP task…")
            return
        self.phase = "render"
        self.pane.print_status.setText("Preparing AFP pages for printing…")
        count = self.session.handle["page_count"]
        self.source_pages = tuple(self.details.pop("pages"))
        self.expected = len(self.source_pages)
        all_pages = self.expected == count and all(i == page for i, page in enumerate(self.source_pages))
        try:
            self.session.request("print_pdf_render", {"max_bytes": MAX_PDF_BYTES,
                                                     "pages": None if all_pages else list(self.source_pages)})
        except (ValueError, OSError) as error:
            self.finish(str(error))

    def _check(self):
        if self.cancel_requested.is_set():
            raise ValueError("AFP print cancelled.")

    def _verify(self, data):
        from core.pdf_engine import DOCUMENT_LOCK

        self._check()
        if data.get("dpi") != 300 or data.get("page_count") != self.expected:
            raise ValueError("Rendered AFP pages or resolution did not reconcile.")
        path = pdf_artifact_path(self.snapshot.directory, self.reference, self.snapshot.sha256, MAX_PDF_BYTES)
        with path.open("rb") as stream:
            size, sha256 = pdf_digest(stream, self._check, MAX_PDF_BYTES)
        if (size, sha256) != (self.reference["bytes"], self.reference.get("sha256")):
            raise ValueError("The staged AFP print file failed its integrity check.")
        with DOCUMENT_LOCK:
            _verify_pdf(path, self.expected, self._check)
        self.snapshot.check_originals()
        return path

    def receive(self, operation, data):
        if operation == "error" and data.get("operation") == "print_pdf_render":
            if data.get("code") == "cancelled":
                self.cancel_requested.set()
            self.finish(data.get("message", "AFP render failed."))
        elif operation == "print_pdf_render":
            self.reference = data.get("artifact")
            self.phase = "verify"
            self.pane.print_status.setText("Checking rendered AFP pages…")
            self.session.supervisor.pool.start(_Background(lambda: self._verify(data), self._verified, self))

    def _verified(self, path, error):
        if error or self.cancel_requested.is_set():
            self.finish(error)
            return
        self.phase = "spool"
        try:
            self.controller = self.start_jobs(
                [PrintJob(str(path), self.source, self.source, source_pages=self.source_pages)], self.details,
            )
            if self.controller is None:
                raise ValueError("Another print or PDF operation is running. Try again when it finishes.")
        except (ValueError, OSError, RuntimeError) as cause:
            self.finish(str(cause))
            return
        self.controller.progress.connect(self.progress)
        self.controller.file_finished.connect(self._file_finished)
        self.controller.finished.connect(self._print_finished)
        self.pane.print_status.setText("Preparing AFP print job…")

    def progress(self, _key, page, total):
        if total and not self.cancel_requested.is_set():
            unit = "sides" if self.details.get("banner_sheet") else "pages"
            self.pane.print_status.setText(f"Sending AFP {unit} to printer · {page:,} / {total:,}")

    def _file_finished(self, _key, status, message):
        if status in {"failed", "skipped"}:
            self.failure = message

    def _print_finished(self, sent, _failed, _skipped, cancelled):
        if cancelled:
            self.cancel_requested.set()
        self.finish("" if sent else self.failure or "The print job was not sent.")

    def session_changed(self):
        if self.phase not in {"waiting", "render"}:
            return
        if self.session.state in {"failed", "closed"}:
            self.finish(self.session.error or "The AFP worker stopped before rendering finished.")
        elif self.session.state == "ready":
            if self.cancel_requested.is_set():
                self.finish()
            elif self.phase == "waiting":
                self.start()

    def cancel(self):
        self.cancel_requested.set()
        self.pane.print_status.setText("Cancelling AFP print…")
        if self.phase == "waiting":
            self.finish()
        elif self.phase == "render":
            self.session.cancel()
        elif self.controller is not None:
            self.controller.cancel()

    def finish(self, error=""):
        discard_pdf_artifact(self.snapshot.directory, self.reference, self.snapshot.sha256)
        if self.cancel_requested.is_set():
            message = "AFP print cancelled."
            if self.phase == "spool":
                message += " Pages already accepted by the printer may still print."
        elif error:
            message = "AFP print failed · " + error
        else:
            message = f"AFP sent to printer · {self.expected:,} {'page' if self.expected == 1 else 'pages'}"
        self.pane.print_status.setText(message)
        self.finished.emit(self)
