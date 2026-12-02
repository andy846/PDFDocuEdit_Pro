

"""GUI-owned printer lifecycle with one cancellable worker page in flight."""

from datetime import datetime
from threading import Event

from PyQt6.QtCore import QObject, QThreadPool, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QPainter
from PyQt6.QtPrintSupport import QPrinter

from core.diagnostics import log_failure
from core.printing import PrintSession, place_print_frame, prepare_print_job, render_print_page
from core.tasks import FunctionTask, TaskCancelled
from ui.print_banner import PrintBanner, layout_banner, paint_banner
from ui.print_layout import PrintJobSkipped, effective_render_settings


class PrintController(QObject):
    progress = pyqtSignal(str, int, int)
    file_finished = pyqtSignal(str, str, str)
    finished = pyqtSignal(int, int, int, bool)

    def __init__(self, jobs, printer_factory, settings_factory, *, parent=None,
                 thread_pool=None, should_cancel=None, confirm_layout=None, banner_options=None):
        super().__init__(parent)
        self.jobs = tuple(jobs)
        self.printer_factory = printer_factory
        self.settings_factory = settings_factory
        self.confirm_layout = confirm_layout
        self.banner_options = banner_options
        self.pool = thread_pool or QThreadPool.globalInstance()
        self.should_cancel = should_cancel
        self._cancel = Event()
        self._task = None
        self._outcome = None
        self._kind = ""
        self._index = -1
        self._page = 0
        self._copy = 1
        self._sides = 0
        self._total_sides = 0
        self._banner = None
        self._driver_copies = None
        self._submitted = None
        self._prepared = None
        self._settings = None
        self._printer = None
        self._painter = None
        self._sent = self._failed = self._skipped = 0
        self._done = False
        self._started = False
        self._job_active = False
        self._render_session = None
        self._stopping = False
        self._kill_timer = QTimer(self)
        self._kill_timer.setSingleShot(True)
        self._kill_timer.timeout.connect(self._kill_renderer)

    def start(self):
        if self._started:
            raise RuntimeError("This print controller has already started.")
        self._started = True
        QTimer.singleShot(0, self._next_job)

    @pyqtSlot()
    def cancel(self):
        self._cancel.set()
        if self._task is not None:
            if self._kind not in {"close", "reset", "shutdown"}:
                self._task.cancel()
        if self._render_session is not None:
            self._render_session.cancel()
            if not self._kill_timer.isActive():
                self._kill_timer.start(5000)

    def _kill_renderer(self):
        if self._render_session is not None:
            self._render_session.kill()

    def _cancelled(self):
        if self.should_cancel and self.should_cancel():
            self.cancel()
        return self._cancel.is_set()

    def _submit(self, kind, function, *args):
        self._kind = kind
        self._outcome = None
        cleanup = kind in {"close", "reset", "shutdown"}
        kwargs = {"session": self._render_session} if kind == "prepare" else {"raw": True} if kind == "render" else {}
        task = FunctionTask(function, *args,
                            cancel_argument=None if cleanup else "is_cancelled",
                            discard_result=self._discard_prepared if kind == "prepare" else None,
                            **kwargs)
        self._task = task
        task.signals.result.connect(self._result)
        task.signals.error.connect(self._error)
        task.signals.cancelled.connect(self._worker_cancelled)
        task.signals.finished.connect(self._worker_finished)
        self.pool.start(task)

    @staticmethod
    def _discard_prepared(prepared):
        prepared.session.close()

    @pyqtSlot(object)
    def _result(self, result):
        self._outcome = ("result", result)

    @pyqtSlot(str)
    def _error(self, message):
        self._outcome = ("error", message)

    @pyqtSlot()
    def _worker_cancelled(self):
        self._outcome = ("cancelled", None)

    @pyqtSlot()
    def _worker_finished(self):
        self._task = None
        outcome, value = self._outcome or ("error", "Print worker ended without a result.")
        self._outcome = None
        if self._kind == "shutdown":
            self._render_session = None
            self._complete_finish()
            return
        if self._kind == "reset":
            self._render_session = None
            self._release_job()
            QTimer.singleShot(0, self._next_job)
            return
        if self._kind == "close":
            if self._cancelled():
                self._finish()
            elif outcome == "error":
                self._submit("reset", self._render_session.close)
            else:
                self._release_job()
                QTimer.singleShot(0, self._next_job)
            return
        if self._cancelled() or outcome == "cancelled":
            self._cancel.set()
            self._finish()
            return
        if outcome == "error":
            self._fail(value, skipped=self._kind == "prepare")
            return
        try:
            if self._kind == "prepare":
                self._prepared = value
                self._render_session = value.session
                self._page = 0
                self._printer = self.printer_factory(self.jobs[self._index], value)
                if self._cancelled():
                    self._finish()
                    return
                self._settings = self.settings_factory(self._printer)
                self._copy = 1
                self._sides = 0
                self._total_sides = len(value.pages)
                if self.banner_options is not None:
                    self._banner = PrintBanner.for_job(
                        self._printer, self.jobs[self._index], value, self.banner_options,
                        self._index, len(self.jobs),
                    )
                    self._total_sides = self._banner.total_sides(len(value.pages))
                    # Each copy is emitted by the application with its own summary.
                    self._driver_copies = self._printer.copyCount()
                    self._printer.setCopyCount(1)
                    if self._printer.copyCount() != 1:
                        raise ValueError("The printer could not set one driver copy for Banner Sheet.")
                # Do not start a spool job until the first page is ready.
                self._next_page()
            elif self._kind == "render":
                self._begin_frame(value)
            else:
                self._paint(value)
        except PrintJobSkipped as exc:
            self._fail(str(exc), skipped=True)
        except TaskCancelled:
            self._cancel.set()
            self._finish()
        except Exception as exc:
            log_failure('print_controller._worker_finished: fallback after failure', 10)
            self._fail(str(exc))

    @pyqtSlot()
    def _next_job(self):
        if self._done:
            return
        if self._cancelled():
            self._finish()
            return
        self._index += 1
        if self._index >= len(self.jobs):
            self._finish()
            return
        job = self.jobs[self._index]
        self._job_active = True
        self.progress.emit(job.key, 0, 0)
        if self._render_session is None:
            try:
                self._render_session = PrintSession()
            except Exception as exc:
                self._fail(str(exc), skipped=True)
                return
        self._submit("prepare", prepare_print_job, job)

    @pyqtSlot()
    def _next_page(self):
        if self._done:
            return
        if self._cancelled():
            self._finish()
            return
        if self._page >= len(self._prepared.pages):
            if self._banner is not None and self._copy < self._banner.copies:
                self._copy += 1
                self._page = 0
                self._submit("render", render_print_page, self._prepared, self._page, self._settings)
                return
            try:
                self._end_painter()
            except Exception as exc:
                log_failure('print_controller._next_page: fallback after failure', 10)
                self._fail(str(exc))
                return
            self._sent += 1
            self.file_finished.emit(self.jobs[self._index].key, "sent", "")
            self._close_document()
            return
        self._submit("render", render_print_page, self._prepared, self._page, self._settings)

    def _begin_frame(self, frame):
        if self._banner is not None and self._page == 0:
            self._write_banner()
        self._begin_side()
        # A worker scales the retained raw frame; it never touches QPrinter.
        self._submit("place", place_print_frame, frame, self._settings)

    def _begin_side(self):
        if self._cancelled():
            raise TaskCancelled
        if self._painter is None:
            self._painter = QPainter(self._printer)
            if not self._painter.isActive():
                raise RuntimeError("The selected printer could not start a print job.")
        elif not self._printer.newPage():
            raise RuntimeError("The printer could not create the next page.")
        final = effective_render_settings(self._printer, self._settings, self._painter)
        if self.confirm_layout is not None:
            self.confirm_layout(self._printer, self._settings, final)
        if self._cancelled():
            raise TaskCancelled
        if self._banner is not None and self._printer.duplex() != self._banner.mode:
            raise ValueError("The printer changed the one- or two-sided setting for Banner Sheet.")
        self._settings = final

    def _write_banner(self):
        job = self.jobs[self._index]
        pages = len(self._prepared.pages)
        if self._copy == 1:
            document = self._banner.document(
                job, self._printer, self._settings, self._copy, pages, datetime.now().astimezone(),
            )
            layout_banner(document, self._settings)
        elif self._banner.duplex and pages % 2:
            self._blank_side()
        self._begin_side()
        if self._copy == 1:
            self._submitted = datetime.now().astimezone()
        document = self._banner.document(job, self._printer, self._settings, self._copy, pages, self._submitted)
        paint_banner(self._painter, document, self._settings)
        self._record_side()
        if self._banner.duplex:
            self._blank_side()

    def _blank_side(self):
        self._begin_side()
        self._record_side()

    def _record_side(self):
        self._sides += 1
        self.progress.emit(self.jobs[self._index].key, self._sides, self._total_sides)

    def _paint(self, rendered):
        image, x, y = rendered
        self._painter.drawImage(x, y, image)
        self._page += 1
        self._record_side()
        QTimer.singleShot(0, self._next_page)

    def _end_painter(self, abort=False):
        painter, self._painter = self._painter, None
        if painter is not None and painter.isActive():
            if abort and self._printer.outputFormat() == QPrinter.OutputFormat.NativeFormat:
                self._printer.abort()
            if not painter.end() and not abort:
                raise RuntimeError("The printer could not finish the print job.")

    def _release_job(self):
        self._job_active = False
        if self._driver_copies is not None:
            self._printer.setCopyCount(self._driver_copies)
            self._driver_copies = None
        self._banner = self._submitted = None
        self._prepared = self._settings = self._printer = None

    def _close_document(self):
        if self._render_session is not None and not self._render_session.closed:
            self._submit("close", self._render_session.request, "close_document")
        else:
            self._release_job()
            QTimer.singleShot(0, self._next_job)

    def _fail(self, message, skipped=False):
        self._end_painter(abort=True)
        if skipped:
            self._skipped += 1
        else:
            self._failed += 1
        self.file_finished.emit(self.jobs[self._index].key,
                                "skipped" if skipped else "failed", message)
        self._close_document()

    def _finish(self):
        if self._done or self._stopping:
            return
        self._stopping = True
        self._end_painter(abort=self._cancel.is_set())
        if self._cancel.is_set() and self._job_active:
            self.file_finished.emit(self.jobs[self._index].key, "cancelled", "")
        self._release_job()
        if self._render_session is not None:
            self._submit("shutdown", self._render_session.close)
        else:
            self._complete_finish()

    def _complete_finish(self):
        self._done = True
        self._kill_timer.stop()
        self.finished.emit(self._sent, self._failed, self._skipped, self._cancel.is_set())
