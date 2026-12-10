"""Bundled Tesseract OCR service for image-based PDF documents."""

from __future__ import annotations

import os
import tempfile
from collections import Counter
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from time import perf_counter

import pymupdf as fitz

from .capabilities import bundled_tesseract_runtime
from .diagnostics import log_lifecycle
from .io_atomic import atomic_output
from .measurement import copy_page_scales
from .ocr_language import OCR_LANGUAGE, normalize_ocr_language
from .pdf_io import set_safe_pdf_metadata, set_safe_pdf_toc, validate_pdf_file
from .platform_service import PlatformService
from .tasks import TaskCancelled

ProgressCallback = Callable[[int, int, str], None]
CancelCallback = Callable[[], bool]


class OCRMode(StrEnum):
    EXTRACT_TEXT = "extract_text"
    SEARCHABLE_PDF = "searchable_pdf"


@dataclass(frozen=True)
class OCRRequest:
    source_path: str
    pages: tuple[int, ...]
    mode: OCRMode = OCRMode.EXTRACT_TEXT
    language: str = OCR_LANGUAGE
    dpi: int = 300
    output_path: str | None = None
    password: str | None = None
    overwrite: bool = False
    skip_existing_text: bool = False


@dataclass(frozen=True)
class OCRResult:
    mode: OCRMode
    pages: tuple[int, ...]
    text: str = ""
    output_path: str | None = None
    skipped_pages: tuple[int, ...] = ()


class OCRError(RuntimeError):
    pass


@contextmanager
def _measure(timings: Counter, phase: str):
    started = perf_counter()
    try:
        yield
    finally:
        timings[phase] += (perf_counter() - started) * 1000


def run_ocr(
    request: OCRRequest,
    *,
    progress: ProgressCallback | None = None,
    is_cancelled: CancelCallback | None = None,
) -> OCRResult:
    """OCR selected pages using only the bundled Tesseract runtime."""
    executable, tessdata, runtime_error = bundled_tesseract_runtime()
    if executable is None or tessdata is None:
        raise OCRError(runtime_error or "The bundled Tesseract runtime is unavailable.")
    source = Path(request.source_path).expanduser().resolve()
    if not source.is_file():
        raise OCRError(f"Source PDF does not exist: {source}")
    try:
        language = normalize_ocr_language(request.language)
    except ValueError as exc:
        raise OCRError(str(exc)) from exc
    if not 72 <= request.dpi <= 600:
        raise OCRError("OCR DPI must be between 72 and 600.")

    searchable = request.mode == OCRMode.SEARCHABLE_PDF
    target = None
    if request.output_path:
        requested = Path(request.output_path).expanduser()
        target = requested.parent.resolve() / requested.name
    if searchable and target is None:
        raise OCRError("Choose an output path for the searchable PDF.")
    if target is not None:
        if target == source or (target.exists() and target.samefile(source)):
            raise OCRError("OCR output must not replace the original PDF.")
        if not request.overwrite and (target.exists() or target.is_symlink()):
            raise OCRError(f"Output already exists: {target.name}")

    env = os.environ.copy()
    env["TESSDATA_PREFIX"] = str(tessdata)
    cancel = is_cancelled or (lambda: False)
    text_pages: list[str] = []
    layer_paths: dict[int, Path] = {}
    skipped: list[int] = []
    timings: Counter = Counter(render_ms=0, png_write_ms=0, tesseract_ms=0, assembly_ms=0, validation_ms=0)
    retained_layer_bytes = peak_temp_bytes = 0
    text = ""

    try:
        with (
            fitz.open(source) as document,
            tempfile.TemporaryDirectory(prefix="pdfdocuedit-ocr-") as temp_value,
        ):
            if document.needs_pass and (
                not request.password or not document.authenticate(request.password)
            ):
                raise OCRError("The PDF password is missing or incorrect.")
            pages = tuple(dict.fromkeys(p for p in request.pages if 0 <= p < document.page_count))
            if not pages:
                raise OCRError("Choose at least one valid page for OCR.")
            temp_dir = Path(temp_value)
            total = len(pages)
            for position, page_number in enumerate(pages, start=1):
                _check_cancel(cancel)
                page = document.load_page(page_number)
                if searchable and request.skip_existing_text and page.get_text().strip():
                    skipped.append(page_number)
                    if progress:
                        progress(position, total, f"Skipped page {page_number + 1}: extractable text.")
                    continue
                if progress:
                    progress(
                        position - 1,
                        total,
                        f"OCR {source.name}: rendering page {page_number + 1}",
                    )
                image = temp_dir / f"page-{page_number + 1:06d}.png"
                output_base = temp_dir / f"ocr-{page_number + 1:06d}"
                command = [
                    str(executable),
                    str(image),
                    str(output_base),
                    "-l",
                    language,
                    "--dpi",
                    str(request.dpi),
                ]
                if searchable:
                    command.extend(["-c", "textonly_pdf=1", "pdf"])
                    expected = output_base.with_suffix(".pdf")
                else:
                    command.append("txt")
                    expected = output_base.with_suffix(".txt")
                try:
                    with _measure(timings, "render_ms"):
                        pixmap = page.get_pixmap(
                            matrix=fitz.Matrix(request.dpi / 72.0, request.dpi / 72.0),
                            alpha=False,
                        )
                    with _measure(timings, "png_write_ms"):
                        pixmap.save(image)
                    del pixmap
                    with _measure(timings, "tesseract_ms"):
                        result = PlatformService.run_cancellable(
                            command,
                            is_cancelled=cancel,
                            timeout=900,
                            cwd=temp_dir,
                            env=env,
                        )
                    if result.returncode != 0 or not expected.is_file():
                        detail = (result.stderr or result.stdout).strip()
                        raise OCRError(
                            f"OCR failed for {source.name}, page {page_number + 1}: "
                            f"{detail or 'Tesseract did not create output.'}"
                        )
                    output_bytes = expected.stat().st_size
                    peak_temp_bytes = max(
                        peak_temp_bytes, retained_layer_bytes + image.stat().st_size + output_bytes,
                    )
                finally:
                    image.unlink(missing_ok=True)
                _check_cancel(cancel)
                if searchable:
                    layer_paths[page_number] = expected
                    retained_layer_bytes += output_bytes
                else:
                    try:
                        text_pages.append(expected.read_text(encoding="utf-8", errors="replace"))
                    finally:
                        expected.unlink()
                if progress:
                    progress(
                        position,
                        total,
                        f"OCR {source.name}: completed page {page_number + 1}",
                    )

            _check_cancel(cancel)
            if not searchable:
                text = _join_page_text(pages, text_pages)
            if target is not None:
                with atomic_output(target, overwrite=request.overwrite) as staging:
                    with _measure(timings, "assembly_ms"):
                        if searchable:
                            _create_searchable_pdf(document, staging, layer_paths, cancel)
                        else:
                            staging.write_text(text, encoding="utf-8")
                    if searchable:
                        with _measure(timings, "validation_ms"):
                            validate_pdf_file(
                                staging, expected_page_count=document.page_count,
                                password=request.password if not layer_paths else None,
                                is_cancelled=cancel,
                            )
                    peak_temp_bytes = max(peak_temp_bytes, retained_layer_bytes + staging.stat().st_size)
                    _check_cancel(cancel)
    except FileExistsError as exc:
        if target is not None and str(target) in (exc.filename, exc.filename2):
            raise OCRError(f"Output already exists: {target.name}") from exc
        raise
    log_lifecycle(
        "ocr.performance", dpi=request.dpi, ocr_pages=total - len(skipped),
        skipped_pages=len(skipped), peak_temp_bytes=peak_temp_bytes, **timings,
    )
    return OCRResult(request.mode, pages, text, str(target) if target else None, tuple(skipped))


def _join_page_text(pages: tuple[int, ...], values: list[str]) -> str:
    sections = [
        f"===== Page {page + 1} =====\n{text.rstrip()}"
        for page, text in zip(pages, values, strict=True)
    ]
    return "\n\n".join(sections).rstrip() + "\n"


def _create_searchable_pdf(
    original: fitz.Document,
    target: Path,
    layers: dict[int, Path],
    is_cancelled: CancelCallback,
) -> None:
    if not layers:
        original.save(target, encryption=fitz.PDF_ENCRYPT_KEEP, no_new_id=True)
        return
    with fitz.open() as output:
        output.insert_pdf(original)
        copy_page_scales(original, output, list(range(original.page_count)), 0)
        set_safe_pdf_metadata(output, original.metadata)
        set_safe_pdf_toc(output, original.get_toc())
        for page_number, layer_path in layers.items():
            _check_cancel(is_cancelled)
            with fitz.open(layer_path) as layer:
                page = output.load_page(page_number)
                # Tesseract sees the rotated crop. Map its text back to the
                # page's unrotated coordinates so it follows the scanned image.
                rotation = page.rotation
                if rotation:
                    page.set_rotation(0)
                try:
                    page.show_pdf_page(page.rect, layer, 0, rotate=rotation, overlay=True)
                finally:
                    if rotation:
                        page.set_rotation(rotation)
        output.save(target, garbage=4, deflate=True)


def _check_cancel(is_cancelled: CancelCallback) -> None:
    if is_cancelled():
        raise TaskCancelled

