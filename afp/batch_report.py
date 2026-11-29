"""Folder enumeration and Excel serialization with no document parsing in the host."""
from __future__ import annotations

import os
from pathlib import Path

from .snapshot import capture_signatures, no_reparse

FILES_HEADER = ("File", "Source pages", "Envelopes (top-level groups)", "Nested groups",
                "Ungrouped pages", "Verified sheets", "Read status", "Notes")
MEDIA_HEADER = ("File", "AFP Media Type", "Source pages", "Verified sheets", "Media status", "Notes")
MAX_ROWS = 1_048_576


def _check():
    pass


def detect_format(path):
    # Called in the worker before opening an immutable source. The engine
    # still validates every record, including trailing data and RDW limits.
    size = path.stat().st_size
    with path.open("rb") as stream:
        prefix = stream.read(13)

    def valid_header(header):
        return (len(header) >= 9 and header[0] == 0x5A and header[3] == 0xD3
                and int.from_bytes(header[1:3], "big") >= 8)

    standard = valid_header(prefix) and int.from_bytes(prefix[1:3], "big") + 1 <= size
    length = int.from_bytes(prefix[:2], "big")
    rdw = (valid_header(prefix[4:]) and prefix[2:4] == b"\0\0" and 13 <= length <= min(size, 32760)
           and int.from_bytes(prefix[5:7], "big") + 5 <= length)
    if standard == rdw:
        raise ValueError("AFP framing could not be identified. Select Standard or RDW if known.")
    return "standard" if standard else "rdw"


def enumerate_sources(folder, form_defs, check_cancelled=_check):
    folder = Path(folder)
    if not folder.is_absolute() or str(folder).startswith(("\\\\", "//")):
        raise ValueError("Select a local AFP folder.")
    folder = no_reparse(folder)
    form_signatures = capture_signatures(form_defs)
    form_identity = {signature[:2] for _, signature in form_signatures}
    sources = []
    with os.scandir(folder) as listing:
        for entry in listing:
            check_cancelled()
            if Path(entry.name).suffix.casefold() != ".afp" or entry.is_dir(follow_symlinks=False):
                continue
            path = folder / entry.name
            try:
                _, signature = capture_signatures((path,))[0]
            except (ValueError, OSError):
                sources.append((path, None))
            else:
                if signature[:2] not in form_identity:
                    sources.append((path, signature))
            if len(sources) >= MAX_ROWS:
                raise ValueError("The folder exceeds the Excel file-row limit. Select a smaller batch.")
    sources.sort(key=lambda item: (item[0].name.casefold(), item[0].name))
    return sources, form_signatures


def write_workbook(destination, rows, check_cancelled=_check):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    from openpyxl.styles import Font, PatternFill

    media_count = sum(len(row.get("media", ())) for row in rows)
    if len(rows) >= MAX_ROWS or media_count >= MAX_ROWS:
        raise ValueError("The report exceeds the Excel row limit. Select a smaller batch.")
    workbook = Workbook(write_only=True)
    files = workbook.create_sheet("Files")
    media = workbook.create_sheet("Media usage")

    def append(sheet, values, header=False):
        cells = []
        for value in values:
            if isinstance(value, str):
                value = ILLEGAL_CHARACTERS_RE.sub("\ufffd", value)
            cell = WriteOnlyCell(sheet, value=value)
            if isinstance(value, str):
                cell.data_type = "s"
            if header:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = PatternFill("solid", fgColor="26486F")
            cells.append(cell)
        sheet.append(cells)

    try:
        for sheet, header, last, widths in (
            (files, FILES_HEADER, len(rows) + 1, (35, 16, 32, 16, 18, 18, 16, 72)),
            (media, MEDIA_HEADER, media_count + 1, (35, 28, 16, 18, 20, 72)),
        ):
            sheet.freeze_panes = "A2"
            sheet.auto_filter.ref = f"A1:{chr(64 + len(header))}{last}"
            for index, width in enumerate(widths, 1):
                sheet.column_dimensions[chr(64 + index)].width = width
            append(sheet, header, header=True)
        for row in rows:
            check_cancelled()
            append(files, [row.get(key) for key in
                           ("filename", "pages", "groups", "nested", "ungrouped", "sheets", "status", "note")])
            for item in row.get("media", ()):
                check_cancelled()
                append(media, [row["filename"], item["media_type"] if item["media_type"] is not None else "Undetermined",
                               item["pages"], item["sheets"], item["status"], item["note"]])
        check_cancelled()
        workbook.save(destination)
    finally:
        # In write-only mode openpyxl normally removes the per-sheet spool on
        # save. Cancellation can also happen before save gets that far.
        for sheet in workbook.worksheets:
            if not sheet.closed:
                sheet.close()
            if sheet._writer is not None and os.path.isfile(sheet._writer.out):
                sheet._writer.cleanup()
        workbook.close()
