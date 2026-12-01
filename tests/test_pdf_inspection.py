import pymupdf as fitz
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from core.pdf_engine import PdfEngine
from ui.outline_panel import OutlinePanel


def test_outline_ignores_external_target_and_activates_internal_target(qt_application):
    panel = OutlinePanel()
    panel.load_toc([(1, 'Chapter', 1, 'iv'), (2, 'External', None, '')])
    jumps = []
    panel.jumpRequested.connect(jumps.append)
    chapter = panel._tree.topLevelItem(0)
    assert 'iv' in chapter.text(1)
    panel._tree.itemClicked.emit(chapter.child(0), 0)
    assert jumps == []
    panel._tree.setCurrentItem(chapter)
    QTest.keyClick(panel._tree, Qt.Key.Key_Return)
    assert jumps == [1]


def test_native_destinations_and_duplicate_labels(tmp_path):
    path = tmp_path / 'labels.pdf'
    with fitz.open() as pdf:
        for _ in range(4):
            pdf.new_page()
        pdf.set_page_labels([{'startpage': 0, 'style': 'r', 'firstpagenum': 4},
                             {'startpage': 1, 'prefix': 'A-12'}])
        pdf.set_toc([[1, 'Chapter', 2], [2, 'Web', -1, {'kind': fitz.LINK_URI, 'uri': 'https://example.com'}]])
        pdf.save(path)
    engine = PdfEngine()
    try:
        engine.open(path)
        assert engine.outline_entries() == [(1, 'Chapter', 1, 'A-12'), (2, 'Web', None, '')]
        assert engine.find_page_label('iv') == [0]
        assert engine.find_page_label('A-12') == [1, 2, 3]
        assert engine.find_page_label('IV') == []
    finally:
        engine.close()


def test_layer_preview_toggles_duplicate_name_by_control_and_leaves_source_unchanged():
    from core.pdf_layers import prepare_layers, render_layer_snapshot

    with fitz.open() as pdf:
        page = pdf.new_page(width=100, height=100)
        left = pdf.add_ocg('Same', on=True)
        right = pdf.add_ocg('Same', on=False)
        page.draw_rect(fitz.Rect(10, 10, 30, 30), fill=(1, 0, 0), oc=left)
        page.draw_rect(fitz.Rect(60, 10, 80, 30), fill=(0, 1, 0), oc=right)
        data = pdf.tobytes()
        groups, controls, snapshot = prepare_layers(data)
        assert [(row.xref, row.on) for row in groups] == [(left, True), (right, False)]
        before, _ = render_layer_snapshot(snapshot, 0, ())
        after, state = render_layer_snapshot(snapshot, 0, ((controls[1].number, True),))
        assert [row.on for row in state] == [True, True]
        assert before.pixelColor(70, 20).name() == '#ffffff'
        assert after.pixelColor(70, 20).name() == '#00ff00'
        with fitz.open(stream=data, filetype='pdf') as reopened:
            assert reopened[0].get_pixmap().pixel(70, 20) == (255, 255, 255)


def test_layer_toggle_does_not_change_virtual_print(qt_application, tmp_path):
    from core.pdf_layers import prepare_layers, render_layer_snapshot
    from core.printing import PrintJob
    from tests.test_printing import printer_factory, settings, wait_for
    from ui.print_controller import PrintController

    with fitz.open() as pdf:
        page = pdf.new_page(width=200, height=300)
        turn_on = pdf.add_ocg('Press proof', on=False)
        page.draw_rect(fitz.Rect(30, 30, 100, 100), fill=(0, 1, 0), oc=turn_on)
        data = pdf.tobytes()
    def output(name):
        done = []
        printer = PrintController([PrintJob(data, name, name)], printer_factory(tmp_path, []), settings)
        printer.finished.connect(lambda *counts: done.append(counts))
        printer.start()
        wait_for(lambda: bool(done), timeout=20)
        assert done == [(1, 0, 0, False)]
        with fitz.open(tmp_path / f'printed-{name}') as pdf:
            return pdf[0].get_pixmap().digest

    before = output('before.pdf')
    _, _, snapshot = prepare_layers(data)
    image, _ = render_layer_snapshot(snapshot, 0, ((0, True),))
    assert image.pixelColor(50, 50).name() == '#00ff00'
    assert output('after.pdf') == before


def test_layer_panel_toggles_resets_and_releases_snapshot(qt_application, tmp_path):
    from tests.test_printing import wait_for
    from ui.layers_panel import LayersPanel

    path = tmp_path / 'locked.pdf'
    with fitz.open() as doc:
        doc.new_page(width=100, height=100)
        left = doc.add_ocg('Radio A', on=True)
        right = doc.add_ocg('Radio B', on=False)
        fixed = doc.add_ocg('Locked', on=True)
        doc.set_layer(-1, on=[left, fixed], off=[right], rbgroups=[[left, right]], locked=[fixed])
        for x, oc in [(12, left), (36, right), (60, fixed)]:
            doc[0].draw_rect(fitz.Rect(x, 20, x + 12, 32), fill=(1, 0, 0), oc=oc)
        doc.save(path)
    opened = PdfEngine()
    opened.open(path)
    panel = LayersPanel()
    panel.show()
    try:
        panel.follow(opened, 0)
        wait_for(lambda: panel.image is not None)
        a, b, locked = (panel.tree.topLevelItem(i) for i in range(3))
        assert locked.data(2, Qt.ItemDataRole.UserRole) is None
        b.setCheckState(2, Qt.CheckState.Checked)
        wait_for(lambda: panel.image is not None and b.text(2) == 'On')
        assert a.text(2) == 'Off' and locked.text(2) == 'On'
        panel.reset.click()
        wait_for(lambda: panel.image is not None and a.text(2) == 'On')
        assert b.text(2) == 'Off'
        panel.hide()
        assert panel.snapshot is None
        assert not opened.is_modified
    finally:
        panel.close()
        opened.close()
