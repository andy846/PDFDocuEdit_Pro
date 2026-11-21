"""AFP is a third lazy workspace, with its own actions and read-only sessions."""
import os

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog

from tests.composition import test_workspace_modes as shared
from tests.test_afp_supervisor import wait_for
from tests.test_afp_worker import PYTHON, synthetic
from ui.workspace_modes import WorkspaceMode

app = shared.app
window = shared.window
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows AFP development workspace")


def test_afp_lazy_mode_and_command_isolation(window, monkeypatch):
    controller = window._mode_controller
    assert controller.afp_host is None
    assert controller.host is None
    button = window.command_bar.mode_switcher.buttons[WorkspaceMode.AFP]
    assert button.text() in {"AFP", "AFP Studio"}
    assert button.toolTip() == "AFP Studio"
    controller.request_mode("afp")
    QApplication.processEvents()
    assert controller.host is None
    assert controller.afp_host.supervisor.sessions == []
    assert window.save_action.shortcut().isEmpty()
    commands = controller.commands()
    assert any(command.id == "afp.open" for command in commands)
    assert not any(command.id.startswith("designer.") or command.id == "save" for command in commands)
    paths = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (paths.append("AFP") or "", ""))
    window.activateWindow()
    window.raise_()
    QTest.qWaitForWindowActive(window)
    controller.afp_host.setFocus()
    QApplication.processEvents()
    QTest.keyClick(controller.afp_host, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)
    assert paths == ["AFP"]
    controller.request_mode("pdf")
    assert window.save_action.shortcut() == QKeySequence("Ctrl+S")


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
@pytest.mark.parametrize("outside_text", [None, "overlay"])
def test_real_afp_preview_stays_separate_from_pdf(window, tmp_path, outside_text):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    before = len(window._sessions)
    source = tmp_path / "synthetic.afp"
    source.write_bytes(synthetic(outside_text=outside_text))
    pane = host.open_path(source)
    wait_for(lambda: pane.preview.has_image or pane.session.state == "failed")
    assert pane.preview.has_image, pane.session.error
    wait_for(lambda: pane.media_model.rowCount() == 1)
    assert len(window._sessions) == before
    assert pane.session.handle["page_count"] == 1
    assert "production" in pane.fidelity.text().lower()
    controller.request_mode("pdf")
    controller.request_mode("afp")
    assert host.tabs.currentWidget() is pane
    assert pane.preview.has_image
    host.close_tab(host.tabs.indexOf(pane))
    wait_for(lambda: not host.supervisor.sessions)
    assert host.tabs.count() == 0


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_truly_implicit_layout_explains_unavailable_media_and_preview(window, tmp_path):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    source = tmp_path / "loose-text.afp"
    source.write_bytes(synthetic(outside_text="loose"))
    pane = host.open_path(source)
    wait_for(lambda: pane.fields_model.rowCount() > 0 and pane.session.state == "ready")
    assert pane.session.handle["diagnostic_only"]
    assert not pane.preview.has_image
    assert pane.media_model.rowCount() == 0
    assert "not checked" in pane.media_status.text().lower()
    assert "structure only" in pane.status.text().lower()
    for key in ("previous", "next", "fit", "check", "profiles", "csv", "xlsx"):
        assert not host.actions[key].isEnabled()
    assert not host.search.isEnabled()


def test_designer_bindings_are_disabled_in_afp(window):
    controller = window._mode_controller
    controller.request_mode("designer")
    project = controller.host.current_project
    project.add_element("text", "Keep this object")
    before = project.undo.index()
    controller.request_mode("afp")
    assert project.actions["undo"].shortcut().isEmpty()
    assert controller.designer_actions["open"].shortcut().isEmpty()
    window._run_command("designer.undo")
    assert project.undo.index() == before
    controller.request_mode("designer")
    assert project.actions["undo"].shortcut() == QKeySequence("Ctrl+Z")
