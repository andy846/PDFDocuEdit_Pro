"""AFP is a third lazy workspace, with its own actions and read-only sessions."""
import hashlib
import os
import subprocess
from pathlib import Path

import pytest
from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PyQt6.QtGui import (
    QContextMenuEvent,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QKeySequence,
)
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QFileDialog, QFrame, QMessageBox, QPushButton, QTabBar

from afp import engineering_ui
from afp.search_ui import SearchPanel
from afp.workspace import table
from tests.composition import test_workspace_modes as shared
from tests.test_afp_engineering import engineering_fixture, make_font_source, make_grouped_afp, mixed_groups
from tests.test_afp_supervisor import wait_for
from tests.test_afp_worker import ENGINE, PYTHON, mixed_media_source, synthetic
from ui.bottom_bar import BottomBar
from ui.workspace_modes import WorkspaceMode

app = shared.app
window = shared.window
pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows AFP development workspace")


def _drop_urls(target, urls, actions=Qt.DropAction.CopyAction | Qt.DropAction.MoveAction):
    mime = QMimeData()
    mime.setUrls(urls)
    args = (actions, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier)
    enter = QDragEnterEvent(QPoint(5, 5), *args)
    QApplication.sendEvent(target, enter)
    drop = QDropEvent(QPointF(5, 5), *args)
    if enter.isAccepted():
        move = QDragMoveEvent(QPoint(5, 5), *args)
        QApplication.sendEvent(target, move)
        assert move.isAccepted()
        QApplication.sendEvent(target, drop)
    return enter, drop


def test_afp_uses_shared_title_row_and_overflow_on_windows(window):
    controller = window._mode_controller
    controller.set_animations_enabled(False)
    window.resize(640, 580)
    controller.request_mode("afp")
    bar, host = window.command_bar, controller.afp_host
    QApplication.processEvents()
    assert bar.isAncestorOf(host.open_button)
    assert bar._more.menu() is host.tools_menu and not host.tools_button.isVisible()
    assert host.empty.geometry().top() == 0
    assert not host.search.isVisible()
    assert host.open_button.isVisible()
    assert host.batch_menu.menuAction() in host.tools_menu.actions()
    assert host.actions["open"] in host.tools_menu.actions()
    assert host.actions["find"] in host.tools_menu.actions()
    assert bar.rect().contains(bar._window_controls.geometry())
    assert bar.rect().contains(bar.mode_switcher.geometry())

    window.resize(760, 580)
    QApplication.processEvents()
    assert host.open_button.isVisible() and host.find_button.isVisible()
    assert not host.search.isVisible()

    window.resize(1700, 760)
    QApplication.processEvents()
    assert host.open_button.isVisible() and host.batch_button.isVisible()
    assert bar.isAncestorOf(host.search) and host.search.isVisible()
    assert host.empty.geometry().top() == 0
    controller.request_mode("pdf")
    assert not host.toolbar.isVisible() and not host.search.isVisible()
    assert bar._more.menu() is bar._pdf_more_menu and bar._open.isVisible()


def test_afp_retains_local_toolbar_with_native_title(window, monkeypatch):
    monkeypatch.setattr(window, "_integrated_chrome", False)
    window.command_bar.set_integrated_chrome(False)
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    QApplication.processEvents()
    assert host.isAncestorOf(host.toolbar) and host.tools_button.isVisible()
    assert host.search.isVisible() and host.empty.geometry().top() == host.toolbar.height()
    assert window.command_bar._more.menu() is window.command_bar._main_menu_button.menu()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_afp_engineering_review_saves_verified_bundle(window, tmp_path, monkeypatch):
    controller = window._mode_controller
    controller.set_animations_enabled(False)
    controller.request_mode("afp")
    host = controller.afp_host
    source = tmp_path / "source.afp"
    make_grouped_afp(source)
    pane = host.open_path(source)
    wait_for(lambda: pane.session.state == "ready")
    host.actions["resource_manager"].trigger()
    dialog = pane.engineering_dialog
    wait_for(lambda: dialog.waiting is None)
    assert dialog.isVisible() and dialog.tabs.currentIndex() == 0
    host.actions["organizer"].trigger()
    wait_for(lambda: dialog.waiting is None)
    assert dialog.group_rows.rowCount() == 3
    dialog.selection.setText("3, 1")
    dialog.review.click()
    wait_for(lambda: dialog.waiting is None)
    assert dialog.export.isEnabled(), dialog.status.text()
    destination = tmp_path / "delivery"

    def leave_while_choosing(*_args, **_kwargs):
        controller.request_mode("pdf")
        return str(destination), ""

    monkeypatch.setattr(QFileDialog, "getSaveFileName", leave_while_choosing)
    dialog.export.click()
    assert not destination.exists() and dialog.waiting is None
    controller.request_mode("afp")
    host.actions["organizer"].trigger()
    wait_for(lambda: dialog.waiting is None)
    dialog.review.click()
    wait_for(lambda: dialog.waiting is None)
    assert dialog.export.isEnabled(), dialog.status.text()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(destination), ""))
    dialog.export.click()
    wait_for(destination.exists)
    wait_for(lambda: dialog.task is None)
    assert {path.name for path in destination.iterdir()} == {
        "Derived.afp", "Engineering_Report.xlsx", "Verification.json",
    }
    assert source.exists() and "Saved" in dialog.status.text()
    dialog.close()
    host.close_tab(host.tabs.indexOf(pane))
    wait_for(lambda: host.tabs.count() == 0)


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
@pytest.mark.parametrize("kind", ["merge", "replace", "replace_overlay", "replace_segment", "replace_font"])
def test_afp_pair_review_delivery_and_source_changes(window, tmp_path, monkeypatch, kind):
    controller = window._mode_controller
    controller.set_animations_enabled(False)
    controller.request_mode("afp")
    host = controller.afp_host
    source, other = tmp_path / "left.afp", tmp_path / "right.afp"
    graphic = kind in {"replace_overlay", "replace_segment"}
    if kind == "replace_font":
        make_font_source(source, "source")
        make_font_source(other, "replacement")
    elif graphic:
        engineering_fixture(source, kind)
        engineering_fixture(other, kind, "replacement")
    else:
        mixed_groups(source)
        mixed_groups(other, 2 if kind == "replace" else 3, suffix="B")
    second = host.open_path(other)
    pane = host.open_path(source)
    wait_for(lambda: pane.session.state == second.session.state == "ready")
    host.actions["resource_manager" if kind != "merge" else "organizer"].trigger()
    dialog = pane.engineering_dialog
    wait_for(lambda: dialog.waiting is None)
    if graphic or kind == "replace_font":
        name = "STAMP" if graphic else "FONT0001"
        row = next(i for i, item in enumerate(dialog.resource_rows.rows)
                   if item.get("name") == name and item["role"] == "Definition")
        dialog.resource_table.selectRow(row)
        dialog.replace_map.click()
        assert dialog.operation.currentData() == kind and dialog.medium_map.text() == name
    elif kind == "replace":
        row = next(i for i, item in enumerate(dialog.resource_rows.rows)
                   if item.get("name") == "BLUE" and item["role"] == "Definition")
        dialog.resource_table.selectRow(0)
        assert not dialog.replace_map.isEnabled()
        dialog.resource_table.selectRow(row)
        assert dialog.replace_map.isEnabled(), dialog.status.text()
        dialog.replace_map.click()
        assert dialog.medium_map.text() == "BLUE" and dialog.tabs.currentIndex() == 1
    else:
        dialog.operation.setCurrentIndex(dialog.operation.findData("merge"))
    wait_for(lambda: dialog.waiting is None)
    assert dialog.peer.count() == 2 and not dialog.review.isEnabled()
    dialog.peer.setCurrentIndex(1)
    assert dialog.peer_snapshot() is second.session.snapshot and dialog.review.isEnabled()
    if kind == "replace":
        # A focus-only change must not silently replace the resource chosen in Resource Manager.
        selection = dialog.groups.selectionModel()
        selection.setCurrentIndex(dialog.group_rows.index(0, 0), selection.SelectionFlag.NoUpdate)
        assert dialog.medium_map.text() == "BLUE"
        dialog.groups.selectRow(0)
        assert dialog.medium_map.text() == "WHITE"
        dialog.medium_map.setText("TOOLONG01")
        dialog.review.click()
        assert "eight characters" in dialog.status.text() and not dialog.export.isEnabled()
        dialog.medium_map.setText("BLUE")
    dialog.review.click()
    wait_for(lambda: dialog.waiting is None)
    assert dialog.export.isEnabled(), dialog.status.text()
    expected = {"replace_font": "FONT0001", "replace": "0x02", "merge": "10 pages"}
    assert expected.get(kind, "4 affected pages") in dialog.status.text()
    dialog.peer.setCurrentIndex(0)
    assert not dialog.export.isEnabled()
    dialog.peer.setCurrentIndex(1)
    dialog.review.click()
    wait_for(lambda: dialog.waiting is None)
    destination = tmp_path / "valid"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(destination), ""))
    dialog.export.click()
    wait_for(lambda: dialog.waiting is None and dialog.task is None)
    assert (destination / "Derived.afp").is_file(), dialog.status.text()
    assert "Saved" in dialog.status.text()
    destination = tmp_path / "changed"
    other.write_bytes(source.read_bytes())
    dialog.export.click()
    wait_for(lambda: dialog.waiting is None and dialog.task is None)
    assert not destination.exists() and "changed" in dialog.status.text().lower()
    assert not dialog.export.isEnabled()
    host.close_tab(host.tabs.indexOf(second))
    wait_for(lambda: host.tabs.count() == 1)
    assert not dialog.isVisible() and dialog.approved is None
    host.close_tab(host.tabs.indexOf(pane))
    wait_for(lambda: host.tabs.count() == 0)


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_afp_resource_query_keeps_filter_and_pagination_consistent(window, tmp_path, monkeypatch):
    controller = window._mode_controller
    controller.set_animations_enabled(False)
    controller.request_mode("afp")
    host = controller.afp_host
    source = tmp_path / "resources.afp"
    make_grouped_afp(source)
    pane = host.open_path(source)
    wait_for(lambda: pane.session.state == "ready")
    host.actions["resource_manager"].trigger()
    dialog = pane.engineering_dialog
    wait_for(lambda: dialog.waiting is None)

    sent = []
    monkeypatch.setattr(pane, "submit", lambda operation, payload: sent.append((operation, payload)))
    find_button = next(button for button in dialog.findChildren(QPushButton) if button.text() == "Find Resources")
    dialog.resource_filter.setText("STOCK")
    find_button.click()
    assert len(sent) == 1
    assert not dialog.resource_filter.isEnabled() and not find_button.isEnabled()
    dialog.receive("resource_inventory", {"engineering_sequence": dialog.sequence, "items": [],
                                           "total": 101, "next_cursor": 100})
    dialog.next.click()
    assert sent[-1][1]["cursor"] == 100
    assert sent[-1][1]["resource"] == "STOCK"
    dialog.receive("error", {"operation": "resource_inventory", "engineering_sequence": dialog.sequence,
                             "message": "Read failed"})
    assert dialog.cursors[0] == 0 and dialog.next.isEnabled()
    assert dialog.resource_filter.isEnabled() and find_button.isEnabled()
    dialog.close()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_afp_engineering_clears_pending_dialog_when_leaving_workspace(window, tmp_path, monkeypatch):
    controller = window._mode_controller
    controller.set_animations_enabled(False)
    controller.request_mode("afp")
    host = controller.afp_host
    source = tmp_path / "groups.afp"
    make_grouped_afp(source)
    pane = host.open_path(source)
    wait_for(lambda: pane.session.state == "ready")
    submitted = []
    monkeypatch.setattr(pane, "submit", lambda operation, payload: submitted.append((operation, payload)))
    host.actions["organizer"].trigger()
    dialog = pane.engineering_dialog
    assert dialog.waiting == "engineering_groups"
    controller.request_mode("pdf")
    assert dialog.waiting is None and not dialog.isVisible()
    controller.request_mode("afp")
    host.actions["organizer"].trigger()
    assert len(submitted) == 2 and submitted[0][1]["sequence"] != submitted[1][1]["sequence"]
    host._result(pane, "error", {"operation": "engineering_groups", "message": "Old reply",
                                 "engineering_sequence": submitted[0][1]["sequence"]})
    assert dialog.waiting == "engineering_groups" and "Old reply" not in dialog.status.text()
    dialog.selection.setText("1")
    pane.session._fail("AFP worker stopped")
    assert dialog.waiting is None and not dialog.review.isEnabled() and not dialog.export.isEnabled()
    assert dialog.close_button.isEnabled() and dialog.close_button.text() == "Close"
    dialog.close()


def test_afp_engineering_chooses_local_output_for_network_source(tmp_path, monkeypatch):
    from types import SimpleNamespace

    source = Path(r"\\server\share\job.afp")
    pane = SimpleNamespace(session=SimpleNamespace(source=source))
    dialog = engineering_ui.EngineeringDialog(pane, table, None, None)
    seen = []
    monkeypatch.setattr(engineering_ui.QStandardPaths, "writableLocation", lambda _: str(tmp_path))
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda _self, _label, default, **_options: (seen.append(Path(default)) or "", ""))
    try:
        dialog._export()
        assert seen == [tmp_path / "job - AFP Engineering"]
    finally:
        dialog.deleteLater()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_compact_afp_search_uses_existing_action_and_retains_tab_state(window, tmp_path, monkeypatch):
    controller = window._mode_controller
    controller.set_animations_enabled(False)
    window.resize(640, 580)
    controller.request_mode("afp")
    host = controller.afp_host
    first, second = tmp_path / "first.afp", tmp_path / "second.afp"
    for path in (first, second):
        path.write_bytes(synthetic())
    pane = host.open_path(first)
    wait_for(lambda: pane.session.state == "ready")
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    pane.preview.setFocus()
    assert not host.search.isVisible()

    QTest.keyClick(pane.preview, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert host.search.hasFocus() and host.search.isVisibleTo(host)
    host.search_source.setCurrentIndex(host.search_source.findData("index"))
    host.search.setText("test account")
    queries = []
    monkeypatch.setattr(pane.search_panel, "start", queries.append)
    QTest.keyClick(host.search, Qt.Key.Key_Return)
    assert queries == ["test account"] and host.search.isVisible()
    QTest.keyClick(host.search, Qt.Key.Key_Escape)
    assert not host.search.isVisible() and pane.preview.hasFocus()

    other = host.open_path(second)
    wait_for(lambda: other.session.state == "ready")
    assert host.search_source.currentData() == "text" and not host.search.text()
    host.tabs.setCurrentWidget(pane)
    assert host.search_source.currentData() == "index" and host.search.text() == "test account"
    host.actions["find"].trigger()
    assert host.search.isVisible()
    window.resize(1700, 760)
    QApplication.processEvents()
    assert window.command_bar.isAncestorOf(host.search) and host.search.hasFocus()
    assert host.search.text() == "test account"
    window.resize(640, 580)
    QApplication.processEvents()
    assert host.search.isVisibleTo(host) and host.search.hasFocus()
    controller.request_mode("pdf")
    controller.request_mode("afp")
    assert not host.search.isVisible() and host.search.text() == "test account"
    window.resize(1700, 760)
    QApplication.processEvents()
    host.actions["find"].trigger()
    assert host.search.hasFocus()
    pane.preview.setFocus()
    window.resize(640, 580)
    QApplication.processEvents()
    assert not host.search.isVisible() and pane.preview.hasFocus()


def test_welcome_opens_existing_actions_without_an_afp_document(window, monkeypatch):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    assert host.empty.isVisible() and host.bottom_bar.isHidden()
    buttons = {button.text(): button for button in host.empty.findChildren(QPushButton)}
    assert set(buttons) == {"Open AFP…", "Convert AFP to PDF…", "Batch AFP Report…"}
    opened = []

    def cancel_open(*args):
        opened.append(args[1])
        return "", ""

    monkeypatch.setattr(QFileDialog, "getOpenFileName", cancel_open)
    QTest.keyClick(buttons["Open AFP…"], Qt.Key.Key_Space)
    assert opened == ["Open AFP document"]
    assert host.tabs.count() == 0 and host.empty.isVisible()

    for label, attribute in (("Convert AFP to PDF…", "batch_pdf_dialog"), ("Batch AFP Report…", "batch_dialog")):
        buttons[label].click()
        dialog = getattr(host, attribute)
        assert dialog.isVisible()
        with monkeypatch.context() as active_job:
            active_job.setattr(dialog.job, "busy", True)
            dialog.reject()
            assert not dialog.isVisible()
            buttons[label].click()
            assert getattr(host, attribute) is dialog and dialog.isVisible() and dialog.job.busy
        dialog.close()

    controller.request_mode("pdf")
    assert not host.empty.isVisible()
    assert all(not button.isEnabled() for button in buttons.values())
    controller.request_mode("afp")
    assert host.empty.isVisible() and all(button.isEnabled() for button in buttons.values())
    host.set_access(False)
    assert all(not button.isEnabled() for button in buttons.values())
    assert host.empty._hint.isHidden()
    host.set_access(True)
    assert all(button.isEnabled() for button in buttons.values()) and host.empty._hint.isVisible()
    assert host.shutdown()
    assert all(not button.isEnabled() for button in buttons.values())


def test_welcome_highlights_valid_drag_and_clears_on_leave(window, tmp_path):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    zone = host.empty.findChild(QFrame, "emptyDropZone")
    assert zone is not None
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(tmp_path / "document.AFP"))])
    event = QDragEnterEvent(QPoint(5, 5), Qt.DropAction.CopyAction, mime,
                           Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(zone, event)
    assert event.isAccepted() and zone.property("dragActive")
    QApplication.sendEvent(host, QDragLeaveEvent())
    assert not zone.property("dragActive")


def test_drop_afp_on_empty_workspace_and_existing_preview(window, tmp_path, monkeypatch):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    host.supervisor.directory = tmp_path / "sessions"
    monkeypatch.setattr(host, "confirm_exit", lambda: True)
    queued = []
    monkeypatch.setattr(host.supervisor, "_prepare", queued.append)
    first = tmp_path / "測試 1.AFP"
    first.write_bytes(synthetic())
    remote = Path(r"\\server\share\second.afp")
    urls = [QUrl.fromLocalFile(str(first)), QUrl.fromLocalFile(str(remote)),
            QUrl.fromLocalFile(str(tmp_path / "ignore.pdf")), QUrl("https://invalid.test/example.afp")]
    enter, drop = _drop_urls(host.empty, urls)
    assert enter.isAccepted() and drop.isAccepted()
    assert drop.dropAction() == Qt.DropAction.CopyAction
    assert [session.source for session in queued] == [first, remote]
    assert host.tabs.count() == 2
    assert host.empty.isHidden() and host.bottom_bar.isVisible()
    assert controller.modes.mode == WorkspaceMode.AFP

    preview = host.current.preview.viewport()
    enter, drop = _drop_urls(preview, [urls[0]])
    assert enter.isAccepted() and drop.isAccepted()
    assert host.tabs.count() == 2 and len(queued) == 2
    assert host.current.session.source == first
    assert first.read_bytes() == synthetic()
    host.close_tab(0)
    assert host.tabs.count() == 1 and host.empty.isHidden()
    host.close_tab(0)
    assert host.tabs.count() == 0 and host.empty.isVisible() and host.bottom_bar.isHidden()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_dropped_afp_renders_through_the_native_worker(window, tmp_path, monkeypatch):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    host.supervisor.directory = tmp_path / "sessions"
    monkeypatch.setattr(host, "confirm_exit", lambda: True)
    source = tmp_path / "drop preview.afp"
    source.write_bytes(synthetic())

    _, drop = _drop_urls(host.empty, [QUrl.fromLocalFile(str(source))])
    assert drop.isAccepted()
    pane = host.current
    wait_for(lambda: pane.session.state == "failed" or (pane.session.state == "ready" and pane.preview.has_image))
    assert pane.session.state == "ready", pane.session.error
    assert pane.session.handle["page_count"] == 1


@pytest.mark.parametrize("reason", ["move-only", "web", "signed-out", "inactive", "closing"])
def test_ineligible_afp_drop_does_not_open_file(window, tmp_path, monkeypatch, reason):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    url = QUrl.fromLocalFile(str(tmp_path / "sample.afp"))
    actions = Qt.DropAction.CopyAction
    if reason == "move-only":
        actions = Qt.DropAction.MoveAction
    elif reason == "web":
        url = QUrl("https://invalid.test/sample.afp")
    elif reason == "signed-out":
        host.set_access(False)
    elif reason == "inactive":
        host.set_active(False)
    elif reason == "closing":
        monkeypatch.setattr(host, "shutting_down", True)
    opened = []
    monkeypatch.setattr(host, "open_path", opened.append)
    enter, drop = _drop_urls(host, [url], actions)
    assert not enter.isAccepted() and not drop.isAccepted()
    assert not opened


def test_open_unc_path_queues_preparation_without_probing_share_on_ui_thread(window, monkeypatch):
    host = window._mode_controller.ensure_afp_host()
    selected = Path(r"\\server\share\synthetic.afp")
    queued, messages = [], []
    monkeypatch.setattr(host.supervisor, "_prepare", queued.append)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: messages.append(args[-1]))
    pane = host.open_path(selected)
    assert pane is not None, messages
    assert queued == [pane.session]
    assert pane.session.source == selected
    assert pane.session.state == "preparing"
    assert host.open_path(selected) is pane
    host.close_tab(host.tabs.indexOf(pane))


def test_open_smb_source_uses_local_preview_snapshot(window, tmp_path, monkeypatch):
    if not PYTHON.exists():
        pytest.skip("Independent D-drive AFP development runtime is unavailable")
    source = tmp_path / "測試 SMB.afp"
    original = synthetic()
    source.write_bytes(original)
    share_root = Path(rf"\\localhost\{source.drive[0]}$")
    shared_path = share_root.joinpath(*source.parts[1:])
    try:
        shared_path.stat()
    except OSError:
        pytest.skip("Windows loopback SMB administrative share is unavailable")

    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    messages = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: messages.append(args[-1]))
    pane = host.open_path(shared_path)
    assert pane is not None, messages
    wait_for(lambda: pane.session.state in {"ready", "failed"} and (pane.preview.has_image or pane.session.error))
    assert pane.session.state == "ready", pane.session.error
    snapshot = pane.session.snapshot
    assert snapshot.original_path == shared_path
    assert snapshot.path.read_bytes() == original
    assert not str(snapshot.path).startswith("\\\\")
    host.close_tab(host.tabs.indexOf(pane))
    wait_for(lambda: not snapshot.directory.exists())
    assert source.read_bytes() == original


def test_afp_shows_source_size_and_page_dimensions(window, tmp_path, monkeypatch):
    if not PYTHON.exists():
        pytest.skip("Independent D-drive AFP development runtime is unavailable")
    source = tmp_path / "dimensions.afp"
    source.write_bytes(synthetic())
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    host.supervisor.directory = tmp_path / "sessions"
    monkeypatch.setattr(host, "confirm_exit", lambda: True)
    pane = host.open_path(source)
    wait_for(lambda: pane.session.state == "failed" or "Profile Tray" in pane.page_context.toolTip())
    assert pane.session.state != "failed", pane.session.error
    assert host.bottom_bar._size.text() == "210.0 × 297.0 mm"
    assert f"{source.stat().st_size:,} bytes" in host.bottom_bar._file.toolTip()
    assert f"{source.stat().st_size:,} bytes" in host.tabs.tabToolTip(host.tabs.indexOf(pane))


def test_afp_single_status_row_tracks_only_the_active_document(window, tmp_path, monkeypatch):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    host.supervisor.directory = tmp_path / "sessions"
    monkeypatch.setattr(host, "confirm_exit", lambda: True)
    window.resize(1280, 800)
    bar = host.bottom_bar
    panes = []
    for name in ("long-" * 20 + ".afp", "second.afp"):
        path = tmp_path / name
        path.write_bytes(synthetic() * 2)
        pane = host.open_path(path)
        wait_for(lambda pane=pane: pane.session.state == "ready" and pane.preview.has_image and not pane.pending)
        panes.append(pane)
    first, second = panes
    assert bar.height() == window.bottom_bar.height()
    assert bar._status.isVisible() and bar._size.isVisible()
    assert bar._layout.isVisible() and not bar._rotate.isVisible()
    assert bar._layout.currentText() == "Logical Pages"
    assert not second.task_bar.isVisible()
    assert second.fidelity.geometry().center().y() == second.page_context.geometry().center().y()
    assert second.page_context_media.isVisible()
    assert "DPI" in second.fidelity.text()
    assert "production" in second.fidelity.toolTip()
    assert "Ready" in bar._status.text()
    first.set_status("First tab only")
    first._show_page_context({"page": 1, "group": {}, "media": {}, "page_size_mm": [None, 0]})
    assert "First tab" not in bar._status.toolTip()
    assert bar._size.text() == "210.0 × 297.0 mm"
    host.tabs.setCurrentWidget(first)
    QApplication.processEvents()
    assert bar._status.toolTip() == "First tab only"
    assert bar._size.text() == "Unknown"
    assert "long-" in bar._file.toolTip()
    first._set_preview_status(144, ([{"impact": "omission"}], "Incomplete", False))
    assert "Incomplete" in first.fidelity.text() and first.preview_findings_button.isVisible()
    window.resize(960, 640)
    QApplication.processEvents()
    assert bar._status.isVisible() and bar._layout.isVisible()
    assert "Unknown" in bar._file.toolTip()
    assert first.fidelity.isVisible() and first.page_context_media.isVisible()
    assert first.preview_findings_button.geometry().right() < first.preview_findings_button.parentWidget().width()
    host.tabs.setCurrentWidget(second)
    assert bar._layout.currentText() == "Logical Pages"
    assert "First tab" not in bar._status.toolTip()
    bar._page.setText("2")
    monkeypatch.setattr(host.supervisor, "_pump", lambda: None)
    first.session.request("search", {"sequence": first.search_panel.sequence})
    assert bar.page_box_text() == "2"
    assert not second.task_bar.isVisible()
    first.session.search_progress.emit(first.search_panel.sequence, 0.45, "Looking up page text")
    first.session.search_progress.emit(first.search_panel.sequence - 1, 0.9, "Old results")
    host.tabs.setCurrentWidget(first)
    wait_for(lambda: first.task_bar.isVisible())
    assert first.task_bar._progress.value() == 45
    assert "Searching" in bar._status.text() and "45%" in bar._status.text()
    first.task_bar._cancel.click()
    assert first.task_bar.isHidden() and first.session.state == "ready"
    assert "Cancelled" in bar._status.text()
    assert not second.task_bar.active


@pytest.mark.parametrize("operation", ["selected-page", "after-preview", "cancel-queued", "banner", "cancel-dialog"])
def test_direct_print_spools_selected_afp_page_or_cancels(window, tmp_path, monkeypatch, operation):
    import pymupdf
    from PyQt6.QtPrintSupport import QPrinter
    from PyQt6.QtWidgets import QDialog

    from dialogs.document_dialogs import PrintOptionsDialog
    from tests.test_afp_batch_pdf import source_afp

    if not PYTHON.exists():
        pytest.skip("Independent D-drive AFP development runtime is unavailable")
    source = tmp_path / "direct.afp"
    source_afp(source, count=3)
    original = source.read_bytes()
    output = tmp_path / "spooled.pdf"
    prior_banner = operation != "banner"
    window.settings.set_print_profile({"banner_sheet": prior_banner, "copies": 4, "page_mode": "custom",
                                       "page_range": "5-8", "offset_left": 2.5})
    previous_profile = window.settings.get_print_profile()
    previous_offsets = window.settings.get_print_offsets()

    def choose(options):
        assert options.page_count == 3
        assert options.banner_sheet.isChecked() == prior_banner
        assert options.copies.value() == 1 and options.all_pages.isChecked()
        if operation == "cancel-dialog":
            options.banner_sheet.setChecked(not prior_banner)
            options.reject()
            return options.result()
        options.printer.addItem("Synthetic queue")
        options.printer.setCurrentText("Synthetic queue")
        options.current.setChecked(True)
        options.banner_sheet.setChecked(operation == "banner")
        options._validate()
        assert options.result() == QDialog.DialogCode.Accepted
        if operation == "after-preview":
            pane.session.request("fields", {"limit": 1})
            assert pane.session.state == "busy"
        return options.result()

    def printer_for(details):
        assert details["printer"] == "Synthetic queue"
        printer = QPrinter()
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(output))
        printer.setResolution(72)
        return printer

    monkeypatch.setattr(PrintOptionsDialog, "exec", choose)
    monkeypatch.setattr(window, "_create_printer", printer_for)
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    host.supervisor.directory = tmp_path / "sessions"
    monkeypatch.setattr(host, "confirm_exit", lambda: True)
    pane = host.open_path(source)
    wait_for(lambda: pane.session.state == "failed" or pane.session.state == "ready" and pane.preview.has_image)
    assert pane.session.state == "ready", pane.session.error
    pane.show_page(1)
    wait_for(lambda: pane.session.state == "ready" and pane.preview.has_image)
    action = host.actions.get("print")
    assert action is not None and action.isEnabled()
    assert action.shortcut() == QKeySequence("Ctrl+P")
    if operation == "cancel-queued":
        # Hold the AFP worker request in the queue; leave the UI cancellation path live.
        monkeypatch.setattr(host.supervisor, "_pump", lambda: None)
    action.trigger()
    if operation == "cancel-dialog":
        assert host.direct_print is None and not output.exists()
        assert window.settings.get_print_profile() == previous_profile
        return
    assert window.settings.get_print_profile() == {**previous_profile, "banner_sheet": operation == "banner"}
    assert window.settings.get_print_offsets() == previous_offsets
    if operation == "cancel-queued":
        assert pane.session.state == "queued"
        assert pane.task_bar.isVisible() and "Printing" in host.bottom_bar._status.text()
        pane.task_bar._cancel.click()
        assert host.direct_print is None
        assert pane.session.state == "ready"
        assert "cancelled" in host.bottom_bar._status.toolTip()
        assert not output.exists()
        assert not list(pane.session.snapshot.directory.glob("*.pdf"))
        return
    wait_for(lambda: output.exists() and "sent to printer" in pane.status.casefold())
    with pymupdf.open(output) as document:
        assert document.page_count == (2 if operation == "banner" else 1)
        assert document[0].rect.width * 25.4 / 72 == pytest.approx(210, abs=.3)
        if operation == "banner":
            summary = document[0].get_text()
            assert "direct.afp" in summary
            assert "Source pages 2 (1 body page per copy)" in " ".join(summary.split())
    assert not list(pane.session.snapshot.directory.glob("*.pdf"))
    assert source.read_bytes() == original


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


def test_afp_application_menu_groups_commands_without_duplicate_workspace_entry(window):
    from PyQt6.QtGui import QAction

    controller = window._mode_controller
    controller.request_mode("afp")
    expected = [
        "AFP Tools", None,
        "PDF Workspace", "Document Designer…", "Visual Workflow…", None,
        "Command Palette…", "Keyboard Shortcuts", None,
        "README", "About PDFDocuEdit Pro", None,
        "Quit",
    ]

    def menu_items():
        menu = window.command_bar._main_menu_button.menu()
        return menu.actions()

    def labels():
        return [None if action.isSeparator() else action.text() for action in menu_items()]

    assert labels() == expected
    assert menu_items()[0].menu() is controller.afp_host.menu
    by_name = {action.text(): action for action in menu_items() if not action.isSeparator()}
    assert by_name["Command Palette…"].shortcut() == QKeySequence("Ctrl+K")
    assert by_name["Keyboard Shortcuts"].shortcut() == QKeySequence("Ctrl+/")
    by_name["PDF Workspace"].trigger()
    assert controller.modes.mode == WorkspaceMode.PDF
    controller.request_mode("afp")
    assert labels() == expected
    window.command_bar.add_settings_action(QAction("Test setting", window))
    assert labels() == expected[:-1] + ["Settings", None, "Quit"]
    controller.sync_mode(WorkspaceMode.AFP)
    assert labels() == expected[:-1] + ["Settings", None, "Quit"]


def test_afp_shortcuts_respect_configured_global_bindings(window):
    controller = window._mode_controller
    window.settings.set_shortcut_overrides({"preferences": "Ctrl+G"})
    window._build_command_registry()
    window._apply_command_shortcuts()
    controller.request_mode("afp")
    host = controller.afp_host
    preferences = next(shortcut for shortcut in window._command_shortcuts if shortcut.property("commandId") == "preferences")
    assert preferences.isEnabled() and preferences.key() == QKeySequence("Ctrl+G")
    bindings = {command.id: command.shortcut for command in controller.commands()}
    assert bindings["afp.goto"] == ""
    assert bindings["afp.first"] == "Home"
    assert bindings["afp.last"] == "End"
    assert bindings["afp.page_media"] == "Ctrl+Shift+M"
    assert bindings["afp.preview_findings"] == "Ctrl+Shift+I"
    assert bindings["afp.check"] == "F5"
    controller.request_mode("designer")
    assert all(action.shortcut().isEmpty() for action in host.actions.values())


def test_afp_tools_menu_opens_filtered_shortcut_preferences(window, monkeypatch):
    from core import viewer

    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host

    def configure(dialog):
        assert dialog.shortcut_filter.text() == "AFP Studio"
        assert dialog._selected_shortcut_id().startswith("afp.")
        for row in range(dialog.shortcut_table.rowCount()):
            item = dialog.shortcut_table.item(row, 0)
            if item.data(Qt.ItemDataRole.UserRole) == "afp.batch_pdf":
                dialog.shortcut_table.selectRow(row)
                break
        QTest.keyClick(dialog.shortcut_editor, Qt.Key.Key_B,
                       Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
        dialog.accept()
        return dialog.result()

    monkeypatch.setattr(viewer.PreferencesDialog, "exec", configure)
    action = next(action for action in host.tools_menu.actions() if action.text() == "Customize shortcuts…")
    action.trigger()
    assert window.settings.get_shortcut_overrides()["afp.batch_pdf"] == "Ctrl+Alt+B"
    assert host.actions["batch_pdf"].shortcut() == QKeySequence("Ctrl+Alt+B")


def test_afp_shortcuts_can_be_configured_before_opening_the_workspace(window):
    from core.settings import SettingsManager
    from ui.diagnostics_dialog import PreferencesDialog

    controller = window._mode_controller
    commands = window._preferences_commands()
    assert controller.afp_host is None
    dialog = PreferencesDialog(window.settings, commands=commands)
    for row in range(dialog.shortcut_table.rowCount()):
        if dialog.shortcut_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == "afp.batch_report":
            dialog.shortcut_table.selectRow(row)
            break
    dialog.shortcut_editor.setKeySequence(QKeySequence("Ctrl+K, Ctrl+B"))
    assert not dialog._assign_shortcut() and "Command Palette" in dialog.shortcut_status.text()
    dialog.shortcut_editor.setKeySequence(QKeySequence("Ctrl+S"))
    assert dialog._assign_shortcut()  # PDF Save uses this key in a different workspace.
    dialog.accept()
    assert SettingsManager(window.settings.path).get_shortcut_overrides() == {"afp.batch_report": "Ctrl+S"}

    controller.request_mode("afp")
    host = controller.afp_host
    assert host.actions["batch_report"].shortcut() == QKeySequence("Ctrl+S")
    command = next(command for command in controller.commands() if command.id == "afp.batch_report")
    assert command.shortcut == "Ctrl+S"
    window.activateWindow()
    host.setFocus()
    QApplication.processEvents()
    QTest.keyClick(host, Qt.Key.Key_S, Qt.KeyboardModifier.ControlModifier)
    assert host.batch_dialog.isVisible()
    host.batch_dialog.close()
    controller.request_mode("pdf")
    assert host.actions["batch_report"].shortcut().isEmpty()
    assert window.save_action.shortcut() == QKeySequence("Ctrl+S")
    dialog.deleteLater()


def test_afp_clear_and_restore_keep_unassigned_defaults_and_saved_settings(window):
    from ui.diagnostics_dialog import PreferencesDialog

    overrides = {"afp.batch_pdf": "Ctrl+Alt+B", "afp.find": ""}
    window.settings.set_shortcut_overrides(overrides)
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    assert host.actions["find"].shortcut().isEmpty()
    assert host.actions["batch_pdf"].shortcut() == QKeySequence("Ctrl+Alt+B")
    dialog = PreferencesDialog(window.settings, commands=window._preferences_commands())
    for row in range(dialog.shortcut_table.rowCount()):
        if dialog.shortcut_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == "afp.batch_pdf":
            dialog.shortcut_table.selectRow(row)
            assert dialog.shortcut_table.item(row, 3).text() == "Unassigned"
            break
    dialog._restore_shortcut()
    dialog.accept()
    assert window.settings.get_shortcut_overrides() == {"afp.find": ""}
    window._build_command_registry()
    window._apply_command_shortcuts()
    assert host.actions["batch_pdf"].shortcut().isEmpty()
    assert host.actions["find"].shortcut().isEmpty()
    dialog.deleteLater()


def test_afp_preferences_do_not_clear_a_default_reserved_by_a_global_shortcut(window):
    from ui.diagnostics_dialog import PreferencesDialog

    window.settings.set_shortcut_overrides({"preferences": "Ctrl+G"})
    window._build_command_registry()
    window._apply_command_shortcuts()
    dialog = PreferencesDialog(window.settings, commands=window._preferences_commands())
    assert dialog._shortcut_values["afp.goto"] == ""
    dialog.accept()
    assert "afp.goto" not in window.settings.get_shortcut_overrides()
    window.settings.set_shortcut_overrides({})
    window._build_command_registry()
    window._apply_command_shortcuts()
    window._mode_controller.request_mode("afp")
    assert window._mode_controller.afp_host.actions["goto"].shortcut() == QKeySequence("Ctrl+G")
    dialog.deleteLater()


def test_navigation_reveals_source_path_and_keeps_group_selection(app):
    from PyQt6.QtWidgets import QWidget

    from afp.navigation_ui import Navigation

    nav = Navigation(QWidget())
    requests = []
    nav.requested.connect(requests.append)
    nav.mode.setCurrentIndex(1)
    nav.follow(2)
    meta = {"complete": True, "limited": False}
    nav.receive({**meta, "page": 2, "path": [0, 90], "windows": [
        {"parent": None, "cursor": 0}, {"parent": 0, "cursor": 0},
    ]}, requests[-1])
    for parent, row in (
        (None, {"offset": 0, "kind": "document", "label": None, "document_id": 1,
                "last_page": 2, "page": 1, "has_children": True}),
        (0, {"offset": 90, "kind": "page", "label": None, "document_id": 1,
             "last_page": 2, "page": 2, "has_children": False}),
    ):
        nav.receive({**meta, "page": None, "parent": parent, "cursor": 0,
                     "items": [row], "next_cursor": None}, requests[-1])
    assert nav.tree.currentItem().text(0) == "Page 2"
    assert nav.tree.topLevelItem(0).isExpanded()
    nav.deleteLater()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_native_sheet_navigation_and_qc_crop(window, tmp_path, monkeypatch):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    monkeypatch.setattr(host, "confirm_exit", lambda: True)
    source = tmp_path / "paired.afp"
    build = """
import sys
from pathlib import Path
from afpstudio.testing import synthetic as sf
fields = [sf.bdt(), sf.bfm(), sf.bmm("WHITE"), sf.mdd(210, 297),
          sf.structured_field(0xD3ACAF, b"\\0" * 6), sf.mcc([(1,1,1), (1,1,2)]),
          sf.mmc(1, 2, source_selector=3), sf.mmc(2, 2, source_selector=3),
          sf.emm("WHITE"), sf.efm(), sf.imm("WHITE"), sf.bng("SET"),
          (sf.bpg() + sf.pgd(210, 297) + sf.epg()) * 3, sf.eng("SET"), sf.edt()]
Path(sys.argv[1]).write_bytes(b"".join(fields))
"""
    subprocess.run([str(PYTHON), "-c", build, str(source)], cwd=ENGINE,
                   env={**os.environ, "PYTHONPATH": str(ENGINE / "backend")}, check=True, timeout=20)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    pane = host.open_path(source)
    mime_data = []
    coordinate_data = []
    clipboard = type("Clipboard", (), {
        "setMimeData": lambda self, data: mime_data.append(data),
        "setText": lambda self, text: coordinate_data.append(text),
    })()
    monkeypatch.setattr(QApplication, "clipboard", lambda: clipboard)
    try:
        wait_for(lambda: pane.preview.has_image and "0x03" in pane.page_context.toolTip())
        pane.navigation.mode.setCurrentIndex(1)
        host.bottom_bar._layout.setCurrentIndex(1)
        wait_for(lambda: pane.sheet.companion.has_image)
        assert pane.sheet.companion_page == 2
        assert "Back · Source page 2" in pane.sheet.companion_label.text()
        view = pane.sheet.companion
        pane.capture_view = view
        pane.begin_capture()
        rect = view.sceneRect()
        def point(x, y):
            return view.mapFromScene(QPointF(rect.width() * x, rect.height() * y))

        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=point(.25, .25))
        QTest.mouseMove(view.viewport(), point(.55, .55))
        QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=point(.55, .55))
        assert pane.capture.ready()
        pane.copy_coordinates.click()
        assert len(coordinate_data) == 1 and "Source page 2" in coordinate_data[0]
        assert "X 52" in coordinate_data[0] and "mm" in coordinate_data[0]
        pane.copy_image.click()
        wait_for(lambda: len(mime_data) == 1)
        assert bytes(mime_data[0].data("image/png")).startswith(b"\x89PNG")
        assert abs(mime_data[0].imageData().width() - 744) < 25
        pane.sheet.companion_column.hide()
        assert not view.has_image
        host.image_cache.clear_session(pane.session.snapshot.session_id)
        pane.sheet.companion_column.show()
        wait_for(lambda: view.has_image)
        pane.show_page(2)
        wait_for(lambda: "Back · No source page" in pane.sheet.companion_label.text())
        wait_for(lambda: pane.navigation.tree.currentItem() is not None
                 and pane.navigation.tree.currentItem().text(0) == "Page 3")
        assert pane.capture.view is None
        assert len(mime_data) == 1
        assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
    finally:
        host.close_tab(host.tabs.indexOf(pane))
        wait_for(lambda: not host.supervisor.sessions)


def test_afp_index_applies_exact_filters_independently(app):
    panel = SearchPanel(table, "cp500")
    requests = []
    panel.requested.connect(lambda op, payload: requests.append((op, payload)))
    panel.set_mode("index")
    panel.tag_name.setText("Account")
    panel.tag_value.setText("0012")
    panel.apply_tags.click()
    operation, request = requests[-1]
    assert operation == "search_index"
    assert (request["query"], request["tag_name"], request["tag_value"]) == ("", "Account", "0012")
    panel.set_mode("text")
    panel.start("words")
    assert "tag_name" not in requests[-1][1]
    panel.deleteLater()


def test_afp_text_search_keeps_hits_while_continuing_past_a_scan_budget(app):
    panel = SearchPanel(table, "cp500")
    requests = []
    panel.requested.connect(lambda operation, payload: requests.append((operation, payload)))
    panel.start("sample")
    assert panel.receive("search", {
        "search_sequence": requests[-1][1]["sequence"], "items": [{"page": 5, "text": "sample"}], "next_cursor": 10,
        "first_page": 1, "through_page": 11, "scanned_pages": 11, "total_pages": 20,
        "work_limited": True, "complete": False,
    })
    assert panel.loading and requests[-1][1]["cursor"] == 10 and requests[-1][1]["limit"] == 199
    assert panel.receive("search", {
        "search_sequence": requests[-1][1]["sequence"], "items": [{"page": 20, "text": "sample"}], "next_cursor": None,
        "first_page": 12, "through_page": 20, "scanned_pages": 9, "total_pages": 20, "complete": True,
    })
    assert [item["page"] for item in panel.model.rows] == [5, 20]
    assert "1–20 / 20" in panel.status.text()
    assert not panel.cursor_history
    panel.close()


def test_afp_text_result_navigation_returns_to_the_previous_result_window(app):
    panel = SearchPanel(table, "cp500")
    requests = []
    panel.requested.connect(lambda _, payload: requests.append(payload))
    panel.start("sample")

    def receive(page, cursor):
        panel.receive("search", {
            "search_sequence": requests[-1]["sequence"], "items": [{"page": page, "text": "sample"}],
            "first_page": page, "through_page": page, "total_pages": 20,
            "scanned_pages": 1, "next_cursor": cursor, "complete": cursor is None,
        })

    receive(1, 25)
    panel.next.click()
    assert requests[-1]["cursor"] == 25
    receive(20, None)
    assert [row["page"] for row in panel.model.rows] == [20]
    panel.previous.click()
    assert requests[-1]["cursor"] == 0
    receive(1, 25)
    assert [row["page"] for row in panel.model.rows] == [1]
    assert not panel.cursor_history
    assert (panel.previous.text(), panel.next.text()) == ("Previous results", "Next results")
    panel.close()


def test_afp_search_discards_superseded_results_and_errors(app):
    panel = SearchPanel(table, "cp500")
    requests = []
    panel.requested.connect(lambda operation, data: requests.append((operation, data)))
    panel.set_mode("index")
    panel.start("000173")
    previous = requests[-1][1]["sequence"]
    panel.start("000294")
    current = requests[-1][1]["sequence"]
    panel.progress(previous, 0.5, "Old search in progress")
    assert "Old search" not in panel.status.text()
    panel.progress(current, 0.5, "Current search in progress")
    assert "Current search" in panel.status.text()
    assert not panel.failed("search_index", "An older search was cancelled.", previous)
    assert not panel.receive("search_index", {"search_sequence": previous})
    assert panel.loading and not panel.model.rows
    assert panel.receive("search_index", {"search_sequence": current, "items": [
        {"kind": "tag", "label": "ACCOUNT", "value": "000294", "first_page": 2, "last_page": 3},
    ], "total": 1, "complete": True, "next_cursor": None})
    assert not panel.loading and panel.model.rows[0]["span"] == "2–3"
    panel.start("pending")
    pending = requests[-1][1]["sequence"]
    panel.set_mode("text")
    assert panel.query == "pending"
    assert not panel.receive("search_index", {"search_sequence": pending})
    assert not panel.loading and not panel.model.rows
    panel.deleteLater()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_afp_index_search_finds_a_tag_and_navigates_its_group(window, tmp_path, monkeypatch):
    def field(identifier, payload=b""):
        return b"\x5a" + (8 + len(payload)).to_bytes(2, "big") + bytes.fromhex(identifier) + b"\0\0\0" + payload

    def triplet(identifier, payload):
        return bytes((2 + len(payload), identifier)) + payload

    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    monkeypatch.setattr(host, "confirm_exit", lambda: True)
    assert host.search_source.currentData() == "text"
    source = tmp_path / "index.afp"
    name = "LETTERS ".encode("cp500")
    tag = triplet(2, b"\x0b\x00" + "ACCOUNT".encode("cp500")) + triplet(0x36, b"\0\0" + "000173".encode("cp500"))
    page_name = "PAGE0001".encode("cp500")
    page = synthetic().replace(b"PAGE0001", page_name)
    page_end = field("d3a9af", page_name)
    text_field = field("d3ee9b", b"\x2b\xd3" + triplet(0xda, "Ref 000173".encode("cp500")))
    page_with_text = page[:-len(page_end)] + text_field + page_end
    source.write_bytes(field("d3a8a8") + field("d3a8ad", name) + field("d3a090", tag)
                       + page + page_with_text + field("d3a9ad", name) + field("d3a9a8"))
    pane = host.open_path(source)
    wait_for(lambda: pane.preview.has_image)
    host.search_source.setCurrentIndex(host.search_source.findData("index"))
    window.activateWindow()
    window.raise_()
    QTest.qWaitForWindowActive(window)
    pane.preview.setFocus()
    QTest.keyClick(pane.preview, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    assert host.search.hasFocus() and host.search_source.currentData() == "index"
    QTest.keyClick(host.search, Qt.Key.Key_Return)
    panel = pane.search_panel
    wait_for(lambda: bool(panel.model.rows))
    assert panel.model.rows[0]["group"] == "LETTERS"

    host.search.setText("000173")
    host.search.returnPressed.emit()
    pane._interrupt_review("Preflight unavailable")
    assert panel.loading
    wait_for(lambda: any(row.get("value") == "000173" for row in panel.model.rows))
    row = panel.model.rows[0]
    assert (row["label"], row["first_page"], row["last_page"]) == ("ACCOUNT", 1, 2)
    panel.view.setCurrentIndex(panel.model.index(0, 0))
    panel.last.click()
    assert pane.page_index0 == 1
    panel.view.setFocus()
    QTest.keyClick(panel.view, Qt.Key.Key_Return)
    assert pane.page_index0 == 0

    panel.details.click()
    expected_hex = "000173".encode("cp500").hex().upper()
    wait_for(lambda: expected_hex in panel.detail_dialog.details.toPlainText())
    panel.detail_dialog.reject()
    other_source = tmp_path / "other.afp"
    other_source.write_bytes(synthetic())
    other = host.open_path(other_source)
    assert host.search_source.currentData() == "text" and not host.search.text()
    host.tabs.setCurrentWidget(pane)
    assert host.search_source.currentData() == "index" and host.search.text() == "000173"
    host.search_source.setCurrentIndex(host.search_source.findData("text"))
    assert host.search.text() == "000173"
    host.search.returnPressed.emit()
    wait_for(lambda: any(row.get("page") == 2 for row in panel.model.rows))
    assert panel.model.rows[0]["group"] == "LETTERS"
    for item in (other, pane):
        host.close_tab(host.tabs.indexOf(item))
    wait_for(lambda: not host.supervisor.sessions)


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_afp_shortcuts_navigate_and_keep_text_editing_local(window, tmp_path):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    source = tmp_path / "shortcuts.afp"
    source.write_bytes(synthetic() * 3)
    pane = host.open_path(source)
    wait_for(lambda: pane.preview.has_image)
    window.activateWindow()
    window.raise_()
    QTest.qWaitForWindowActive(window)
    pane.preview.setFocus()
    QApplication.processEvents()
    QTest.keyClick(pane.preview, Qt.Key.Key_End)
    assert pane.page_index0 == 2
    QTest.keyClick(pane.preview, Qt.Key.Key_Home)
    assert pane.page_index0 == 0

    QTest.keyClick(pane.preview, Qt.Key.Key_G, Qt.KeyboardModifier.ControlModifier)
    page_box = host.bottom_bar._page
    assert page_box.hasFocus() and page_box.selectedText() == "1"
    QTest.keyClick(page_box, Qt.Key.Key_End)
    assert pane.page_index0 == 0 and page_box.cursorPosition() == 1
    QTest.keyClick(page_box, Qt.Key.Key_Home)
    assert page_box.cursorPosition() == 0
    page_box.setText("2")
    QTest.keyClick(page_box, Qt.Key.Key_Return)
    wait_for(lambda: pane.preview.has_image and pane.page_index0 == 1)

    pane.preview.setFocus()
    modifiers = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier
    QTest.keyClick(pane.preview, Qt.Key.Key_M, modifiers)
    assert pane.inspector.currentWidget() is pane.media
    QTest.keyClick(pane.preview, Qt.Key.Key_I, modifiers)
    assert pane.inspector.currentWidget() is pane.preview_findings
    wait_for(lambda: host.actions["check"].isEnabled())
    QTest.keyClick(pane.preview, Qt.Key.Key_F5)
    assert pane.rechecking
    wait_for(lambda: pane.check_status.text().startswith("Recheck complete"))
    host.close_tab(host.tabs.indexOf(pane))
    wait_for(lambda: not host.supervisor.sessions)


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
    assert "production" in pane.fidelity.toolTip().lower()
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
    assert "structure only" in pane.status.lower()
    for key in ("previous", "next", "fit", "check", "profiles", "csv", "xlsx"):
        assert not host.actions[key].isEnabled()
    assert not host.search.isEnabled()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_afp_canvas_menu_and_background_preview_refinement(window, tmp_path):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    source = tmp_path / "preview-menu.afp"
    source.write_bytes(synthetic() * 2)
    pane = host.open_path(source)
    wait_for(lambda: pane.preview.has_image)
    assert "96 DPI" in pane.fidelity.text()
    pane.preview.set_zoom(2.8)
    wait_for(lambda: "300 DPI" in pane.fidelity.text())
    assert pane.preview.zoom_percent == 280
    viewport = pane.preview.viewport()
    position = viewport.rect().center()
    QApplication.sendEvent(viewport, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, position, viewport.mapToGlobal(position)))
    assert host.preview_menu.isVisible()
    host.preview_menu.hide()
    QTest.keyClick(pane.preview, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    assert host.preview_menu.isVisible()
    assert host.actions["page_media"] in host.preview_menu.actions()
    host.preview_menu.hide()
    assert host.actions["last"].isEnabled()
    assert not host.actions["first"].isEnabled()
    host.actions["last"].trigger()
    wait_for(lambda: pane.preview.has_image and pane.page_index0 == 1)
    pane._received("error", {"operation": "render", "code": "engine_error", "message": "Could not refine page",
                             "preview_request": {"sequence": pane._preview_sequence, "dpi": 300}})
    assert pane.operation_errors.get("render")
    host.actions["first"].trigger()
    assert pane.preview.last_key[-1] == 300
    assert "render" not in pane.operation_errors
    host.actions["page_media"].trigger()
    assert pane.inspector.currentWidget() is pane.media
    assert not pane.inspector.isHidden()
    host.actions["preview_findings"].trigger()
    assert pane.inspector.currentWidget() is pane.preview_findings
    host.close_tab(host.tabs.indexOf(pane))
    wait_for(lambda: not host.supervisor.sessions)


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


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_afp_viewer_chrome_keeps_preview_and_controls_reachable(window, tmp_path):
    controller = window._mode_controller
    controller.set_animations_enabled(False)
    window.resize(960, 640)
    controller.request_mode("afp")
    host = controller.afp_host
    source = tmp_path / "two-pages.afp"
    source.write_bytes(synthetic() * 2)
    pane = host.open_path(source)
    wait_for(lambda: pane.preview.has_image and pane.session.state == "ready")

    assert isinstance(host.bottom_bar, BottomBar)
    assert host.tabs.objectName() == window.workspace._tabs.objectName()
    assert host.bottom_bar.y() >= host.tabs.geometry().bottom()
    assert not pane.inspector.isVisible() and not pane.results.isVisible()
    assert pane.pages.currentIndex().row() == 0
    assert host.open_button.isVisible()
    assert {host.actions[key] for key in ("check", "profiles", "csv", "xlsx")} <= set(host.tools_menu.actions())
    tab_button = host.tabs.tabBar().tabButton(0, QTabBar.ButtonPosition.RightSide)
    assert tab_button.objectName() == "tabCloseButton"
    window._apply_theme("dark")
    dark_close_icon = tab_button.icon().cacheKey()
    window._apply_theme("light")
    assert tab_button.icon().cacheKey() != dark_close_icon

    host.actions["inspector"].trigger()
    QApplication.processEvents()
    assert pane.inspector.isVisible() and pane.preview.width() > pane.inspector.width()
    navigation = host.bottom_bar._page
    navigation.setText("2")
    QTest.keyClick(navigation, Qt.Key.Key_Return)
    wait_for(lambda: pane.preview.has_image and pane.session.state == "ready")
    assert pane.pages.currentIndex().row() == 1
    assert host.bottom_bar.page_box_text() == "2"
    host.bottom_bar.actualSizeClicked.emit()
    assert pane.preview.transform().m11() == pytest.approx(1)
    QTest.mouseClick(host.bottom_bar._zoom_in, Qt.MouseButton.LeftButton)
    assert pane.preview.transform().m11() == pytest.approx(1.25)
    host.bottom_bar.fitWidthClicked.emit()
    assert pane.preview.sceneRect().width() * pane.preview.transform().m11() <= pane.preview.viewport().width()

    host.actions["check"].trigger()
    assert pane.results.isVisible() and pane.results.tabText(pane.results.currentIndex()) == "Preflight"
    QApplication.processEvents()
    assert pane.results.height() >= 140 and pane.preview.height() > pane.results.height()
    wait_for(lambda: pane.session.state == "ready")
    host.search.setText("AFP")
    host.search.returnPressed.emit()
    wait_for(lambda: pane.results.currentWidget() is pane.search_panel and pane.session.state == "ready")
    QTest.mouseClick(tab_button, Qt.MouseButton.LeftButton)
    wait_for(lambda: host.tabs.count() == 0)


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_media_filters_follow_pages_and_recheck_uses_active_profile(window, tmp_path):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    source = tmp_path / "mixed.afp"
    profile = mixed_media_source(source)
    original = source.read_bytes()
    pane = host.open_path(source)

    def idle():
        return pane.session.state == "ready" and not pane.pending

    wait_for(lambda: idle() and pane.media_model.rowCount() == 100)
    host.apply_profile(profile)
    wait_for(lambda: idle() and pane.profile_name == "Test printer")
    assert "Test printer" in pane.check_context.text()
    assert pane.session.snapshot.sha256[:12] in pane.check_context.text()

    pane.set_panel_visible("inspector", True)
    pane.inspector.setCurrentWidget(pane.media)
    assert pane.media_model.rows[0]["call_tray"] == "3 (0x03)"
    assert pane.media_model.rows[0]["tray"] == "Tray 1"
    pane.media.tray_details.click()
    details = pane.media._tray_dialog
    wait_for(lambda: "3 (0x03)" in details.definitions.toPlainText())
    assert "MMC @" in details.definitions.toPlainText()
    assert "Explicit IMM @" in details.evidence.toPlainText()
    details.reject()
    pane.media.selector.setText("0x03")
    pane.media.selector.returnPressed.emit()
    wait_for(lambda: idle() and not pane.media.loading and pane.media.matched == 110)
    pane.media.selector.clear()
    pane.media.stock.setText("blue")
    pane.media.tray.setText("2")
    pane.media.sides.setCurrentIndex(pane.media.sides.findData("duplex"))
    pane.media.stock.returnPressed.emit()
    wait_for(lambda: idle() and not pane.media.loading and pane.media.matched == 120)
    assert pane.media_model.rows[0]["page_number"] == 111
    assert "outside filter" in pane.media_status.text().lower()

    pane.media.view.clicked.emit(pane.media_model.index(3, 0))
    wait_for(lambda: idle() and pane.preview.has_image and pane.page_index0 == 113)
    assert pane.media.view.currentIndex().row() == 3
    pane.show_page(226)
    wait_for(lambda: idle() and pane.media.offset == 100 and not pane.media.loading)
    assert pane.media_model.rows[pane.media.view.currentIndex().row()]["page_number"] == 227

    host.check()
    assert pane.rechecking
    wait_for(lambda: idle() and pane.check_status.text().startswith("Recheck complete"))
    assert pane.profile_name == "Test printer" and pane.media.matched == 120
    assert source.read_bytes() == original

    host.check()
    host.cancel()
    pane._received("recheck", {})
    assert not pane.rechecking and "cancelled" in pane.check_status.text().lower()
    wait_for(idle)

    pane.media.stock.clear()
    pane.media.tray.clear()
    pane.media.sides.setCurrentIndex(0)
    pane.media.unresolved.setChecked(True)
    pane.media.stock.returnPressed.emit()
    wait_for(lambda: idle() and not pane.media.loading and pane.media.matched == 1)
    assert pane.media_model.rows[0]["page_number"] == 231

    source.write_bytes(original + b"external change")
    host.check()
    assert pane.source_changed and not pane.rechecking
    assert "Reopen" in pane.check_status.text()
    assert "Previous snapshot" in pane.media.notice.text()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_open_same_afp_reuses_tab_until_options_or_source_change(window, tmp_path):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    source = tmp_path / "reuse.afp"
    source.write_bytes(synthetic())
    first = host.open_path(source)
    try:
        assert host.open_path(source, {"input_format": "standard", "codepage": "cp500", "form_defs": []}) is first
        second = host.open_path(source, {"codepage": "cp037"})
        assert second is not first
        wait_for(lambda: first.session.state == second.session.state == "ready")
        source.write_bytes(synthetic() * 2)
        assert host.open_path(source) not in (first, second)
        assert host.tabs.count() == 3
    finally:
        host.shutdown()
        wait_for(lambda: not host.supervisor.sessions)


def test_open_during_preparation_checks_source_signatures(window, tmp_path, monkeypatch):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    source = tmp_path / "changing.afp"
    source.write_bytes(synthetic())
    monkeypatch.setattr(host.supervisor, "_prepare", lambda session: None)
    first = host.open_path(source)
    try:
        assert first.session.snapshot is None
        assert host.open_path(source) is first
        source.write_bytes(synthetic() * 2)
        assert host.open_path(source) is not first
        assert host.tabs.count() == 2
    finally:
        host.shutdown()
        wait_for(lambda: not host.supervisor.sessions)
