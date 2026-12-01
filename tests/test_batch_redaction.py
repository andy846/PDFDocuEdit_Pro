import hashlib

import pymupdf as fitz
import pytest
from openpyxl import load_workbook
from PyQt6.QtTest import QTest

from core.pdf_engine import PdfEngine


@pytest.fixture
def engine(tmp_path):
    source = tmp_path / 'source.pdf'
    with fitz.open() as pdf:
        page = pdf.new_page(width=300, height=300)
        page.insert_text((40, 80), 'SecretABC SecretABC')
        page.insert_text((40, 155), 'secretabc Keep text')
        page.draw_line((30, 70), (230, 70), color=(1, 0, 0))
        pdf.set_page_labels([{'startpage': 0, 'prefix': 'A-12'}])
        pdf.save(source)
    opened = PdfEngine()
    opened.open(source)
    try:
        yield opened
    finally:
        opened.close()


def test_review_export_is_verified_atomic_and_preserves_rejected_hit(engine, tmp_path):
    from core.batch_redaction import capture_source, collect_candidates, deliver

    before = engine.original_path.read_bytes()
    source = capture_source(engine)
    candidates = collect_candidates(source, [0], text='SecretABC')
    assert len(candidates[0]) == 2
    target = tmp_path / 'delivery'
    deliver(source, candidates, {0: (True, False)}, target)
    with fitz.open(target / 'redacted.pdf') as pdf:
        assert pdf[0].get_text().count('SecretABC') == 1
        assert 'secretabc Keep text' in pdf[0].get_text()
        assert not any(path['color'] == (1., 0., 0.) for path in pdf[0].get_drawings())
    with (target / 'review.xlsx').open('rb') as handle:
        workbook = load_workbook(handle, read_only=True)
        assert tuple(workbook['Pages'].values)[1][:4] == (1, 'A-12', 2, 1)
        assert hashlib.sha256((target / 'redacted.pdf').read_bytes()).hexdigest() in dict(workbook['Job'].values).values()
        workbook.close()
    assert engine.original_path.read_bytes() == before
    assert not engine.is_modified


def test_changed_source_never_publishes(engine, tmp_path):
    from core.batch_redaction import capture_source, collect_candidates, deliver

    source = capture_source(engine)
    candidates = collect_candidates(source, [0], text='SecretABC')
    engine.original_path.write_bytes(engine.original_path.read_bytes() + b'\n')
    target = tmp_path / 'delivery'
    with pytest.raises(ValueError, match='changed'):
        deliver(source, candidates, {0: (True, True)}, target)
    assert not target.exists()


@pytest.mark.parametrize('shared', [False, True])
def test_native_pixels_are_removed_without_hiding_original_resource(tmp_path, shared):
    from core.batch_redaction import capture_source, collect_candidates, deliver

    path = tmp_path / 'image.pdf'
    with fitz.open() as pdf:
        image = fitz.Pixmap(fitz.csRGB, 80, 80, bytes((15, 85, 190)) * 80 * 80, False)
        rect = fitz.Rect(10, 10, 90, 90)
        xref = pdf.new_page(width=100, height=100).insert_image(rect, pixmap=image)
        if shared:
            pdf.new_page(width=100, height=100).insert_image(rect, xref=xref)
        pdf.save(path)
    pdf = PdfEngine()
    try:
        pdf.open(path)
        source = capture_source(pdf)
        candidates = collect_candidates(source, [0], region=(0, (30, 30, 50, 50)))
        if shared:
            with pytest.raises(ValueError, match='shared'):
                deliver(source, candidates, {0: (True,)}, tmp_path / 'delivery')
            assert not (tmp_path / 'delivery').exists()
            return
        target = deliver(source, candidates, {0: (True,)}, tmp_path / 'delivery')
        with fitz.open(target / 'redacted.pdf') as output:
            [image_info] = output[0].get_image_info(xrefs=True)
            result = fitz.Pixmap(output, image_info['xref'])
            assert result.pixel(21, 21) == (255, 255, 255)
            assert result.pixel(2, 2) == (15, 85, 190)
            assert all(fitz.Pixmap(output, index).digest != image.digest
                       for index in range(1, output.xref_length()) if output.xref_is_image(index))
    finally:
        pdf.close()


def test_dialog_approval_and_changed_rules(qt_application, engine):
    from dialogs.batch_redaction_dialog import BatchRedactionDialog

    def wait_idle(dialog):
        for _ in range(250):
            QTest.qWait(10)
            if dialog.task is None and dialog.transforms is not None:
                return
        pytest.fail(dialog.status.text())

    dialog = BatchRedactionDialog(engine, 0, lambda: True)
    dialog.show()
    try:
        wait_idle(dialog)
        dialog.query.setText('SecretABC')
        dialog.scan.click()
        wait_idle(dialog)
        assert dialog.items.count() == 2
        assert not dialog.export.isEnabled()
        dialog.approve_page.click()
        assert dialog.export.isEnabled()
        dialog.range.setText('1')
        assert not dialog.export.isEnabled()
    finally:
        dialog.reject()


def test_encrypted_rotated_crop_output_preserves_permissions_and_source(tmp_path):
    from core.batch_redaction import capture_source, collect_candidates, deliver, preview_page

    path = tmp_path / 'protected.pdf'
    with fitz.open() as pdf:
        page = pdf.new_page(width=300, height=300)
        page.insert_text((80, 95), 'Account123')
        page.insert_text((90, 180), 'Keep text')
        page.set_cropbox(fitz.Rect(30, 40, 280, 280))
        page.set_rotation(90)
        pdf.new_page(width=300, height=300).insert_text((80, 95), 'Leave this page alone')
        pdf.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw='owner', user_pw='test',
                 permissions=fitz.PDF_PERM_PRINT | fitz.PDF_PERM_MODIFY)
    opened = PdfEngine()
    try:
        opened.open(path, 'test')
        source = capture_source(opened)
        rect = opened.document[0].search_for('Account123')[0]
        _image, _size, to_pdf, to_display, _effects = preview_page(source, 0, ())
        reviewed = rect * fitz.Matrix(*to_display) * fitz.Matrix(*to_pdf)
        candidates = collect_candidates(source, [0, 1], region=(0, tuple(reviewed)))
        assert candidates[1] is None
        result = deliver(source, candidates, {0: [True], 1: []}, tmp_path / 'protected delivery')
        with fitz.open(result / 'redacted.pdf') as output:
            assert output.needs_pass and output.authenticate('test')
            assert output.permissions == source.permissions
            assert output[0].rotation == 90 and output[0].cropbox == fitz.Rect(30, 40, 280, 280)
            assert 'Account123' not in output[0].get_text() and 'Keep text' in output[0].get_text()
            assert 'Leave this page alone' in output[1].get_text()
    finally:
        opened.close()


def test_reopened_verifier_rejects_text_hidden_behind_painted_box(engine):
    from core.redaction_verify import Evidence, verify_page

    before = engine.document[0]
    rect = before.search_for('SecretABC')[0]
    with fitz.open(stream=engine.document.tobytes(), filetype='pdf') as forged:
        forged[0].draw_rect(rect, color=None, fill=(0, 0, 0), width=0)
        with pytest.raises(ValueError, match='extractable text remains'):
            verify_page(before, forged[0], Evidence((rect,), (), ()))


def test_cancellation_and_existing_folder_leave_no_partial_delivery(engine, tmp_path):
    from core.batch_redaction import capture_source, collect_candidates, deliver
    from core.pdf_operations.analysis import PdfCancelled

    source = capture_source(engine)
    candidates = collect_candidates(source, [0], text='SecretABC')
    target = tmp_path / 'delivery'
    def cancelled():
        return checks[0]
    def progress(_done, _total, message):
        if message.startswith('Verifying'):
            checks[0] = True
    checks = [False]
    with pytest.raises(PdfCancelled):
        deliver(source, candidates, {0: (True, True)}, target, progress=progress, is_cancelled=cancelled)
    assert not target.exists() and not list(tmp_path.glob('.redaction-*'))
    target.mkdir()
    (target / 'keep.txt').write_text('existing', encoding='utf-8')
    with pytest.raises(FileExistsError):
        deliver(source, candidates, {0: (True, True)}, target)
    assert [file.name for file in target.iterdir()] == ['keep.txt']


@pytest.mark.parametrize('named', [False, True])
def test_marked_content_with_recoverable_actualtext_is_blocked(tmp_path, named):
    from core.batch_redaction import capture_source, collect_candidates, deliver

    path = tmp_path / 'actualtext.pdf'
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((40, 80), 'SecretABC')
        if named:
            alias = pdf.get_new_xref()
            pdf.update_object(alias, '<< /ActualText (SecretABC) >>')
            pdf.xref_set_key(page.xref, 'Resources', f'<< /Font << /helv {page.get_fonts()[0][0]} 0 R >> '
                             f'/Properties << /Words {alias} 0 R >> >>')
        stream, = page.get_contents()
        property_list = b'/Words' if named else b'<< /ActualText (SecretABC) >>'
        pdf.update_stream(stream, b'/Span ' + property_list + b' BDC\n' + pdf.xref_stream(stream) + b'\nEMC')
        pdf.save(path)
    engine = PdfEngine()
    try:
        engine.open(path)
        snapshot = capture_source(engine)
        candidates = collect_candidates(snapshot, [0], text='SecretABC')
        assert len(candidates[0]) == 1
        target = tmp_path / 'delivery'
        with pytest.raises(ValueError, match='marked content'):
            deliver(snapshot, candidates, {0: (True,)}, target)
        assert not target.exists()
    finally:
        engine.close()


def test_workbook_write_failure_leaves_no_half_published_pdf(engine, tmp_path, monkeypatch):
    from core import batch_redaction

    source = batch_redaction.capture_source(engine)
    candidates = batch_redaction.collect_candidates(source, [0], text='SecretABC')
    target = tmp_path / 'delivery'
    def fail_workbook(*_args):
        raise OSError('Synthetic disk write failure')

    monkeypatch.setattr(batch_redaction, '_report', fail_workbook)
    with pytest.raises(OSError, match='disk write failure'):
        batch_redaction.deliver(source, candidates, {0: (True, True)}, target)
    assert not target.exists() and not list(tmp_path.glob('.redaction-*'))
