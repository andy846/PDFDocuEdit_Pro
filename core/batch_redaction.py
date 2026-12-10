"""Single-document reviewed redaction and verified delivery."""
from __future__ import annotations

import ctypes
import hashlib
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

import pymupdf as fitz
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell

from .annotations import apply_redaction_marks
from .pdf_engine import DOCUMENT_LOCK, PdfEngine
from .pdf_operations.analysis import check_cancel, file_hash, open_pdf
from .redaction_verify import (
    Evidence,
    affected_content,
    clear_page,
    inspect_page,
    verify_page,
    verify_resources,
)


@dataclass(frozen=True)
class ReviewSource:
    data: bytes = field(repr=False)
    identity: tuple[str, int]
    sha256: str
    path: Path | None
    disk_hash: str | None
    password: str | None = field(repr=False)
    permissions: int | None
    count: int


@dataclass(frozen=True)
class RegionRule:
    number: int
    anchor: int
    box: tuple[float, float, float, float]
    repeat: bool


@dataclass(frozen=True)
class Candidate:
    box: tuple[float, float, float, float] | None
    rules: tuple[str, ...]


@dataclass(frozen=True)
class ReviewScan:
    pages: dict[int, tuple[Candidate, ...]]
    labels: dict[int, str]
    no_text: tuple[int, ...]
    blocker: str = ''


def capture_source(engine, identity=None, *, is_cancelled=None):
    check_cancel(is_cancelled)
    path = engine.original_path
    before = file_hash(path, is_cancelled) if path is not None else None
    with DOCUMENT_LOCK:
        current = engine.document_id, engine.revision
        if not engine.is_loaded() or (identity is not None and identity != current) or path != engine.original_path:
            raise ValueError('The PDF changed. Open a new review.')
        doc = engine.document
        if engine.has_digital_signatures() or doc.xref_get_key(doc.pdf_catalog(), 'Perms')[0] != 'null':
            raise ValueError('Signed PDFs cannot be delivered by Batch Redaction Review.')
        security = engine.copy_security_context()
        password, permissions = security['output_password'], security['output_permissions']
        count = doc.page_count
        data = doc.tobytes(encryption=fitz.PDF_ENCRYPT_KEEP)
    if path is not None and file_hash(path, is_cancelled) != before:
        raise ValueError('The source PDF changed. Open a new review.')
    check_cancel(is_cancelled)
    return ReviewSource(data, current, hashlib.sha256(data).hexdigest(), path, before, password, permissions, count)


def _geometry(page):
    return tuple(page.cropbox), tuple(page.mediabox), page.rotation, tuple(page.rect)


def _page_lines(page):
    flags = fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES
    for block in page.get_text('rawdict', flags=flags)['blocks']:
        for line in block.get('lines', ()):
            chars = [char for span in line['spans'] for char in span['chars']]
            value = ''.join(char['c'] for char in chars)
            # rawdict normally provides one Unicode code point per character.
            # Explicitly map offsets for PDF encodings which return a sequence.
            boundaries = {0: 0}
            offset = 0
            for index, char in enumerate(chars, 1):
                offset += len(char['c'])
                boundaries[offset] = index
            yield value, boundaries, chars


def _exact_matches(line, query):
    value, boundaries, chars = line
    start = value.find(query)
    while start >= 0:
        end = start + len(query)
        if start in boundaries and end in boundaries:
            rect = fitz.Rect()
            for char in chars[boundaries[start]:boundaries[end]]:
                rect |= fitz.Rect(char['bbox'])
            if not rect.is_empty and not rect.is_infinite:
                yield tuple(rect)
        start = value.find(query, start + 1)


def _document_blocker(doc, check):
    if doc.get_ocgs():
        return 'PDFs with optional content layers require a separate redaction verification workflow.'
    for page in doc:
        check()
        if list(page.annots(types=[fitz.PDF_ANNOT_REDACT]) or ()):
            return f'Page {page.number + 1}: apply or remove existing manual redaction marks before reviewing this PDF.'
    return ''


def scan_review(source, pages, queries, regions, *, progress=None, is_cancelled=None):
    if not (queries or regions) or any(not query.strip() or '\n' in query or '\r' in query for query in queries):
        raise ValueError('Enter at least one single-line search term or draw a region.')
    selected = sorted(set(pages))
    matches, labels, no_text = {}, {}, []
    with DOCUMENT_LOCK:
        doc = fitz.open(stream=source.data, filetype='pdf')
    try:
        with DOCUMENT_LOCK:
            blocker = _document_blocker(doc, lambda: check_cancel(is_cancelled))
            anchors = {rule.anchor: _geometry(doc[rule.anchor]) for rule in regions if rule.repeat}
        for done, index in enumerate(selected, 1):
            check_cancel(is_cancelled)
            with DOCUMENT_LOCK:
                page = doc[index]
                labels[index] = page.get_label()
                positions, exceptions = {}, []
                geometry = _geometry(page) if anchors else None
                if queries:
                    has_text = False
                    for line in _page_lines(page):
                        check_cancel(is_cancelled)
                        has_text |= bool(line[0].strip())
                        for number, query in enumerate(queries, 1):
                            for box in _exact_matches(line, query):
                                positions.setdefault(box, {})[f'Text {number}'] = None
                    if not has_text:
                        no_text.append(index)
                for rule in regions:
                    label = f'Region {rule.number}'
                    if index == rule.anchor or rule.repeat and geometry == anchors[rule.anchor]:
                        positions.setdefault(rule.box, {})[label] = None
                    elif rule.repeat:
                        exceptions.append(Candidate(None, (label,)))
                if positions or exceptions:
                    matches[index] = tuple([Candidate(box, tuple(rules)) for box, rules in positions.items()] + exceptions)
            if progress:
                progress(done, len(selected), 'Scanning PDF pages')
    finally:
        with DOCUMENT_LOCK:
            doc.close()
    return ReviewScan(matches, labels, tuple(no_text), blocker)


def collect_candidates(source, pages, *, text=None, region=None, progress=None, is_cancelled=None):
    """Compatibility entry point for callers with one text or region rule."""
    if (text is None) == (region is None) or text == '' or text and ('\n' in text or '\r' in text):
        raise ValueError('Enter one exact line of text or draw a region.')
    queries = (text,) if text is not None else ()
    regions = (RegionRule(1, region[0], tuple(region[1]), True),) if region is not None else ()
    result = scan_review(source, pages, queries, regions, progress=progress, is_cancelled=is_cancelled)
    return {index: tuple(hit.box for hit in hits) if hits[0].box is not None else None
            for index, hits in result.pages.items()}


def preview_page(source, index, boxes, *, with_review_status=False):
    """Read one source page at bounded preview resolution."""
    from PyQt6.QtGui import QImage

    with DOCUMENT_LOCK, fitz.open(stream=source.data, filetype='pdf') as doc:
        page = doc[index]
        factor = min(2., 1700 / max(page.rect.width, page.rect.height))
        pix = page.get_pixmap(matrix=fitz.Matrix(factor, factor), colorspace=fitz.csRGB, alpha=False)
        image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
        rects = tuple(fitz.Rect(box) for box in boxes or ())
        issue = None
        if with_review_status and rects:
            try:
                affected = inspect_page(page, rects).effects
            except ValueError as exc:
                issue = str(exc)
                affected = affected_content(page, rects)
        else:
            affected = affected_content(page, rects) if rects else ()
        effects = [tuple(rect) for rect in affected if not any(r.contains(rect) for r in rects)]
        result = image, tuple(page.rect), tuple(page.derotation_matrix), tuple(page.rotation_matrix), effects
        return (*result, issue) if with_review_status else result


def approved_rectangles(boxes, choices, index):
    reviewed = []
    for box, choice in zip(boxes or (), choices, strict=True):
        if box is None and choice:
            raise ValueError(f'Page {index + 1}: redraw or exclude the region with different geometry.')
        if box is not None:
            reviewed.append((fitz.Rect(box), choice))
    accepted = [rect for rect, choice in reviewed if choice]
    excluded = [rect for rect, choice in reviewed if choice is False]
    if any(rect.intersects(other) for rect in accepted for other in excluded):
        raise ValueError(f'Page {index + 1}: overlapping candidates must have the same review decision.')
    return tuple(dict.fromkeys(tuple(rect) for rect in accepted))


def preflight_review(source, proposed, *, progress=None, is_cancelled=None):
    """Return only actionable issues for the proposed decisions, without editing."""
    errors = {}
    with DOCUMENT_LOCK:
        doc = fitz.open(stream=source.data, filetype='pdf')
    try:
        for done, (index, (boxes, choices)) in enumerate(proposed.items(), 1):
            check_cancel(is_cancelled)
            try:
                rects = tuple(map(fitz.Rect, approved_rectangles(boxes, choices, index)))
                if rects:
                    with DOCUMENT_LOCK:
                        evidence = inspect_page(doc[index], rects)
                    if any(not any(r.contains(effect) for r in rects) for effect in evidence.effects):
                        errors[index] = (None, 'Content outside a candidate may also be removed. Review this page individually.')
            except ValueError as exc:
                errors[index] = (str(exc), None)
            if progress:
                progress(done, len(proposed), 'Checking selected pages')
    finally:
        with DOCUMENT_LOCK:
            doc.close()
    return errors


def _exclusive_rename(stage, target):
    if os.name == 'nt':
        os.rename(stage, target)
        return
    libc = ctypes.CDLL(None, use_errno=True)
    if sys.platform == 'darwin':
        rename = libc.renamex_np
        rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        result = rename(os.fsencode(stage), os.fsencode(target), 4)  # RENAME_EXCL
    elif sys.platform.startswith('linux') and hasattr(libc, 'renameat2'):
        rename = libc.renameat2
        rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        result = rename(-100, os.fsencode(stage), -100, os.fsencode(target), 1)  # RENAME_NOREPLACE
    else:
        raise ValueError('This volume does not provide exclusive publication.')
    if result:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(target))


def _report(path, source, output_hash, candidates, choices, labels):
    book = Workbook(write_only=True)
    job = book.create_sheet('Job')
    job.append(['Snapshot SHA-256', source.sha256])
    job.append(['Output SHA-256', output_hash])
    job.append(['Status', 'Verified approved regions'])
    job.append(['Scope', 'Approved page content only. Other content remains in the PDF.'])
    pages = book.create_sheet('Pages')
    pages.append(['SourcePage', 'PageLabel', 'Candidates', 'Approved', 'Text', 'Image', 'Vector'])
    for page, boxes in sorted(candidates.items()):
        label = WriteOnlyCell(pages, value=labels[page])
        label.data_type = 's'
        approved = sum(choices[page])
        status = 'Passed' if approved else 'Excluded'
        pages.append([page + 1, label, len(boxes or ()), approved, status, status, status])
    book.save(path)


def deliver(source, candidates, choices, target, *, include_report=True, current=lambda: True, progress=None,
            is_cancelled=None):
    def check():
        check_cancel(is_cancelled)
        if not current():
            raise ValueError('The PDF changed. Open a new review.')

    def check_file():
        check()
        if source.path is not None and file_hash(source.path, is_cancelled) != source.disk_hash:
            raise ValueError('The source PDF changed. Open a new review.')

    selected = {}
    if choices.keys() != candidates.keys():
        raise ValueError('Review every candidate page before delivery.')
    for page, boxes in sorted(candidates.items()):
        if not 0 <= page < source.count or len(choices[page]) != len(boxes or ()) or any(type(v) is not bool for v in choices[page]):
            raise ValueError('Review every candidate before delivery.')
        accepted = approved_rectangles(boxes, choices[page], page)
        if accepted:
            selected[page] = accepted
    if not selected:
        raise ValueError('Approve at least one area before delivery.')
    check_file()
    if hashlib.sha256(source.data).hexdigest() != source.sha256:
        raise ValueError('The reviewed PDF snapshot changed.')
    target = Path(target).absolute()
    if target.exists() or target.is_symlink():
        message = 'Choose a new delivery folder.' if include_report else 'Choose a new PDF filename.'
        raise FileExistsError(message)
    if not include_report and target.suffix.lower() != '.pdf':
        raise ValueError('Choose a PDF filename ending in .pdf.')

    with TemporaryDirectory(prefix='.redaction-', dir=target.parent) as work:
        stage = Path(work) / 'delivery'
        stage.mkdir()
        output = stage / 'redacted.pdf'
        engine = PdfEngine.private_snapshot(source.data, output_password=source.password, output_permissions=source.permissions)
        inventory = {}
        labels = {}
        try:
            with DOCUMENT_LOCK:
                doc = engine.document
                if doc.get_ocgs():
                    raise ValueError('PDFs with optional content layers require a separate redaction verification workflow.')
            for index in range(source.count):
                check()
                with DOCUMENT_LOCK:
                    page = doc[index]
                    if list(page.annots(types=[fitz.PDF_ANNOT_REDACT]) or ()):
                        raise ValueError('Apply or remove existing manual redaction marks before reviewing this PDF.')
                    if page.number in candidates:
                        labels[page.number] = page.get_label()
            for done, (index, boxes) in enumerate(selected.items(), 1):
                check()
                with DOCUMENT_LOCK:
                    rects = tuple(map(fitz.Rect, boxes))
                    inventory[index] = clear_page(doc, index, rects, apply_redaction_marks)
                if progress:
                    progress(done, len(selected) + source.count, 'Applying reviewed redactions')
            engine.mark_modified(requires_sanitized_save=True)
            engine.save(output)
        finally:
            engine.close()
        with DOCUMENT_LOCK:
            reference = fitz.open(stream=source.data, filetype='pdf')
        result = None
        try:
            with DOCUMENT_LOCK:
                result = open_pdf(output, source.password or '')
                if result.page_count != reference.page_count or result.is_repaired:
                    raise ValueError('Reopened PDF page count or structure did not reconcile.')
                if source.password and (not result._pdf_operation_encrypted or source.permissions != result.permissions):
                    raise ValueError('Reopened PDF protection or permissions did not reconcile.')
                if not source.password and (reference.metadata['encryption'] != result.metadata['encryption']
                                            or reference.permissions != result.permissions):
                    raise ValueError('Reopened PDF security settings did not reconcile.')
            unchanged = Evidence((), (), ())
            for index in range(source.count):
                check()
                with DOCUMENT_LOCK:
                    before, after = reference[index], result[index]
                    if _geometry(before) != _geometry(after):
                        raise ValueError(f'Page {index + 1}: reopened geometry did not reconcile.')
                    evidence = inventory.get(index, unchanged)
                    verify_page(before, after, evidence)
                if progress:
                    progress(len(selected) + index + 1, len(selected) + source.count, 'Verifying reopened PDF content')
            with DOCUMENT_LOCK:
                verify_resources(result, inventory.values(), check)
        finally:
            with DOCUMENT_LOCK:
                if result is not None:
                    result.close()
                reference.close()
        if include_report:
            _report(stage / 'review.xlsx', source, file_hash(output, is_cancelled), candidates, choices, labels)
        check_file()
        with DOCUMENT_LOCK:
            check()
            _exclusive_rename(stage if include_report else output, target)
    return target
