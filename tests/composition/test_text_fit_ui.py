from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest

from composition.designer.overlay_workspace import OverlayWindow
from composition.designer.properties import Properties
from composition.designer.workspace import CompositionWindow
from composition.template.model import Element, FontSpec
from tests.composition.test_designer_controls import cleanup
from tests.composition.test_pdf_overlay_models import sample_spec
from tests.composition.test_pdf_overlay_ui import finish


def test_text_fit_is_opt_in_for_one_text_object(qt_application):
    properties = Properties()
    properties.show()
    try:
        regular = Element(font=FontSpec(size_pt=7))
        properties.show_element(regular)
        changes = []
        properties.edited.connect(changes.append)
        assert properties.shrink_to_fit.isVisible()
        assert not properties.shrink_to_fit.isChecked()
        assert properties.minimum_text_size.isHidden()
        properties.shrink_to_fit.setFocus()
        QTest.keyClick(properties.shrink_to_fit, Qt.Key.Key_Space)
        assert properties.minimum_text_size.isVisible()
        assert properties.minimum_text_size.minimum() == 6
        assert properties.minimum_text_size.maximum() == 7
        assert changes[-1]["min_text_size_pt"] == 7

        properties.show_element(Element(font=FontSpec(size_pt=5)))
        assert not properties.shrink_to_fit.isEnabled()
        assert "6 pt" in properties.shrink_to_fit.toolTip()
        properties.show_element(Element(type="code128", show_barcode_text=True))
        assert properties.shrink_to_fit.isHidden()
        properties.show_selection([regular, Element()])
        assert properties.shrink_to_fit.isHidden()
    finally:
        properties.close()
        properties.deleteLater()


def test_designer_text_fit_changes_only_selected_object_and_supports_undo(qt_application, monkeypatch):
    monkeypatch.setattr(CompositionWindow, "_load_windows_fonts", lambda _window: None)
    monkeypatch.setattr(CompositionWindow, "_render_preview", lambda _window: None)
    window = CompositionWindow()
    try:
        window.show()
        window.add_element("text", "Keep original settings")
        first = window.page.elements[0].id
        window.add_element("text", "Fit this address", y=55)
        target = window.page.elements[1].id
        window.canvas.select_ids([target])
        window.properties.shrink_to_fit.click()
        assert window.page.elements[1].min_text_size_pt == 8
        assert window.page.elements[0].id == first and window.page.elements[0].min_text_size_pt is None

        window.properties.minimum_text_size.setValue(6.5)
        window.properties.minimum_text_size.editingFinished.emit()
        assert window.page.elements[1].min_text_size_pt == 6.5
        window.undo.undo()
        assert window.page.elements[1].min_text_size_pt == 8
        window.undo.undo()
        assert window.page.elements[1].min_text_size_pt is None
        window.undo.redo()
        window.canvas.select_ids([target])
        assert window.properties.shrink_to_fit.isChecked()
        window.properties.shrink_to_fit.click()
        assert window.page.elements[1].min_text_size_pt is None
        assert "min_text_size_pt" not in window.template.to_dict()["pages"][0]["elements"][1]
    finally:
        cleanup(window)


def test_overlay_text_fit_changes_only_text_and_supports_undo(qt_application, tmp_path, monkeypatch):
    monkeypatch.setattr(OverlayWindow, "load_fonts", lambda _window: None)
    monkeypatch.setattr(OverlayWindow, "render_preview", lambda _window: None)
    window = OverlayWindow()
    try:
        window.show()
        original = sample_spec(tmp_path).to_dict()
        assert window.apply_spec(original)
        window.canvas.select_ids([window.spec.objects[0].element.id])
        assert window.properties.shrink_to_fit.isVisible()
        window.properties.shrink_to_fit.click()
        assert window.spec.objects[0].element.min_text_size_pt == 8
        assert window.spec.to_dict()["objects"][1] == original["objects"][1]
        window.undo.undo()
        assert window.spec.to_dict() == original
    finally:
        finish(window)


def test_record_preview_shows_actual_fitted_size(qt_application, tmp_path, monkeypatch):
    monkeypatch.setattr(CompositionWindow, "_load_windows_fonts", lambda _window: None)
    monkeypatch.setattr(CompositionWindow, "_render_preview", lambda _window: None)
    window = CompositionWindow()
    try:
        window.tabs.setCurrentIndex(2)
        result = {"pdf": str(tmp_path / "unused.pdf"), "image": str(tmp_path / "unused.png"), "record": 1,
                  "text_fits": [{"object": "address", "size_pt": 7.35, "original_size_pt": 10}]}
        window._preview_ready(result, window.preview_generation)
        assert "1 text box fitted to 7.35 pt" in window.preview_state.text()
        assert not window.preview_review.isVisible()
        window._preview_ready({**result, "text_fits": []}, window.preview_generation + 1)
        assert "7.35 pt" in window.preview_state.text()
    finally:
        cleanup(window)


def test_overlay_preview_shows_range_of_fitted_sizes(qt_application, tmp_path, monkeypatch):
    monkeypatch.setattr(OverlayWindow, "load_fonts", lambda _window: None)
    window = OverlayWindow()
    try:
        result = {"pdf": str(tmp_path / "unused.pdf"), "image": str(tmp_path / "unused.png"),
                  "text_fits": [{"object": "address", "size_pt": 7.35, "original_size_pt": 10},
                                {"object": "name", "size_pt": 8, "original_size_pt": 11}]}
        window.preview_ready(result, window.preview_generation)
        assert "2 text boxes fitted to 7.35–8 pt" in window.preview_status.text()
    finally:
        finish(window)
