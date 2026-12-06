import time
from datetime import UTC, datetime
from threading import Event
from unicodedata import normalize

import fitz
import pytest
from PyQt6.QtCore import QMarginsF, QSizeF, QThread, QTimer
from PyQt6.QtGui import QPageLayout, QPageSize, QPainter
from PyQt6.QtPrintSupport import QPrinter
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

import ui.print_controller as controller_module
from core.printing import PrintJob, PrintRenderSettings, prepare_print_job
from core.tasks import TaskCancelled
from ui.print_banner import PrintBanner, paint_banner
from ui.print_controller import PrintController
from ui.print_layout import effective_render_settings

_app = None


def app():
    global _app
    _app = QApplication.instance() or QApplication(["print-controller-tests"])
    return _app


def wait_for(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(5)
    assert predicate(), "Timed out waiting for print controller"


def pdf(path, pages=2):
    with fitz.open() as doc:
        for index in range(pages):
            page = doc.new_page(width=200, height=300)
            page.insert_text((20, 30), f"Page {index}")
        doc.save(path)
    return path


def settings(_printer):
    return PrintRenderSettings(72, 200, 300, 0, 0, 0, 100, True, 0, 0)


def printer_factory(tmp_path, seen):
    def create(job, _prepared):
        assert QThread.currentThread() == app().thread()
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setResolution(72)
        printer.setDocName(job.name)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(tmp_path / f"printed-{job.name}"))
        seen.append(job.key)
        return printer
    return create


def test_prepare_preserves_snapshot_order_and_duplicates(tmp_path):
    source = pdf(tmp_path / "source.pdf", 3)
    with fitz.open(source) as doc:
        doc[0].insert_text((20, 60), "unsaved edit")
        snapshot = doc.tobytes()
    prepared = prepare_print_job(PrintJob(snapshot, "job", "job", (2, 0, 2)))
    assert prepared.pages == (2, 0, 2)
    with fitz.open(stream=prepared.data, filetype="pdf") as result:
        assert "unsaved edit" in result[0].get_text()
    prepared.session.close()
    cancelled = Event()
    cancelled.set()
    with pytest.raises(TaskCancelled):
        prepare_print_job(PrintJob(snapshot, "job", "job"), is_cancelled=cancelled.is_set)


@pytest.mark.parametrize("banner", [False, True])
def test_render_worker_cancel_keeps_gui_responsive_and_does_not_spool(tmp_path, monkeypatch, banner):
    application = app()
    entered, release = Event(), Event()
    ticks = []
    timer = QTimer()
    timer.setInterval(2)
    timer.timeout.connect(lambda: ticks.append(1))
    real_render = controller_module.render_print_page

    def slow_render(*args, **kwargs):
        assert QThread.currentThread() != application.thread()
        entered.set()
        assert release.wait(30)
        return real_render(*args, **kwargs)

    monkeypatch.setattr(controller_module, "render_print_page", slow_render)
    seen, finished, statuses = [], [], []
    controller = PrintController([PrintJob(str(pdf(tmp_path / "source.pdf")), "job.pdf", "job")],
                                 printer_factory(tmp_path, seen), settings,
                                 **({"banner_options": {"copies": 1}} if banner else {}))
    controller.finished.connect(lambda *value: finished.append(value))
    controller.file_finished.connect(lambda *value: statuses.append(value))
    timer.start()
    controller.start()
    try:
        wait_for(lambda: entered.is_set() and len(ticks) >= 3, timeout=15)
        controller.cancel()
        assert not finished  # cleanup waits for the in-flight worker
        release.set()
        wait_for(lambda: bool(finished))
        assert finished == [(0, 0, 0, True)]
        assert statuses == [("job", "cancelled", "")]
        assert not (tmp_path / "printed-job.pdf").exists()
        assert controller._task is None and controller._prepared is None
    finally:
        release.set()
        timer.stop()
        controller.cancel()
        wait_for(lambda: bool(finished))
        controller.deleteLater()
        QTest.qWait(1)


@pytest.mark.parametrize("mode, selected, expected", [
    (QPrinter.DuplexMode.DuplexNone, (2, 0, 2), "BPPPBPPPBPPP"),
    (QPrinter.DuplexMode.DuplexLongSide, (2, 0, 2), "B.PPP.B.PPP.B.PPP"),
    (QPrinter.DuplexMode.DuplexShortSide, (3, 1), "B.PPB.PPB.PP"),
])
def test_banner_pdf_has_one_summary_per_copy(tmp_path, mode, selected, expected):
    app()
    source = pdf(tmp_path / "source.pdf", 4)
    original = source.read_bytes()
    output = tmp_path / "printed.pdf"

    class VirtualPrinter(QPrinter):
        def duplex(self):
            return mode

    printer = VirtualPrinter()
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(output))
    printer.setResolution(72)
    printer.setCopyCount(3)
    finished, progress, statuses = [], [], []
    filename = "列印 <summary>" + ("測試" * 60 if mode == QPrinter.DuplexMode.DuplexLongSide else "") + ".pdf"
    job = PrintJob(str(source), filename, "job", selected)
    controller = PrintController([job], lambda *_: printer,
                                 lambda device: effective_render_settings(device, settings(device)),
                                 banner_options={"copies": 3})
    controller.finished.connect(lambda *values: finished.append(values))
    controller.progress.connect(lambda *values: progress.append(values))
    controller.file_finished.connect(lambda *values: statuses.append(values))
    controller.start()
    try:
        wait_for(lambda: bool(finished), timeout=15)
        assert finished == [(1, 0, 0, False)], statuses
        assert progress[1:] == [("job", side, len(expected)) for side in range(1, len(expected) + 1)]
        assert source.read_bytes() == original
        assert printer.copyCount() == 3
        with fitz.open(output) as result:
            assert len(result) == len(expected)
            copy_number = 0
            printed_bodies = []
            for page, kind in zip(result, expected, strict=True):
                contents = page.get_text()
                if kind == "B":
                    copy_number += 1
                    assert "PRINT JOB SUMMARY" in contents
                    header = contents.split("Copy", 1)[0].splitlines()[1:]
                    assert "".join(header) == filename
                    assert f"Copy {copy_number} of 3" in contents
                    assert "Submitted at" in contents and str(tmp_path) not in contents
                    source_pages = ", ".join(str(page_index + 1) for page_index in selected)
                    assert f"Source pages {source_pages}" in " ".join(contents.split())
                    assert all(page.rect.contains(fitz.Rect(*block[:4])) for block in page.get_text("blocks"))
                elif kind == "P":
                    assert not contents and len(page.get_images()) == 1
                    image = result.extract_image(page.get_images()[0][0])["image"]
                    printed_bodies.append(image)
                else:
                    assert not contents and not page.get_images() and not page.get_drawings()
            assert copy_number == 3
            size = len(selected)
            assert printed_bodies[:size] == printed_bodies[size:2 * size] == printed_bodies[2 * size:]
            assert printed_bodies[0] != printed_bodies[1]
    finally:
        controller.cancel()
        wait_for(lambda: bool(finished))
        controller.deleteLater()
        QTest.qWait(1)


@pytest.mark.parametrize("paper, orientation, narrow, dpi", [
    (QPageSize.PageSizeId.A4, QPageLayout.Orientation.Portrait, False, 300),
    (QPageSize.PageSizeId.A4, QPageLayout.Orientation.Landscape, False, 600),
    (QPageSize.PageSizeId.A5, QPageLayout.Orientation.Portrait, False, 300),
    (None, QPageLayout.Orientation.Portrait, True, 300),
])
def test_banner_work_order_fits_and_aligns_to_printable_width(tmp_path, paper, orientation, narrow, dpi):
    app()
    printer = QPrinter()
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    output = tmp_path / "banner.pdf"
    printer.setOutputFileName(str(output))
    printer.setResolution(dpi)
    size = QPageSize(paper) if paper else QPageSize(QSizeF(100, 260), QPageSize.Unit.Millimeter)
    assert printer.setPageLayout(QPageLayout(size, orientation, QMarginsF(8, 10, 12, 14),
                                             QPageLayout.Unit.Millimeter))
    printable = fitz.Rect(*printer.pageLayout().paintRectPoints().getCoords())
    filename = "月結單 & Print <proof> " + "列印測試" * 10 + ".pdf"
    banner = PrintBanner(3, QPrinter.DuplexMode.DuplexNone, "4–6", "File 2 of 5")
    painter = QPainter(printer)
    try:
        render = effective_render_settings(printer, settings(printer), painter)
        job = PrintJob(b"", filename, "sample")
        document = banner.document(job, printer, render, 1, 3, datetime(2026, 12, 5, 9, tzinfo=UTC))
        paint_banner(painter, document, render)
    finally:
        painter.end()

    with fitz.open(output) as result:
        assert result.page_count == 1
        page = result[0]
        contents = page.get_text()
        assert "JOB DETAILS" in contents and "PRINT SETTINGS" in contents
        header = contents.split("File 2 of 5", 1)[0].splitlines()[1:]
        # Qt's PDF font map can return equivalent CJK radicals during extraction.
        assert "".join(normalize("NFKC", " ".join(header)).split()) == "".join(filename.split())
        assert "Copy 1 of 3" in contents and f"{dpi} DPI" in contents
        assert "Source pages 4–6 (3 body pages per copy)" in " ".join(contents.split())
        assert all(printable.contains(fitz.Rect(*block[:4])) for block in page.get_text("blocks"))
        rules = page.get_drawings()
        assert len(rules) == 2
        assert all(rule["rect"].width > 100 and max(rule["color"]) < 0.8 for rule in rules)
        label, = page.search_for("Submitted at")
        value, = page.search_for("2026-12-05")
        if narrow:
            assert value.y0 > label.y1
        else:
            assert value.x0 > label.x1 and value.y0 == pytest.approx(label.y0, abs=1)


@pytest.mark.parametrize(("failure", "message"), [
    ("first render", "first render failure"),
    ("unknown duplex", "Two-sided"),
    ("short paper", "Banner Sheet does not fit"),
])
def test_banner_does_not_spool_when_job_cannot_start(tmp_path, monkeypatch, failure, message):
    app()
    source = pdf(tmp_path / "source.pdf")
    create = printer_factory(tmp_path, [])

    class UnknownDuplexPrinter(QPrinter):
        def duplex(self):
            return QPrinter.DuplexMode.DuplexAuto

    def printer_for(job, prepared):
        if failure == "unknown duplex":
            printer = UnknownDuplexPrinter()
            printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(str(tmp_path / "printed-source.pdf"))
            return printer
        printer = create(job, prepared)
        if failure == "short paper":
            size = QPageSize(QSizeF(100, 35), QPageSize.Unit.Millimeter)
            assert printer.setPageSize(size)
        return printer

    if failure == "first render":
        def fail_render(*_args, **_kwargs):
            raise RuntimeError("injected first render failure")

        monkeypatch.setattr(controller_module, "render_print_page", fail_render)
    finished, statuses = [], []
    controller = PrintController([PrintJob(str(source), source.name, "job")], printer_for, settings,
                                 banner_options={"copies": 1})
    controller.finished.connect(lambda *values: finished.append(values))
    controller.file_finished.connect(lambda *values: statuses.append(values))
    controller.start()
    wait_for(lambda: bool(finished))
    assert finished == [(0, 1, 0, False)]
    assert message in statuses[0][2]
    assert not (tmp_path / "printed-source.pdf").exists()
    controller.deleteLater()
    QTest.qWait(1)


def test_render_failure_skips_bad_input_then_continues_next_file(tmp_path, monkeypatch):
    app()
    first = pdf(tmp_path / "first.pdf")
    second = pdf(tmp_path / "second.pdf", 1)
    real_render = controller_module.render_print_page
    worker_threads = []

    def fail_second_page(prepared, index, config, **kwargs):
        worker_threads.append(QThread.currentThread() != app().thread())
        if index == 1:
            raise RuntimeError("injected raster failure")
        return real_render(prepared, index, config, **kwargs)

    monkeypatch.setattr(controller_module, "render_print_page", fail_second_page)
    seen, finished, statuses = [], [], []
    jobs = [PrintJob(str(tmp_path / "missing.pdf"), "missing.pdf", "missing"),
            PrintJob(str(first), "first.pdf", "first"),
            PrintJob(str(second), "second.pdf", "second")]
    controller = PrintController(jobs, printer_factory(tmp_path, seen), settings)
    controller.finished.connect(lambda *value: finished.append(value))
    controller.file_finished.connect(lambda *value: statuses.append(value))
    controller.start()
    wait_for(lambda: bool(finished))
    assert finished == [(1, 1, 1, False)]
    assert [value[1] for value in statuses] == ["skipped", "failed", "sent"]
    assert all(worker_threads)
    assert seen == ["first", "second"]
    with fitz.open(tmp_path / "printed-second.pdf") as output:
        assert output.page_count == 1
    assert controller._painter is None and controller._prepared is None
    controller.deleteLater()
    QTest.qWait(1)


def test_cancel_during_preparation_marks_file_and_releases_worker(tmp_path, monkeypatch):
    app()
    entered, release = Event(), Event()
    real_prepare = controller_module.prepare_print_job

    def slow_prepare(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return real_prepare(*args, **kwargs)

    monkeypatch.setattr(controller_module, "prepare_print_job", slow_prepare)
    finished, statuses, seen = [], [], []
    controller = PrintController([PrintJob(str(pdf(tmp_path / "source.pdf")), "job.pdf", "job")],
                                 printer_factory(tmp_path, seen), settings)
    controller.finished.connect(lambda *value: finished.append(value))
    controller.file_finished.connect(lambda *value: statuses.append(value))
    controller.start()
    try:
        wait_for(entered.is_set)
        controller.cancel()
        release.set()
        wait_for(lambda: bool(finished))
        assert statuses == [("job", "cancelled", "")]
        assert not seen
        assert finished == [(0, 0, 0, True)]
    finally:
        release.set()
        controller.cancel()
        wait_for(lambda: bool(finished))
        controller.deleteLater()
        QTest.qWait(1)


def test_native_dialog_cancel_does_not_start_a_printer_job(tmp_path):
    app()
    finished = []
    def cancelled_dialog(*_):
        raise TaskCancelled
    controller = PrintController([PrintJob(str(pdf(tmp_path / "source.pdf")), "job", "job")],
                                 cancelled_dialog, settings)
    controller.finished.connect(lambda *value: finished.append(value))
    controller.start()
    wait_for(lambda: bool(finished))
    assert finished == [(0, 0, 0, True)]
    assert controller._painter is None
    controller.deleteLater()
    QTest.qWait(1)


def test_printer_page_failure_releases_painter(tmp_path):
    app()
    class FailingPrinter(QPrinter):
        def newPage(self):
            return False
    def create(job, _prepared):
        assert QThread.currentThread() == app().thread()
        printer = FailingPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setResolution(72)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(tmp_path / "partial.pdf"))
        return printer
    finished, statuses = [], []
    controller = PrintController([PrintJob(str(pdf(tmp_path / "source.pdf")), "job", "job")],
                                 create, settings)
    controller.finished.connect(lambda *value: finished.append(value))
    controller.file_finished.connect(lambda *value: statuses.append(value))
    controller.start()
    wait_for(lambda: bool(finished))
    assert finished == [(0, 1, 0, False)]
    assert statuses[0][1] == "failed"
    assert "next page" in statuses[0][2]
    assert controller._painter is None
    with fitz.open(tmp_path / "partial.pdf") as output:
        assert output.page_count == 1
    controller.deleteLater()
    QTest.qWait(1)


def test_cancel_before_start_does_not_prepare_or_create_printer(tmp_path):
    app()
    def must_not_run(*_):
        pytest.fail("A cancelled job must not create a printer")
    finished = []
    controller = PrintController([PrintJob("missing.pdf", "job", "job")], must_not_run, settings)
    controller.finished.connect(lambda *value: finished.append(value))
    controller.cancel()
    controller.start()
    wait_for(lambda: bool(finished))
    assert finished == [(0, 0, 0, True)]
    assert controller._task is None
    with pytest.raises(RuntimeError, match="already started"):
        controller.start()
    controller.deleteLater()
    QTest.qWait(1)
