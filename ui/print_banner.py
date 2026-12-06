"""Render a job summary inside the active printer's printable area."""

import sys
from dataclasses import dataclass
from functools import lru_cache
from html import escape
from itertools import islice
from pathlib import Path

from PyQt6.QtGui import QFont, QFontDatabase, QPageLayout, QPageSize, QTextDocument, QTextOption
from PyQt6.QtPrintSupport import QPrinter

from core.pdf_runtime import asset_root

SIDES = {
    QPrinter.DuplexMode.DuplexNone: "Single-sided",
    QPrinter.DuplexMode.DuplexLongSide: "Duplex (long edge)",
    QPrinter.DuplexMode.DuplexShortSide: "Duplex (short edge)",
}
REQUESTED_SIDES = {
    1: QPrinter.DuplexMode.DuplexNone,
    2: QPrinter.DuplexMode.DuplexLongSide,
    3: QPrinter.DuplexMode.DuplexShortSide,
}


def _selected_pages(pages):
    def label(start, end):
        return str(start + 1) if start == end else f"{start + 1}–{end + 1}"

    def ranges():
        start = end = pages[0]
        for page in islice(pages, 1, None):
            if page != end + 1:
                yield label(start, end)
                start = page
            end = page
        yield label(start, end)

    labels = list(islice(ranges(), 13))
    return ", ".join(labels[:12]) + (", …" if len(labels) > 12 else "")


def _paper_source(printer):
    if sys.platform == "win32" and printer.outputFormat() == QPrinter.OutputFormat.NativeFormat:
        source = printer.paperSource().name
        labels = {"Cassette": "Cassette", "Envelope": "Envelope", "EnvelopeManual": "Manual envelope",
                  "FormSource": "Form source", "LargeCapacity": "Large capacity", "LargeFormat": "Large format",
                  "Lower": "Lower tray", "Manual": "Manual feed", "Middle": "Middle tray",
                  "SmallFormat": "Small format", "Tractor": "Tractor feed"}
        if source in labels:
            return labels[source]
    return "Printer driver"


def _printable_area(settings):
    pixels_per_point = settings.dpi / 72
    width = settings.width / pixels_per_point
    height = settings.height / pixels_per_point
    margin = min(24, width / 10, height / 10)
    return width - 2 * margin, height - 2 * margin, margin * pixels_per_point


def _section(title, rows, *, narrow):
    heading = ('<hr width="100%" style="background-color: #555555">'
               f'<p style="font-size: 11px; font-weight: bold; margin: 10px 0 8px 0">{title}</p>')
    if narrow:
        body = "".join(f'<p style="margin: 0 0 5px 0"><b>{label}</b><br>{escape(value)}</p>'
                       for label, value in rows)
    else:
        cells = "".join(f'<tr><td width="25%" valign="top"><b>{label}</b></td>'
                        f'<td width="75%" valign="top">{escape(value)}</td></tr>'
                        for label, value in rows)
        body = f'<table width="100%" cellspacing="4" cellpadding="0">{cells}</table>'
    return heading + body


@dataclass(frozen=True)
class PrintBanner:
    copies: int
    mode: QPrinter.DuplexMode
    source_pages: str
    batch_position: str

    @classmethod
    def for_job(cls, printer, job, prepared, choices, index, total):
        mode = printer.duplex()
        requested = int(choices.get("duplex", 0))
        if mode not in SIDES or (requested and mode != REQUESTED_SIDES.get(requested)):
            raise ValueError("Banner Sheet needs a confirmed one- or two-sided setting. "
                             "Select a supported setting in Two-sided and try again.")
        pages = job.source_pages if job.source_pages is not None else prepared.pages
        if len(pages) != len(prepared.pages):
            raise ValueError("Banner Sheet source pages do not match the prepared print job.")
        position = f"File {index + 1} of {total}" if choices.get("banner_batch") else ""
        return cls(int(choices.get("copies", 1)), mode, _selected_pages(pages), position)

    @property
    def duplex(self):
        return self.mode != QPrinter.DuplexMode.DuplexNone

    def total_sides(self, pages):
        return self.copies * (pages + 1 + self.duplex) + (self.copies - 1) * (self.duplex and pages % 2)

    def document(self, job, printer, settings, copy_number, page_count, submitted):
        layout = printer.pageLayout()
        size = layout.pageSize()
        paper_name = size.name() if size.id() == QPageSize.PageSizeId.Custom else QPageSize.name(size.id())
        mm = size.size(QPageSize.Unit.Millimeter)
        orientation = "Landscape" if layout.orientation() == QPageLayout.Orientation.Landscape else "Portrait"
        colour = "Colour" if printer.colorMode() == QPrinter.ColorMode.Color else "Grayscale"
        scaling = ("Fit to printable area", "Actual size", f"Custom ({settings.scale:g}%)")[settings.scale_mode]
        filename = Path(job.name).name or "Untitled"
        position = " · ".join(filter(None, (self.batch_position, f"Copy {copy_number} of {self.copies}")))
        unit = "page" if page_count == 1 else "pages"
        job_details = (
            ("Submitted at", submitted.strftime("%Y-%m-%d %H:%M:%S %Z (UTC%z)")),
            ("Source pages", f"{self.source_pages} ({page_count:,} body {unit} per copy)"),
        )
        print_settings = (
            ("Printer", printer.printerName() or "PDF output"),
            ("Paper", f"{paper_name} · {mm.width():g} × {mm.height():g} mm · {orientation}"),
            ("Paper source", _paper_source(printer)),
            ("Sides", SIDES[self.mode]),
            ("Output", f"{colour} · {settings.dpi} DPI"),
            ("Scaling", scaling),
        )
        document = QTextDocument()
        document.setDefaultFont(_summary_font())
        option = document.defaultTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        document.setDefaultTextOption(option)
        document.setDocumentMargin(0)
        width, _, _ = _printable_area(settings)
        narrow = width < 310
        details = _section("JOB DETAILS", job_details, narrow=narrow)
        settings_section = _section("PRINT SETTINGS", print_settings, narrow=narrow)
        family = escape(document.defaultFont().family())
        document.setHtml(
            f'<body style="color: #000; font-family: \'{family}\'; font-size: 11px">'
            '<p style="font-weight: bold; margin: 0 0 7px 0">PRINT JOB SUMMARY</p>'
            '<p style="font-size: 20px; font-weight: bold; margin: 0 0 7px 0; white-space: pre-wrap">'
            f'{escape(filename)}</p>'
            f'<p style="font-size: 12px; margin: 0 0 14px 0">{escape(position)}</p>'
            f'{details}{settings_section}</body>'
        )
        return document


@lru_cache(maxsize=2)
def _bundled_families(filename):
    font_path = asset_root() / "fonts" / filename
    font_id = QFontDatabase.addApplicationFont(str(font_path)) if font_path.is_file() else -1
    return QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []


def _summary_font():
    if sys.platform == "win32" and "Arial" in QFontDatabase.families():
        # Qt's Windows PDF backend can omit text set in application-loaded fonts.
        return QFont("Arial")
    font = QFont()
    families = _bundled_families("NotoSans-Regular.ttf")
    font.setFamilies([*(families or [font.defaultFamily()]), *_bundled_families("NotoSansCJKhk-Regular.otf")])
    return font


def layout_banner(document, settings):
    width, height, margin = _printable_area(settings)
    pixels_per_point = settings.dpi / 72
    for scale in (1, 0.9, 0.8):
        document.setTextWidth(width / scale)
        if document.idealWidth() * scale <= width + 0.1 and document.size().height() * scale <= height:
            return margin, scale * pixels_per_point
    raise ValueError("Banner Sheet does not fit the selected print area. Choose a larger paper size.")


def paint_banner(painter, document, settings):
    margin, scale = layout_banner(document, settings)
    painter.save()
    try:
        painter.translate(settings.left + margin, settings.top + margin)
        painter.scale(scale, scale)
        document.drawContents(painter)
    finally:
        painter.restore()
