from __future__ import annotations

from pathlib import Path

import fitz
import pytest

import core.ocr as ocr_module
from core.ocr import OCRError, OCRMode, OCRRequest, run_ocr
from core.platform_service import ProcessResult
from core.tasks import TaskCancelled


def make_pdf(path: Path, pages: int = 2) -> Path:
    with fitz.open() as document:
        for index in range(pages):
            page = document.new_page(width=595, height=842)
            page.draw_rect(fitz.Rect(40, 40, 555, 802), color=(0, 0, 0))
            page.insert_text((72, 100), f"Original {index + 1}")
        document.save(path)
    return path


def fake_runtime(tmp_path: Path, monkeypatch) -> None:
    executable = tmp_path / "tesseract.exe"
    tessdata = tmp_path / "tessdata"
    executable.write_bytes(b"fake")
    tessdata.mkdir()
    monkeypatch.setattr(
        ocr_module,
        "bundled_tesseract_runtime",
        lambda: (executable, tessdata, ""),
    )


def fake_tesseract(command, **_kwargs) -> ProcessResult:
    output = Path(command[2])
    if command[-1] == "txt":
        output.with_suffix(".txt").write_text("繁體中文 English\n", encoding="utf-8")
    else:
        with fitz.open() as layer:
            page = layer.new_page(width=595, height=842)
            page.insert_text((72, 100), "SEARCHABLE OCR TEXT")
            layer.save(output.with_suffix(".pdf"))
    return ProcessResult(0, "", "")


def test_extract_text_utf8_selected_pages_and_atomic_output(tmp_path, monkeypatch) -> None:
    fake_runtime(tmp_path, monkeypatch)
    monkeypatch.setattr(ocr_module.PlatformService, "run_cancellable", fake_tesseract)
    source = make_pdf(tmp_path / "來源 文件.pdf", pages=3)
    original = source.read_bytes()
    output = tmp_path / "輸出_OCR.txt"
    progress: list[tuple[int, int, str]] = []

    result = run_ocr(
        OCRRequest(
            str(source),
            (0, 2),
            OCRMode.EXTRACT_TEXT,
            output_path=str(output),
        ),
        progress=lambda current, total, message: progress.append(
            (current, total, message)
        ),
    )

    assert result.pages == (0, 2)
    assert "===== Page 1 =====" in result.text
    assert "===== Page 3 =====" in result.text
    assert "繁體中文 English" in output.read_text(encoding="utf-8")
    assert source.read_bytes() == original
    assert progress[-1][:2] == (2, 2)
    assert not list(tmp_path.glob(".*-*.txt"))


def test_searchable_pdf_keeps_unselected_pages_and_source(tmp_path, monkeypatch) -> None:
    fake_runtime(tmp_path, monkeypatch)
    monkeypatch.setattr(ocr_module.PlatformService, "run_cancellable", fake_tesseract)
    source = make_pdf(tmp_path / "scan.pdf", pages=2)
    original = source.read_bytes()
    output = tmp_path / "scan_OCR.pdf"

    result = run_ocr(
        OCRRequest(
            str(source),
            (1,),
            OCRMode.SEARCHABLE_PDF,
            output_path=str(output),
        )
    )

    assert result.output_path == str(output.resolve())
    assert source.read_bytes() == original
    with fitz.open(output) as document:
        assert document.page_count == 2
        assert "SEARCHABLE OCR TEXT" not in document.load_page(0).get_text()
        assert "SEARCHABLE OCR TEXT" in document.load_page(1).get_text()
        assert document.load_page(0).rect == fitz.Rect(0, 0, 595, 842)


@pytest.mark.parametrize("mode", list(OCRMode))
def test_releases_page_artifacts_before_rendering_the_next_page(tmp_path, monkeypatch, mode):
    fake_runtime(tmp_path, monkeypatch)
    source = make_pdf(tmp_path / "source.pdf", 3)
    target = tmp_path / ("out.pdf" if mode == OCRMode.SEARCHABLE_PDF else "out.txt")
    workspaces = set()
    completed = []

    def track_tesseract(command, **kwargs):
        image = Path(command[1])
        workspaces.add(image.parent)
        assert list(image.parent.glob("*.png")) == [image]
        assert not list(image.parent.glob("*.txt"))
        result = fake_tesseract(command, **kwargs)
        completed.append(image.name)
        return result

    monkeypatch.setattr(ocr_module.PlatformService, "run_cancellable", track_tesseract)
    result = run_ocr(OCRRequest(str(source), (0, 2, 1), mode, output_path=str(target)))
    assert result.pages == (0, 2, 1)
    assert completed == ["page-000001.png", "page-000003.png", "page-000002.png"]
    assert all(not folder.exists() for folder in workspaces)
    assert target.is_file()


@pytest.mark.parametrize("all_skipped", [False, True])
def test_searchable_skip_extractable_text_preserves_selected_order_and_validates_output(
    tmp_path, monkeypatch, all_skipped
):
    fake_runtime(tmp_path, monkeypatch)
    source = make_pdf(tmp_path / "layered.pdf")
    if not all_skipped:
        with fitz.open(source) as doc:
            doc.new_page(width=300, height=420).set_rotation(90)
            doc.saveIncr()
    destination = tmp_path / "copy.pdf"
    commands = []

    def track_tesseract(command, **kwargs):
        commands.append(Path(command[1]).name)
        return fake_tesseract(command, **kwargs)

    monkeypatch.setattr(ocr_module.PlatformService, "run_cancellable", track_tesseract)
    pages = (1, 0) if all_skipped else (2, 0)
    result = run_ocr(OCRRequest(
        str(source), pages, OCRMode.SEARCHABLE_PDF, output_path=str(destination), skip_existing_text=True,
    ))
    assert result.pages == pages
    assert result.skipped_pages == ((1, 0) if all_skipped else (0,))
    assert commands == ([] if all_skipped else ["page-000003.png"])
    with fitz.open(source) as original, fitz.open(destination) as output:
        assert [page.rotation for page in output] == [page.rotation for page in original]
        assert [page.rect for page in output] == [page.rect for page in original]
        assert "Original 1" in output[0].get_text()
        assert "SEARCHABLE OCR TEXT" not in output[0].get_text()
        assert "Original 2" in output[1].get_text()
        if not all_skipped:
            assert "SEARCHABLE OCR TEXT" in output[2].get_text()


def test_all_skipped_searchable_copy_keeps_original_encryption(tmp_path, monkeypatch):
    fake_runtime(tmp_path, monkeypatch)
    source, target = tmp_path / "encrypted.pdf", tmp_path / "copy.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), "Extractable text")
        doc.save(source, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="reader", owner_pw="owner")
    original = source.read_bytes()
    result = run_ocr(OCRRequest(
        str(source), (0,), OCRMode.SEARCHABLE_PDF, output_path=str(target),
        password="reader", skip_existing_text=True,
    ))
    assert source.read_bytes() == original
    assert result.skipped_pages == (0,)
    with fitz.open(target) as copy:
        assert copy.needs_pass and copy.authenticate("reader")
        assert copy[0].get_text().strip() == "Extractable text"


@pytest.mark.parametrize("mode", list(OCRMode))
def test_late_output_conflict_keeps_the_new_occupant(tmp_path, monkeypatch, mode):
    fake_runtime(tmp_path, monkeypatch)
    source = make_pdf(tmp_path / "source.pdf")
    target = tmp_path / ("out.pdf" if mode == OCRMode.SEARCHABLE_PDF else "out.txt")

    def conflict(command, **kwargs):
        target.write_bytes(b"another writer owns this")
        return fake_tesseract(command, **kwargs)

    monkeypatch.setattr(ocr_module.PlatformService, "run_cancellable", conflict)
    with pytest.raises(OCRError, match="already exists"):
        run_ocr(OCRRequest(str(source), (0,), mode, output_path=str(target)))
    assert target.read_bytes() == b"another writer owns this"
    assert not list(tmp_path.glob(".out-*"))


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_searchable_layer_maps_from_rendered_page_to_rotated_cropbox(tmp_path, monkeypatch, rotation):
    fake_runtime(tmp_path, monkeypatch)
    source = tmp_path / "crop.pdf"
    with fitz.open() as doc:
        page = doc.new_page(width=600, height=400)
        page.set_cropbox(fitz.Rect(35, 25, 550, 385))
        page.set_rotation(rotation)
        display_size = page.rect
        doc.save(source)
    output = tmp_path / "searchable.pdf"
    expected = None

    def text_layer(command, **_kwargs):
        nonlocal expected
        with fitz.open() as layer:
            page = layer.new_page(width=display_size.width, height=display_size.height)
            page.insert_text((25, 50), "OCR TARGET")
            expected = page.search_for("OCR TARGET")[0]
            layer.save(Path(command[2]).with_suffix(".pdf"))
        return ProcessResult(0, "", "")

    monkeypatch.setattr(ocr_module.PlatformService, "run_cancellable", text_layer)
    run_ocr(OCRRequest(str(source), (0,), OCRMode.SEARCHABLE_PDF, output_path=str(output)))
    with fitz.open(output) as produced:
        page = produced[0]
        assert page.rotation == rotation
        assert page.cropbox == fitz.Rect(35, 25, 550, 385)
        actual = page.search_for("OCR TARGET")[0] * page.rotation_matrix
        assert tuple(actual) == pytest.approx(tuple(expected), abs=0.02)


@pytest.mark.parametrize("failure", ["command", "write"])
def test_failed_job_cleans_intermediates_and_preserves_approved_destination(tmp_path, monkeypatch, failure):
    fake_runtime(tmp_path, monkeypatch)
    source = make_pdf(tmp_path / "source.pdf")
    target = tmp_path / "existing.pdf"
    target.write_bytes(b"approved previous output")
    workspaces = set()

    def tesseract(command, **kwargs):
        workspaces.add(Path(command[1]).parent)
        result = fake_tesseract(command, **kwargs)
        return ProcessResult(1, "", "command failed") if failure == "command" else result

    def failed_write(_doc, stage, _layers, _cancel):
        stage.write_bytes(b"partial PDF")
        raise OSError("write failed")

    monkeypatch.setattr(ocr_module.PlatformService, "run_cancellable", tesseract)
    if failure == "write":
        monkeypatch.setattr(ocr_module, "_create_searchable_pdf", failed_write)
    with pytest.raises(OCRError if failure == "command" else OSError, match=f"{failure} failed"):
        run_ocr(OCRRequest(str(source), (0,), OCRMode.SEARCHABLE_PDF, output_path=str(target), overwrite=True))
    assert target.read_bytes() == b"approved previous output"
    assert all(not folder.exists() for folder in workspaces)
    assert not list(tmp_path.glob(".existing-*"))


def test_cancel_removes_incomplete_output(tmp_path, monkeypatch) -> None:
    fake_runtime(tmp_path, monkeypatch)
    monkeypatch.setattr(ocr_module.PlatformService, "run_cancellable", fake_tesseract)
    source = make_pdf(tmp_path / "cancel.pdf", pages=2)
    output = tmp_path / "cancel_OCR.pdf"
    state = {"cancel": False}

    def progress(current: int, _total: int, _message: str) -> None:
        if current == 1:
            state["cancel"] = True

    with pytest.raises(TaskCancelled):
        run_ocr(
            OCRRequest(
                str(source),
                (0, 1),
                OCRMode.SEARCHABLE_PDF,
                output_path=str(output),
            ),
            progress=progress,
            is_cancelled=lambda: state["cancel"],
        )

    assert not output.exists()
    assert not list(tmp_path.glob(".cancel_OCR-*.pdf"))


def test_missing_bundle_and_output_conflict_are_reported(tmp_path, monkeypatch) -> None:
    source = make_pdf(tmp_path / "input.pdf")
    monkeypatch.setattr(
        ocr_module,
        "bundled_tesseract_runtime",
        lambda: (None, None, "missing chi_tra.traineddata"),
    )
    with pytest.raises(OCRError, match="chi_tra"):
        run_ocr(OCRRequest(str(source), (0,)))

    fake_runtime(tmp_path, monkeypatch)
    output = tmp_path / "exists.txt"
    output.write_text("keep", encoding="utf-8")
    with pytest.raises(OCRError, match="already exists"):
        run_ocr(
            OCRRequest(
                str(source),
                (0,),
                OCRMode.EXTRACT_TEXT,
                output_path=str(output),
            )
        )
    assert output.read_text(encoding="utf-8") == "keep"



@pytest.mark.parametrize("language", ["chi_tra+eng", "eng+chi_tra", "eng", "chi_tra"])
def test_shared_language_contract(tmp_path, monkeypatch, language):
    import core.analysis as analysis
    from core.capabilities import Capability, CapabilityId
    from core.ocr_language import OCR_LANGUAGE, normalize_ocr_language

    canonical = OCR_LANGUAGE if "+" in language else language
    assert normalize_ocr_language(language) == canonical
    fake_runtime(tmp_path, monkeypatch)
    source = make_pdf(tmp_path / "language.pdf", 1)
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        if command[2] == "stdout":
            return ProcessResult(0, "analysis text", "")
        return fake_tesseract(command, **kwargs)

    monkeypatch.setattr(ocr_module.PlatformService, "run_cancellable", run)
    run_ocr(OCRRequest(str(source), (0,), language=language))
    assert commands[-1][commands[-1].index("-l") + 1] == canonical
    monkeypatch.setattr(analysis, "detect_capabilities", lambda: {
        CapabilityId.OCR: Capability(CapabilityId.OCR, "OCR", True,
                                     path=str(tmp_path / "tesseract.exe"))
    })
    with fitz.open(source) as doc:
        assert analysis._ocr_page_text(doc[0], 150) == "analysis text"
    assert commands[-1][commands[-1].index("-l") + 1] == OCR_LANGUAGE


def test_language_contract_rejects_unknown_language():
    from core.ocr_language import normalize_ocr_language

    with pytest.raises(ValueError, match="Unsupported OCR language"):
        normalize_ocr_language("eng+fra")


def test_skip_option_is_off_by_default_and_applies_only_to_searchable_pdf(qt_application, tmp_path):
    from dialogs.ocr_dialog import OCRDialog

    source = make_pdf(tmp_path / "scanned.pdf")
    dialog = OCRDialog(source, 2, 0)
    try:
        assert dialog.skip_existing_text.isHidden()
        assert not dialog.skip_existing_text.isChecked()

        dialog.mode.setCurrentIndex(dialog.mode.findData(OCRMode.SEARCHABLE_PDF))
        assert not dialog.skip_existing_text.isHidden()
        assert not dialog.skip_note.isHidden()
        dialog.skip_existing_text.setChecked(True)
        dialog.accept()
        assert dialog.request is not None and dialog.request.skip_existing_text

        dialog.mode.setCurrentIndex(dialog.mode.findData(OCRMode.EXTRACT_TEXT))
        assert dialog.skip_existing_text.isHidden()
        assert dialog.skip_note.isHidden()
        dialog.accept()
        assert dialog.request is not None and not dialog.request.skip_existing_text
    finally:
        dialog.close()
        qt_application.processEvents()
