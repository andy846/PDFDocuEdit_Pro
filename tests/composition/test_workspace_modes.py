from __future__ import annotations

import sys

import fitz
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QFontDatabase, QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QMessageBox

from composition.designer.overlay_workspace import OverlayWindow
from composition.designer.workspace import CompositionWindow
from composition.overlay.serializer import save_project as save_overlay
from composition.template.model import DataConfig, Element, Template
from composition.template.serializer import save_project
from core.settings import SettingsManager
from core.viewer import PDFViewer
from tests.composition.test_pdf_overlay_models import sample_spec
from tests.composition.test_workspace import wait_until
from ui.workspace_modes import WorkspaceMode


@pytest.fixture(scope="module")
def app(qt_application):
    return qt_application


@pytest.fixture
def window(app, monkeypatch, tmp_path):
    monkeypatch.setenv("PDFDOCUEDIT_ENABLE_COMPOSITION", "1")
    monkeypatch.setattr("core.viewer.SettingsManager", lambda: SettingsManager(tmp_path / "settings.json"))
    monkeypatch.setattr(CompositionWindow, "_load_windows_fonts", lambda self: None)
    monkeypatch.setattr(CompositionWindow, "_render_preview", lambda self: None)
    monkeypatch.setattr(OverlayWindow, "load_fonts", lambda self: None)
    monkeypatch.setattr(OverlayWindow, "render_preview", lambda self: None)
    root = PDFViewer()
    root.resize(960, 640)
    root.show()
    app.processEvents()
    yield root
    controller = root._mode_controller
    if controller.host:
        monkeypatch.setattr(controller.host, "confirm_all", lambda: True)
        for project in controller.host.projects:
            project.undo.setClean()
            project.content_invalid = False
            project.draft_error = ""
    monkeypatch.setattr(root, "_confirm_discard_changes", lambda: True)
    root.close()
    wait_until(lambda: not root.isVisible())
    root.deleteLater()
    app.processEvents()


def designer(window):
    controller = window._mode_controller
    controller.request_mode("designer")
    QApplication.processEvents()
    return controller, controller.host.current_project


def test_lazy_modes_keep_pdf_and_designer_state(window, tmp_path):
    controller = window._mode_controller
    assert controller.host is None
    assert controller.modes.mode == WorkspaceMode.PDF
    pdf = tmp_path / "document.pdf"
    with fitz.open() as doc:
        doc.new_page()
        doc.save(pdf)
    window._open_in_new_tab_sync(str(pdf))
    session = window._session
    controller, project = designer(window)
    project.add_element("text", "Name: {{Name}}")
    project.canvas.zoom_by(1.3)
    selected = project.canvas.selected_ids()
    transform = project.canvas.transform()
    undo = project.undo.index()
    for _ in range(5):
        controller.request_mode("pdf")
        assert window.workspace.current_session() is session
        controller.request_mode("designer")
    assert project.canvas.selected_ids() == selected
    assert project.canvas.transform() == transform
    assert project.undo.index() == undo
    assert len(project.template.elements) == 1
    assert not project.isWindow()
    assert project.menuBar().isHidden()


def test_template_overlay_tabs_deduplicate_paths(window, tmp_path, monkeypatch):
    controller, first = designer(window)
    template_path = tmp_path / "template.pdcx"
    save_project(Template(elements=[Element(value="Saved")]), template_path)
    template = controller.host.open_project(template_path)
    template.add_element("text", "Unsaved")
    overlay_path = tmp_path / "overlay.pdcx"
    save_overlay(sample_spec(tmp_path), overlay_path)
    overlay = controller.host.open_project(overlay_path)
    assert len(controller.host.projects) == 3
    assert not overlay.isWindow()
    assert controller.host.open_project(str(template_path).upper()) is template
    assert len(controller.host.projects) == 3
    assert len(template.template.elements) == 2
    notices = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: notices.append(args))
    assert not controller.host.allow_save_path(first, template_path)
    assert notices
    assert controller.host.tabs.currentWidget() is template


def test_shortcuts_only_active_mode_and_project(window, app, monkeypatch):
    controller, first = designer(window)
    first.add_element("text", "One")
    second = controller.host.new_template()
    second.add_element("text", "Two")
    assert window.save_action.shortcut().isEmpty()
    assert first.actions["undo"].shortcut().isEmpty()
    assert second.actions["undo"].shortcut() == QKeySequence("Ctrl+Z")
    second.canvas.setFocus()
    app.processEvents()
    QTest.keyClick(second.canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert not second.template.elements
    assert len(first.template.elements) == 1
    paths = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args, **kwargs: (paths.append("designer") or "", ""))
    second.canvas.setFocus()
    QTest.keyClick(second.canvas, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)
    assert paths == ["designer"]
    controller.host.tabs.setCurrentWidget(first)
    assert second.actions["undo"].shortcut().isEmpty()
    assert first.actions["undo"].shortcut() == QKeySequence("Ctrl+Z")
    controller.request_mode("pdf")
    assert window.save_action.shortcut() == QKeySequence("Ctrl+S")
    assert first.actions["undo"].shortcut().isEmpty()
    controller.request_mode("designer")
    window._apply_command_shortcuts()
    assert window.save_action.shortcut().isEmpty()
    controller.request_mode("pdf")
    assert window.save_action.shortcut() == QKeySequence("Ctrl+S")


def test_text_undo_does_not_undo_object(window, app):
    controller, project = designer(window)
    project.add_element("text", "Original")
    control = project.properties.content
    control.setFocus()
    QTest.keyClicks(control, " added")
    before = project.undo.index()
    QTest.keyClick(control, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert project.template.elements
    assert project.undo.index() >= before - 1
    assert "added" not in control.toPlainText()


def test_project_tab_shortcuts_and_redo_aliases(window, app):
    controller, first = designer(window)
    second = controller.host.new_template()
    second.add_element("text", "Second")
    second.canvas.setFocus()
    app.processEvents()
    QTest.keyClick(second.canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert not second.template.elements
    QTest.keyClick(second.canvas, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert len(second.template.elements) == 1
    QTest.keyClick(second.canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(second.canvas, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert len(second.template.elements) == 1
    QTest.keyClick(second.canvas, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
    assert controller.host.current_project is first
    first.canvas.setFocus()
    QTest.keyClick(first.canvas, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
    assert controller.host.current_project is second
    controller.request_mode("pdf")
    assert controller.designer_actions["tab_next"].shortcut().isEmpty()
    assert first.actions["redo"].shortcuts() == second.actions["redo"].shortcuts() == []


def test_all_designer_project_types_report_real_redo_bindings(window):
    controller, _ = designer(window)
    for make in (controller.host.new_template, controller.host.new_overlay, controller.host.new_workflow):
        project = make()
        assert {s.toString() for s in project.actions["redo"].shortcuts()} == {"Ctrl+Y", "Ctrl+Shift+Z"}
        command = next(c for c in controller.commands() if c.id == "designer.redo")
        if sys.platform == "darwin":
            assert command.shortcut == "Ctrl+Shift+Z" and command.alternate_shortcuts == ("Ctrl+Y",)
        else:
            assert command.shortcut == "Ctrl+Y" and command.alternate_shortcuts == ("Ctrl+Shift+Z",)


def test_custom_global_shortcut_does_not_conflict_with_designer(window):
    from core.commands import find_shortcut_conflict
    controller, project = designer(window)
    window.settings.set_shortcut_overrides({"command_palette": "Ctrl+O", "main_menu": "Ctrl+Y"})
    window._build_command_registry()
    window._apply_command_shortcuts()
    assert controller.designer_actions["open"].shortcut().isEmpty()
    assert project.actions["redo"].shortcuts() == [QKeySequence("Ctrl+Shift+Z")]
    assert find_shortcut_conflict(controller.commands(), {}) is None
    commands = {c.id: c for c in controller.commands()}
    assert "visual_workflow" in commands and "visual_workflow" in window._command_action_map
    assert not commands["designer.host.open"].shortcut
    assert commands["designer.redo"].shortcut == "Ctrl+Shift+Z"
    window.settings.set_shortcut_overrides({})
    window._build_command_registry()
    window._apply_command_shortcuts()
    assert controller.designer_actions["open"].shortcut() == QKeySequence("Ctrl+O")
    assert len(project.actions["redo"].shortcuts()) == 2


def test_commands_and_menus_follow_active_project(window):
    controller, template = designer(window)
    keys = {command.id for command in window._commands_for_mode()}
    assert "designer.save" in keys and "designer.host.open" in keys
    assert "save" not in keys
    overlay = controller.host.new_overlay()
    assert controller.host.current_project is overlay
    assert "designer.grouping" in {c.id for c in window._commands_for_mode()}
    assert "designer.background" not in {c.id for c in window._commands_for_mode()}
    assert window.command_bar._more.menu() is window.command_bar._main_menu_button.menu()
    controller.request_mode("pdf")
    assert "save" in {c.id for c in window._commands_for_mode()}
    assert window.command_bar._more.menu() is window.command_bar._pdf_more_menu


def test_quick_switch_last_choice_and_animation_preference(window, app):
    controller, project = designer(window)
    for mode in ("pdf", "designer", "pdf", "designer", "pdf"):
        controller.request_mode(mode)
    # The final request is queued; snapshot creation may delay its start on CI.
    # Assert actual completion with a deadline rather than assuming a 50ms queue.
    wait_until(lambda: controller.modes.mode == WorkspaceMode.PDF and controller.modes.overlay is None)
    assert controller.modes.mode == WorkspaceMode.PDF
    assert controller.modes.overlay is None
    window._set_motion_enabled(False)
    controller.request_mode("designer")
    assert controller.modes.overlay is None
    assert window.command_bar.mode_switcher.buttons[WorkspaceMode.DESIGNER].isChecked()
    assert len(controller.host.projects) == 1


def test_background_job_survives_mode_switch(window, tmp_path):
    controller, project = designer(window)
    source = tmp_path / "records.csv"
    source.write_text("Name\nOne\nTwo\n", encoding="utf8")
    project.add_element("text", "Name: {{Name}}")
    project._start_import(DataConfig(path=str(source)))
    controller.request_mode("pdf")
    wait_until(lambda: project.import_worker is None)
    assert project.record_count == 2
    controller.request_mode("designer")
    project.start_production(str(tmp_path / "output"))
    worker = project.production_worker
    assert worker is not None
    controller.request_mode("pdf")
    assert project.production_worker is worker
    assert window.command_bar.mode_switcher.busy[WorkspaceMode.DESIGNER]
    wait_until(lambda: project.production_worker is None)
    controller.request_mode("designer")
    assert project.production_review.results[0]["status"] == "checked"
    assert not (tmp_path / "output").exists()
    from tests.composition.review_helpers import confirm_review
    confirm_review(project)
    wait_until(lambda: project.production_worker is not None)
    worker = project.production_worker
    controller.request_mode("pdf")
    assert project.production_worker is worker
    wait_until(lambda: project.production_worker is None)
    controller.request_mode("designer")
    assert project.last_output, project.production_summary.toPlainText()
    with fitz.open(project.last_output) as doc:
        assert doc.page_count == 2
        assert "One" in doc[0].get_text()
        assert "Two" in doc[1].get_text()
    assert not window.command_bar.mode_switcher.busy[WorkspaceMode.DESIGNER]


def test_pdf_open_and_output_routing_keep_designer(window, tmp_path, monkeypatch):
    controller, project = designer(window)
    project.add_element("text", "Keep me")
    monkeypatch.setattr(window, "_schedule_queued_open", lambda: None)
    window.queue_open_files(["external.pdf"])
    assert controller.modes.mode == WorkspaceMode.PDF
    controller.request_mode("designer")
    controller.host.open_pdf("output.pdf")
    assert controller.modes.mode == WorkspaceMode.PDF
    assert len(project.template.elements) == 1
    window._queued_open_paths.clear()


def test_shared_close_button_tracks_project_after_tab_reorder(window, monkeypatch):
    from ui.workspace import TabCloseButton

    controller, first = designer(window)
    first.add_element("text", "Keep")
    second = controller.host.new_template()
    host = controller.host
    button = host.close_buttons[first]
    assert isinstance(button, TabCloseButton)
    assert button.objectName() == "tabCloseButton"
    # The native Windows system theme may already be dark.
    window._apply_theme("light")
    icon_key = button.icon().cacheKey()
    window._apply_theme("dark")
    assert button.icon().cacheKey() != icon_key
    window._apply_theme("light")
    controller.set_animations_enabled(False)
    assert not button._animations_enabled
    assert not host.close_buttons[second]._animations_enabled
    host.tabs.tabBar().moveTab(0, 1)
    assert host.tabs.widget(1) is first
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    button.click()
    assert first in host.projects and len(first.template.elements) == 1
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    button.click()
    wait_until(lambda: first not in host.projects)
    assert host.projects == [second]
    assert first not in host.close_buttons


def test_close_tab_cancel_invalid_draft_and_empty_designer(window, monkeypatch):
    controller, project = designer(window)
    project.add_element("text", "Keep")
    project.properties.content.setPlainText("{{")
    assert project.content_invalid
    text = project.properties.content.toPlainText()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    assert not controller.host.close_project(project)
    assert project.properties.content.toPlainText() == text
    assert project.content_invalid
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    controller.host.close_project(project)
    wait_until(lambda: not controller.host.projects)
    assert controller.modes.mode == WorkspaceMode.DESIGNER
    assert controller.host.stack.currentWidget() is controller.host.start
    assert controller.designer_actions["open"].shortcut() == QKeySequence("Ctrl+O")
    controller.request_mode("pdf")
    controller.request_mode("designer")
    assert not controller.host.projects


def test_exit_cancel_does_not_discard_other_drafts(window, monkeypatch):
    controller, first = designer(window)
    first.add_element("text", "First")
    first.properties.content.setPlainText("{{")
    second = controller.host.new_template()
    second.add_element("text", "Second")
    answers = iter([QMessageBox.StandardButton.Discard, QMessageBox.StandardButton.Cancel])
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: next(answers))
    assert not window.close()
    assert window.isVisible() and window.isEnabled()
    assert not controller.exit_approved
    assert not first.close_pending and not second.close_pending
    assert first.content_invalid and first.properties.content.toPlainText() == "{{"
    assert len(controller.host.projects) == 2


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_narrow_window_theme_and_main_controls(window, app, theme):
    controller, project = designer(window)
    window._apply_theme(theme)
    for mode in ("designer", "pdf"):
        controller.request_mode(mode)
        window.resize(960, 640)
        app.processEvents()
        switcher = window.command_bar.mode_switcher
        assert switcher.isVisible()
        assert switcher.geometry().right() < window.command_bar.width()
        assert window.command_bar._more.geometry().right() < window.command_bar.width()
        if mode == "designer":
            assert project.canvas.width() > 350
            assert window.command_bar._open.isHidden()
        else:
            assert not window.command_bar._open.isHidden()


def test_afp_switcher_keeps_existing_pdf_toolbar_controls(window, app, monkeypatch):
    from PyQt6.QtGui import QAction

    from ui.command_bar import CommandBar

    button_names = ("_open", "_save", "_search", "_redo", "_save_as", "_print",
                    "_theme", "_diagnostics", "_work")
    controls = {}
    baseline_widths = {}
    for afp_enabled in (False, True):
        monkeypatch.setattr("afp.enabled.is_enabled", lambda enabled=afp_enabled: enabled)
        bar = CommandBar()
        bar.set_designer_action(QAction("Document Designer", bar))
        bar.set_integrated_chrome(True)
        bar.show()
        try:
            assert (WorkspaceMode.AFP in bar.mode_switcher.buttons) == afp_enabled
            for width in (640, 840, 879, 1200, 1440, 1600, 1740, 1900):
                bar.resize(width, bar.height())
                app.processEvents()
                visible = {name for name in button_names if getattr(bar, name).isVisible()}
                if not afp_enabled:
                    controls[width] = visible
                    baseline_widths[width] = bar.width()
                else:
                    assert controls[width] <= visible, (width, controls[width] - visible)
                    if width >= 840:
                        assert bar.width() <= baseline_widths[width], (width, bar.width())
                    assert bar.rect().contains(bar.mode_switcher.geometry())
                    assert bar._more.menu() is bar._pdf_more_menu
        finally:
            bar.close()
            bar.deleteLater()
            app.processEvents()


@pytest.mark.parametrize("kind", ["template", "overlay"])
@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("size", [(760, 580), (960, 640)])
def test_embedded_designer_footer_text_stays_inside_status_row(window, app, kind, theme, size):
    from PyQt6.QtCore import QRect
    from PyQt6.QtWidgets import QLabel

    controller, project = designer(window)
    if kind == "overlay":
        project = controller.host.new_overlay()
        project.preview_status.setText("Preview ready")
    else:
        project.add_element("text", "Customer {{Name}}")
        project.message.setText("Ready to preview records")
    window._apply_theme(theme)
    window.resize(*size)
    QTest.qWait(100)
    for mode in ("pdf", "designer", "pdf", "designer"):
        controller.request_mode(mode)
    QTest.qWait(250)
    status = project.statusBar()
    assert status.height() >= status.fontMetrics().height() + 6
    bounds = QRect(status.mapTo(window, status.rect().topLeft()), status.size())
    assert window.rect().contains(bounds)
    assert bounds.top() > project.canvas.mapTo(window, project.canvas.rect().bottomLeft()).y()
    for label in status.findChildren(QLabel):
        if label.isVisible():
            label_bounds = QRect(label.mapTo(status, label.rect().topLeft()), label.size())
            assert status.rect().contains(label_bounds), label.text()
            assert label.contentsRect().height() >= label.fontMetrics().height(), label.text()
    assert project.canvas.viewport().height() > 200


@pytest.mark.parametrize("size", [(760, 580), (960, 640)])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_integrated_designer_keeps_inspector_on_right_and_controls_reachable(window, app, size, theme):
    from composition.engine.assets import asset_root

    font_id = QFontDatabase.addApplicationFont(str(asset_root()/"fonts"/"NotoSans-Regular.ttf"))
    previous_font = app.font()
    app.setFont(QFont("Noto Sans", 9))
    try:
        controller, project = designer(window)
        window._apply_theme(theme)
        window.resize(*size)
        project.add_element("text", "Customer {{Name}}")
        QTest.qWait(100)
        assert project.splitter.indexOf(project.properties_scroll) == 2
        assert project.left_panel.indexOf(project.properties_scroll) == -1
        assert project.left_panel.currentWidget() is project.data_panel
        assert project.properties.isVisible()
        assert project.properties_scroll.mapTo(window, project.properties_scroll.rect().topLeft()).x() > project.canvas.mapTo(window, project.canvas.rect().topRight()).x()
        assert project.properties_scroll.horizontalScrollBar().maximum() == 0
        for control in (project.properties.numbers["x_mm"], project.properties.numbers["y_mm"],
                        project.properties.numbers["width_mm"], project.properties.numbers["height_mm"],
                        project.properties.numbers["rotation_deg"], project.properties.font_family,
                        project.properties.numbers["font_size"], project.properties.content,
                        project.properties.colour):
            project.properties_scroll.ensureWidgetVisible(control, 0, 0)
            app.processEvents()
            viewport = project.properties_scroll.viewport()
            top = control.mapTo(viewport, control.rect().topLeft())
            bottom = control.mapTo(viewport, control.rect().bottomRight())
            assert 0 <= top.x() <= bottom.x() < viewport.width()
            assert 0 <= top.y() <= bottom.y() < viewport.height()
        selected, view, index = project.canvas.selected_ids(), project.canvas.transform(), project.undo.index()
        controller.request_mode("pdf")
        controller.request_mode("designer")
        assert project.properties_scroll.isVisible()
        assert project.canvas.selected_ids() == selected
        assert project.canvas.transform() == view
        assert project.undo.index() == index
        project.splitter.setSizes([160, 500, 0])
        app.processEvents()
        assert project.properties_scroll.width() >= 260
    finally:
        app.setFont(previous_font)
        QFontDatabase.removeApplicationFont(font_id)


def test_ctrl_save_writes_active_tab_and_reopen(window, tmp_path, monkeypatch):
    controller, first = designer(window)
    first.add_element("text", "First unsaved")
    second = controller.host.new_template()
    second.add_element("text", "Second saved")
    path = tmp_path / "saved.pdcx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    second.canvas.setFocus()
    QApplication.processEvents()
    QTest.keyClick(second.canvas, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert path.exists()
    assert second.project_path == path
    assert second.undo.isClean() and not first.undo.isClean()
    controller.host.close_project(second)
    wait_until(lambda: second not in controller.host.projects)
    reopened = controller.host.open_project(path)
    assert reopened.template.elements[0].value == "Second saved"
    assert first.template.elements[0].value == "First unsaved"


def test_overlay_new_shortcut_creates_tab_without_ambiguity(window):
    controller, project = designer(window)
    overlay = controller.host.new_overlay()
    overlay.canvas.setFocus()
    QApplication.processEvents()
    QTest.keyClick(overlay.canvas, Qt.Key.Key_N, Qt.KeyboardModifier.ControlModifier)
    assert len(controller.host.projects) == 3
    assert isinstance(controller.host.current_project, OverlayWindow)
    assert controller.host.current_project is not overlay


def test_overlay_save_on_close_and_reopen(window, tmp_path, monkeypatch):
    controller, project = designer(window)
    overlay = controller.host.new_overlay()
    spec = sample_spec(tmp_path)
    overlay.apply_spec(spec.to_dict())
    overlay.add_object("text", "EnvelopeSeq")
    path = tmp_path / "overlay_saved.pdcx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Save)
    controller.host.close_project(overlay)
    wait_until(lambda: overlay not in controller.host.projects)
    assert path.exists()
    loaded = controller.host.open_project(path)
    assert len(loaded.spec.objects) == 3
    assert loaded.undo.isClean()


def test_exit_cancel_keeps_pdf_form_draft_and_active_job(window, tmp_path, monkeypatch):
    from types import SimpleNamespace

    pdf = tmp_path / "form.pdf"
    with fitz.open() as doc:
        doc.new_page()
        doc.save(pdf)
    session = window._open_in_new_tab_sync(str(pdf))
    controller, project = designer(window)
    project.add_element("text", "Unsaved")
    draft = SimpleNamespace(changed=True)
    session.form_draft = draft
    session.form_mode_active = True
    worker = SimpleNamespace(cancel=lambda: pytest.fail("Cancel exit must keep the job running"))
    project.production_worker = worker

    class DraftPrompt:
        ButtonRole = QMessageBox.ButtonRole
        StandardButton = QMessageBox.StandardButton

        def __init__(self, parent):
            self.discard = None

        def setWindowTitle(self, title):
            pass

        def setText(self, text):
            pass

        def addButton(self, text, *args):
            value = object()
            if text == "Discard draft":
                self.discard = value
            return value

        def exec(self):
            pass

        def clickedButton(self):
            return self.discard

    monkeypatch.setattr("core.viewer.QMessageBox", DraftPrompt)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    try:
        assert not window.close()
        assert session.form_draft is draft
        assert session.form_mode_active
        assert project.production_worker is worker
        assert not project.close_pending
    finally:
        project.production_worker = None
        session.form_draft = None


def test_close_tab_waits_for_worker_cleanup(window, tmp_path, monkeypatch):
    controller, project = designer(window)
    project.add_element("text", "{{Name}}")
    source = tmp_path / "import.csv"
    source.write_text("Name\n" + "Value\n" * 100, encoding="utf8")
    project._start_import(DataConfig(path=str(source)))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    controller.host.close_project(project)
    assert project.close_pending
    wait_until(lambda: project not in controller.host.projects)
    assert controller.modes.mode == WorkspaceMode.DESIGNER


def test_approved_exit_waits_for_pdf_task_checkpoint(window):
    from threading import Event

    from PyQt6.QtCore import QTimer

    started, release = Event(), Event()
    def operation(is_cancelled):
        started.set()
        release.wait(2)
        return "Cancelled" if is_cancelled() else "Finished"
    window._run_task("Controlled PDF task", operation, cancel_argument="is_cancelled")
    wait_until(started.is_set)
    QTimer.singleShot(100, release.set)
    assert not window.close()
    assert window._closing and window.isEnabled()
    assert not window._mode_controller.modes.isEnabled()
    assert window.command_bar._window_close.isEnabled()
    wait_until(lambda: not window.isVisible())
    assert not window._tasks


def test_overlay_toolbar_icons_follow_shared_theme(window):
    controller, project = designer(window)
    window._apply_theme("light")
    overlay = controller.host.new_overlay()
    before = overlay.actions["save"].icon().cacheKey()
    before_layout = overlay.layout_tools_button.icon().cacheKey()
    before_template_layout = project.layout_tools_button.icon().cacheKey()
    window._apply_theme("dark")
    assert overlay.actions["save"].icon().cacheKey() != before
    assert overlay.layout_tools_button.icon().cacheKey() != before_layout
    assert project.layout_tools_button.icon().cacheKey() != before_template_layout
    assert controller.host.current_project is overlay


def test_calibrated_pdf_ruler_survives_designer_switch(window, tmp_path):
    from core.measurement import page_scale, saved_measurements

    pdf = tmp_path / "measured.pdf"
    with fitz.open() as doc:
        doc.new_page(width=300, height=300)
        doc.save(pdf)
    session = window._open_in_new_tab_sync(str(pdf))
    canvas = session.canvas
    window._set_canvas_tool("measure")
    canvas._on_measurement_drawn(0, ((30, 30), (102, 30)))
    window._store_selected_measurement(session, canvas)
    window._apply_page_scale(session, canvas, 0, 100)
    identifier = saved_measurements(session.engine.document[0])[0].identifier
    controller, project = designer(window)
    project.add_element("text", "Retain Designer edits")
    assert window.command_bar._canvas_buttons["measure"].isHidden()
    assert "deep_search" not in {c.id for c in window._commands_for_mode()}
    controller.request_mode("pdf")
    assert window.workspace.current_session() is session
    assert canvas.tool_mode == "measure"
    assert page_scale(session.engine.document[0]).real_per_paper == 100
    assert saved_measurements(session.engine.document[0])[0].identifier == identifier
    window._undo()
    assert page_scale(session.engine.document[0]).state == "paper"
    assert len(project.template.elements) == 1


@pytest.mark.parametrize("method", ["new_tab", "current"])
def test_deep_search_hit_returns_to_pdf_and_opens_hit_page(window, tmp_path, method):
    from ui.deep_search_dialog import OPEN_CURRENT, OPEN_NEW_TAB

    pdf = tmp_path / "search-hit.pdf"
    with fitz.open() as doc:
        doc.new_page()
        doc.new_page()
        doc.save(pdf)
    controller, project = designer(window)
    project.add_element("text", "Keep this template")
    window._open_deep_search_hit(str(pdf),
                               OPEN_NEW_TAB if method == "new_tab" else OPEN_CURRENT, 2)
    assert controller.modes.mode == WorkspaceMode.PDF
    wait_until(lambda: window._session.engine.is_loaded()
               and window._session.canvas.current_page == 1)
    assert len(project.template.elements) == 1


def test_palette_dispatch_uses_live_document_and_rejects_old_mode(window, tmp_path):
    from dataclasses import replace

    calls = []
    for name in ("dispatch-a.pdf", "dispatch-b.pdf"):
        with fitz.open() as document:
            document.new_page()
            document.save(tmp_path / name)
    window._commands = [replace(command, handler=lambda: calls.append(window._session.document_name))
                        if command.id == "save" else command for command in window._commands]
    window._load_file_sync(str(tmp_path / "dispatch-a.pdf"))
    window._run_command("save")
    window._load_file_sync(str(tmp_path / "dispatch-b.pdf"))
    window._run_command("save")
    assert calls == ["dispatch-a.pdf", "dispatch-b.pdf"]
    while window._sessions:
        window.close_document()
    window._run_command("save")
    assert len(calls) == 2
    window._mode_controller.request_mode("designer")
    window._run_command("save")
    assert len(calls) == 2
    assert "no longer available" in window.info_bar._message.text() or window.info_bar._queue


@pytest.mark.parametrize("kind", ["template", "overlay", "workflow"])
def test_shell_project_open_switches_mode_and_reuses_existing_tab(window, tmp_path, monkeypatch, kind):
    from main import route_open_files

    controller = window._mode_controller
    controller.set_animations_enabled(False)
    path = tmp_path / ("shell project.pdflow" if kind == "workflow" else "shell project.pdcx")
    if kind == "template":
        save_project(Template(elements=[Element(value="Shell template")]), path)
    elif kind == "overlay":
        save_overlay(sample_spec(tmp_path), path)
    else:
        from workflow.model import WorkflowSpec
        from workflow.serializer import save_workflow
        save_workflow(WorkflowSpec.default(), path)
    queued = []
    monkeypatch.setattr(window, "queue_open_files", lambda paths: queued.extend(paths))
    route_open_files(window, [str(path)])
    QApplication.processEvents()
    assert controller.modes.mode == WorkspaceMode.DESIGNER
    assert queued == []
    project = controller.host.current_project
    assert project.project_path.resolve() == path.resolve()
    assert len(controller.host.projects) == 1
    if kind == "workflow":
        assert project.is_workflow
    else:
        assert isinstance(project, CompositionWindow if kind == "template" else OverlayWindow)
    controller.request_mode("pdf")
    route_open_files(window, [str(path)])
    QApplication.processEvents()
    assert controller.modes.mode == WorkspaceMode.DESIGNER
    assert controller.host.current_project is project
    assert len(controller.host.projects) == 1
