import csv
from pathlib import Path
from unittest.mock import Mock

import pymupdf as fitz
import pytest
from openpyxl import load_workbook

from core import tools
from core.capabilities import Capability, CapabilityId
from core.platform_service import ProcessResult


def write_pdf(path, text):
    with fitz.open() as doc:
        doc.new_page().insert_text((30, 45), text)
        doc.save(path)


@pytest.mark.parametrize('kind', ['missing', 'invalid', 'cancel', 'late_collision', 'valid'])
def test_office_publishes_only_a_verified_new_pdf(tmp_path, monkeypatch, kind):
    source = tmp_path / 'job.docx'
    source.touch()
    output = tmp_path / 'output'
    output.mkdir()
    target = output / 'job.pdf'
    if kind != 'late_collision':
        write_pdf(target, 'existing')
    original = target.read_bytes() if target.exists() else None
    cancelled = False
    monkeypatch.setattr(tools, 'detect_capabilities', lambda: {
        CapabilityId.OFFICE_TO_PDF: Capability(CapabilityId.OFFICE_TO_PDF, 'Office', True, 'LibreOffice', 'soffice')
    })

    def convert(command, **_kwargs):
        nonlocal cancelled
        generated = Path(command[command.index('--outdir') + 1]) / 'job.pdf'
        if kind == 'invalid':
            generated.write_text('not a PDF', encoding='utf-8')
        elif kind != 'missing':
            write_pdf(generated, 'new export')
        if kind == 'late_collision':
            write_pdf(target, 'other writer')
        cancelled = kind == 'cancel'
        return ProcessResult(0, '', '')

    monkeypatch.setattr(tools.PlatformService, 'run', convert)
    monkeypatch.setattr(tools.PlatformService, 'run_cancellable', convert)
    if kind in {'missing', 'invalid', 'late_collision'}:
        with pytest.raises(tools.ToolError, match='job'):
            tools.convert_office_files([source], output, overwrite=kind != 'late_collision')
    else:
        result = tools.convert_office_files([source], output, overwrite=True, is_cancelled=lambda: cancelled)
        assert result == ([target] if kind == 'valid' else [])
    if kind in {'missing', 'invalid', 'cancel'}:
        assert target.read_bytes() == original
    else:
        with fitz.open(target) as doc:
            assert doc[0].get_text().strip() == ('new export' if kind == 'valid' else 'other writer')
    assert list(output.iterdir()) == [target]


def test_com_office_validates_each_export_and_keeps_completed_files(tmp_path, monkeypatch):
    import sys
    from types import ModuleType

    output = tmp_path / 'output'
    output.mkdir()
    old_pdf = output / 'slides.pdf'
    write_pdf(old_pdf, 'previous slides')
    original = old_pdf.read_bytes()
    sources = [tmp_path / name for name in ('letter.docx', 'sheet.xlsx', 'slides.pptx')]
    for source in sources:
        source.touch()

    comtypes = ModuleType('comtypes')
    comtypes.client = ModuleType('comtypes.client')
    comtypes.CoInitialize = Mock()
    comtypes.CoUninitialize = Mock()
    word, excel, powerpoint = Mock(), Mock(), Mock()
    word_doc = word.Documents.Open.return_value
    workbook = excel.Workbooks.Open.return_value
    slides = powerpoint.Presentations.Open.return_value
    word_doc.SaveAs.side_effect = lambda path, **_: write_pdf(path, 'new letter')
    workbook.ExportAsFixedFormat.side_effect = lambda _, path: write_pdf(path, 'new sheet')
    comtypes.client.CreateObject = Mock(side_effect=[word, excel, powerpoint])
    monkeypatch.setitem(sys.modules, 'comtypes', comtypes)
    monkeypatch.setitem(sys.modules, 'comtypes.client', comtypes.client)
    monkeypatch.setattr(tools, 'detect_capabilities', lambda: {
        CapabilityId.OFFICE_TO_PDF: Capability(CapabilityId.OFFICE_TO_PDF, 'Office', True, 'Microsoft Office COM')
    })

    with pytest.raises(tools.ToolError, match='slides'):
        tools.convert_office_files(sources, output, overwrite=True)

    assert {path.name for path in output.iterdir()} == {'letter.pdf', 'sheet.pdf', 'slides.pdf'}
    assert old_pdf.read_bytes() == original
    for name, message in [('letter.pdf', 'new letter'), ('sheet.pdf', 'new sheet')]:
        with fitz.open(output / name) as doc:
            assert doc[0].get_text().strip() == message
    word_doc.Close.assert_called_once_with(SaveChanges=False)
    workbook.Close.assert_called_once_with(SaveChanges=False)
    slides.Close.assert_called_once_with()
    for app in (word, excel, powerpoint):
        app.Quit.assert_called_once_with()
    comtypes.CoInitialize.assert_called_once_with()
    comtypes.CoUninitialize.assert_called_once_with()


def test_spreadsheet_protects_column_identity_and_csv_types(tmp_path):
    first, second = tmp_path / 'first.csv', tmp_path / 'second.csv'
    with first.open('w', newline='', encoding='utf-8') as stream:
        csv.writer(stream).writerows([
            ('A', 'A', 'A (2)', 'ID', 'Text', 'Count', 'Rate'),
            ('left', 'centre', 'right', '1234567890123456789', 'line 1\nline 2', '-4', '3.5'),
            ('other', 'second', 'literal', '00123', '=1+1', '0', '1e3'),
        ])
    second.write_text('A,A\nnext,duplicate\n', encoding='utf-8')
    path = tools.merge_spreadsheets([first, second], tmp_path / 'merged.xlsx')
    book = load_workbook(path)
    try:
        assert list(book.active.values) == [
            ('A', 'A (3)', 'A (2)', 'ID', 'Text', 'Count', 'Rate'),
            ('left', 'centre', 'right', '1234567890123456789', 'line 1\nline 2', -4, 3.5),
            ('other', 'second', 'literal', '00123', '=1+1', 0, '1e3'),
            ('next', 'duplicate', None, None, None, None, None),
        ]
        assert book.active['E3'].data_type == 's'
    finally:
        book.close()
    output = tools.merge_spreadsheets([first, second], tmp_path / 'merged.csv')
    with output.open(newline='', encoding='utf-8-sig') as stream:
        rows = list(csv.reader(stream))
    assert rows[2][4] == "'=1+1" and rows[1][5] == '-4'


def test_spreadsheet_refuses_to_replace_an_input_and_rolls_back_on_write_error(tmp_path, monkeypatch):
    source = tmp_path / 'input.csv'
    source.write_text('Header\nValue\n', encoding='utf-8')
    original_source = source.read_bytes()
    with pytest.raises(tools.ToolError, match='input'):
        tools.merge_spreadsheets([source], source)
    assert source.read_bytes() == original_source

    import openpyxl

    target = tmp_path / 'merged.xlsx'
    target.write_bytes(b'old workbook')

    def failed_save(self, path):
        Path(path).write_bytes(b'partial replacement')
        raise OSError('disk full')

    monkeypatch.setattr(openpyxl.Workbook, 'save', failed_save)
    with pytest.raises(OSError, match='disk full'):
        tools.merge_spreadsheets([source], target)
    assert target.read_bytes() == b'old workbook'
    assert set(tmp_path.iterdir()) == {source, target}


def test_spreadsheet_preserves_file_created_during_validation(tmp_path, monkeypatch):
    source = tmp_path / 'source.csv'
    target = tmp_path / 'merged.xlsx'
    source.write_text('Header\nValue\n', encoding='utf-8')

    from openpyxl import Workbook

    save = Workbook.save

    def another_writer(self, path):
        save(self, path)
        target.write_bytes(b'other writer')

    monkeypatch.setattr(Workbook, 'save', another_writer)
    with pytest.raises(tools.ToolError, match='already exists'):
        tools.merge_spreadsheets([source], target, overwrite=False)
    assert target.read_bytes() == b'other writer'
    assert set(tmp_path.iterdir()) == {source, target}
