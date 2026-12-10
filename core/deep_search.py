"""Detailed, streaming PDF folder search and report data.

The older ``core.tools.deep_search`` interface remains available to callers that
expect one snippet per matching page.  This module provides occurrence-level
results for the Deep Search window and its exports.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from pathlib import Path

import pymupdf as fitz

from core.tools import ToolError, _pdf_files


@dataclass(frozen=True, slots=True)
class SearchHit:
    path: str
    filename: str
    page: int  # one-based for display and export
    keyword: str
    source: str  # "text" or "barcode"
    context: str
    position: int
    edit_distance: int | None = None

    @property
    def source_label(self) -> str:
        if self.edit_distance is not None:
            return f"Text · edit distance {self.edit_distance}"
        return self.source.title()


@dataclass(frozen=True, slots=True)
class SearchFile:
    path: str
    filename: str
    pages: int
    matching_pages: int
    matches: int
    no_text: bool


@dataclass(frozen=True, slots=True)
class SearchIssue:
    path: str
    filename: str
    message: str


@dataclass(frozen=True, slots=True)
class SearchBatch:
    hits: tuple[SearchHit, ...] = ()
    file: SearchFile | None = None
    issue: SearchIssue | None = None
    file_order: int = 0
    staged: bool = False


@dataclass(frozen=True, slots=True)
class SearchRun:
    folder: str
    keywords: tuple[str, ...]
    files_found: int
    files_processed: int
    matching_files: int
    matches: int
    errors: int
    no_text_files: int


def parse_keywords(query: str) -> tuple[str, ...]:
    """Parse comma-separated literal terms, removing case-insensitive duplicates."""
    result: list[str] = []
    seen: set[str] = set()
    for part in query.split(","):
        keyword = part.strip()
        folded = keyword.casefold()
        if keyword and folded not in seen:
            result.append(keyword)
            seen.add(folded)
    if not result:
        raise ToolError("Enter text to search for.")
    return tuple(result)


def _context(value: str, start: int, end: int) -> str:
    return " ".join(value[max(0, start - 60):min(len(value), end + 90)].split())


def _matches(
    value: str,
    patterns: tuple[tuple[str, re.Pattern[str]], ...],
    path: str,
    filename: str,
    page: int,
    source: str,
) -> list[SearchHit]:
    found: list[SearchHit] = []
    for keyword, pattern in patterns:
        for match in pattern.finditer(value):
            found.append(SearchHit(
                path, filename, page, keyword, source,
                _context(value, match.start(), match.end()), match.start(),
            ))
    found.sort(key=lambda hit: (hit.position, hit.keyword.casefold()))
    return found


class ExactTextMatcher:
    """Skip impossible ASCII literals while preserving Python regex Unicode semantics."""

    def __init__(self, patterns):
        self.patterns = patterns
        self.prefilter = tuple((item, item[0].lower() if item[0].isascii() else None) for item in patterns)

    def match(self, value, path, filename, page):
        candidates = self.patterns
        if len(candidates) > 1 and value.isascii():
            text = value.lower()
            candidates = tuple(item for item, needle in self.prefilter if needle is None or needle in text)
        return _matches(value, candidates, path, filename, page, "text")


def load_barcode_decoder():
    """Check the Python decoder required by Deep Search, including its native library."""
    try:
        from PIL import Image
        from pyzbar.pyzbar import decode
    except (ImportError, OSError) as exc:
        raise ToolError("Barcode search unavailable: Pillow, pyzbar or the ZBar library could not be loaded. "
                        "Turn off Include barcode content to search text.") from exc
    return Image.frombytes, decode


def _barcode_values(page: fitz.Page, decoder) -> Iterable[str]:
    """Decode each barcode independently so occurrence counts remain accurate."""
    frombytes, decode = decoder
    pixmap = page.get_pixmap(dpi=150, alpha=False)
    image = frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    return tuple(item.data.decode("utf-8", errors="replace") for item in decode(image))


def _fuzzy_matches(page, textpage, keywords, path, filename, page_number, is_cancelled):
    found = []
    for keyword in keywords:
        if is_cancelled and is_cancelled():
            break
        for match in page.search_for_fuzzy(keyword, max_edits=1, textpage=textpage):
            rect = match["quads"][0].rect
            found.append((rect.y0, rect.x0, keyword, match["text"], match["distance"]))
    found.sort(key=lambda item: item[:2])
    return [
        SearchHit(path, filename, page_number, keyword, "text", context, position, distance)
        for position, (_, _, keyword, context, distance) in enumerate(found)
    ]


def discover_files(folder_path: str | Path, include_subfolders: bool):
    folder = Path(folder_path).expanduser().resolve()
    if not folder.is_dir():
        raise ToolError("Choose a valid folder to search.")
    return folder, _pdf_files(folder, include_subfolders)


def compile_patterns(keywords):
    return tuple((term, re.compile(re.escape(term), re.IGNORECASE)) for term in keywords)


def scan_file(path, matcher, *, barcode_decoder=None, fuzzy_keywords=(), batch_size=200,
              progress=None, is_cancelled=lambda: False, open_document=fitz.open):
    """Scan one file using the same text page and hit generation in all workers."""
    pending = []
    path_text, filename = str(path), path.name
    file_matches = matching_pages = searchable_pages = 0
    try:
        with open_document(path) as document:
            page_count = len(document)
            for page_number, page in enumerate(document, 1):
                if is_cancelled():
                    return
                if progress:
                    progress(page_number, page_count)
                textpage = page.get_textpage(flags=(fitz.TEXT_PRESERVE_WHITESPACE
                    | fitz.TEXT_PRESERVE_LIGATURES | fitz.TEXT_MEDIABOX_CLIP)) if fuzzy_keywords else None
                content = page.get_text(textpage=textpage) if fuzzy_keywords else page.get_text()
                searchable_pages += bool(content.strip())
                hits = (
                    _fuzzy_matches(page, textpage, fuzzy_keywords, path_text, filename, page_number, is_cancelled)
                    if fuzzy_keywords else matcher.match(content, path_text, filename, page_number)
                )
                if is_cancelled():
                    return
                if barcode_decoder is not None:
                    try:
                        values = _barcode_values(page, barcode_decoder)
                    except Exception as exc:
                        raise ToolError(f"Barcode scan failed on page {page_number}: {exc}") from exc
                    for value in values:
                        hits.extend(_matches(value, matcher.patterns, path_text, filename, page_number, "barcode"))
                matching_pages += bool(hits)
                file_matches += len(hits)
                for hit in hits:
                    pending.append(hit)
                    if len(pending) >= batch_size:
                        yield SearchBatch(hits=tuple(pending))
                        pending.clear()
            if is_cancelled():
                return
    except Exception as exc:
        yield SearchBatch(issue=SearchIssue(path_text, filename, str(exc) or exc.__class__.__name__))
        return
    if pending:
        yield SearchBatch(hits=tuple(pending))
    yield SearchBatch(file=SearchFile(path_text, filename, page_count, matching_pages, file_matches,
                                     page_count > 0 and searchable_pages == 0))


def search_folder_detailed(
    folder_path: str | Path,
    query: str,
    include_subfolders: bool = True,
    search_barcodes: bool = False,
    *,
    on_batch: Callable[[SearchBatch], None],
    progress: Callable[[int, int, str], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
    batch_size: int = 200,
    fuzzy_text: bool = False,
    discovered: tuple[Path, list[Path]] | None = None,
) -> SearchRun:
    """Stream occurrence-level results without retaining them all in RAM."""
    keywords = parse_keywords(query)
    barcode_decoder = load_barcode_decoder() if search_barcodes else None
    if fuzzy_text:
        if any(len(" ".join(term.casefold().split())) < 2 for term in keywords):
            raise ToolError("Each fuzzy search term must contain at least two characters.")
        if not hasattr(fitz.Page, "search_for_fuzzy"):
            raise ToolError("Fuzzy text matching requires PyMuPDF 2.2.")
    folder, files = discovered if discovered is not None else discover_files(folder_path, include_subfolders)
    matcher = ExactTextMatcher(compile_patterns(keywords))
    cancelled = is_cancelled or (lambda: False)
    processed = matched_files = matches = errors = no_text_files = 0

    for path in files:
        if cancelled():
            break
        def page_progress(number, total, *, completed=processed, filename=path.name):
            if progress:
                progress(completed, len(files), f"{filename} · page {number}/{total}")

        for batch in scan_file(path, matcher, barcode_decoder=barcode_decoder,
                               fuzzy_keywords=keywords if fuzzy_text else (), batch_size=batch_size,
                               progress=page_progress, is_cancelled=cancelled):
            on_batch(replace(batch, staged=True) if barcode_decoder is not None else batch)
            if batch.file:
                matches += batch.file.matches
                matched_files += bool(batch.file.matches)
                no_text_files += batch.file.no_text
            if batch.file or batch.issue:
                errors += bool(batch.issue)
                processed += 1
                if progress:
                    progress(processed, len(files), path.name)
    return SearchRun(
        str(folder), keywords, len(files), processed, matched_files,
        matches, errors, no_text_files,
    )
