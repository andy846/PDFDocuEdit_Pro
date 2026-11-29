import os

import pytest
from openpyxl import load_workbook
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QFileDialog

from afp.batch_report import detect_format, write_workbook
from tests.composition import test_workspace_modes as shared
from tests.test_afp_supervisor import wait_for
from tests.test_afp_worker import PYTHON, synthetic

app = shared.app
window = shared.window


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_native_folder_action_finishes_with_bad_files_and_does_not_open_tabs(window, tmp_path, monkeypatch):
    from afp.batch_ui import BatchDialog

    job_dir = tmp_path / "inputs"
    job_dir.mkdir()
    framed = (b"\x5a\0\x08\xd3\xa8\xa8\0\0\0"
              + synthetic().replace(b"PAGE0001", "PAGE0001".encode("cp500"))
              + b"\x5a\0\x08\xd3\xa9\xa8\0\0\0")
    for name in ("003.AFP", "001.afp"):
        (job_dir / name).write_bytes(framed)
    (job_dir / "002.afp").write_bytes(b"not AFP")
    (job_dir / "sub").mkdir()
    (job_dir / "sub/ignored.afp").write_bytes(framed)
    target = tmp_path / "report.xlsx"
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **kw: str(job_dir))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(target), ""))
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    monkeypatch.setattr(host.supervisor, "directory", tmp_path / "sessions")
    action = host.actions["batch_report"]
    assert action.isEnabled() and action in host.batch_menu.actions()
    action.trigger()
    dialog = host.findChild(BatchDialog)
    dialog.folder_button.click()
    dialog.output_button.click()
    assert dialog.output_path.text() == str(target)
    dialog.start_button.click()
    assert dialog.close() and not dialog.isVisible()
    assert dialog.job.busy and host.actions["cancel_batch_report"].isEnabled()
    assert host.batch_button.text() == "Batch (1)"
    action.trigger()
    assert dialog.isVisible() and dialog.job.busy
    wait_for(lambda: target.exists() and not host.is_busy(), timeout=30)
    assert host.tabs.count() == 0
    assert dialog.files.rowCount() == 3 and host.batch_button.text() == "Batch"
    workbook = load_workbook(target, read_only=True)
    try:
        rows = list(workbook["Files"].values)[1:]
        assert [(row[0], row[1], row[2]) for row in rows] == [
            ("001.afp", 1, 0), ("002.afp", None, None), ("003.AFP", 1, 0),
        ]
        assert rows[1][6] == "Failed"
    finally:
        workbook.close()
        dialog.close()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
@pytest.mark.parametrize("mode", ["cancel", "alias", "source_changed", "destination_changed"])
def test_batch_publication_protects_existing_destination(window, tmp_path, mode):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    host.supervisor.directory = tmp_path / "sessions"
    host.batch_report()
    dialog = host.batch_dialog
    job = dialog.job
    folder = tmp_path / "inputs"
    folder.mkdir()
    source = folder / "01.afp"
    original = (b"\x5a\0\x08\xd3\xa8\xa8\0\0\0" + synthetic().replace(b"PAGE0001", "PAGE0001".encode("cp500"))
                + b"\x5a\0\x08\xd3\xa9\xa8\0\0\0")
    source.write_bytes(original)
    target = tmp_path / "out.xlsx"
    if mode == "alias":
        os.link(source, target)
    else:
        target.write_bytes(b"existing")
    target_before = target.read_bytes()
    done = []
    job.finished.connect(lambda ok, message: done.append((ok, message)))

    def progress(_count, _total, label):
        if mode == "cancel" and label.startswith("Reading"):
            QTimer.singleShot(0, job.cancel)
        if mode == "source_changed" and label.startswith("Writing"):
            source.write_bytes(original + b"\0")
        if mode == "destination_changed" and label.startswith("Writing"):
            target.write_bytes(b"new report created after overwrite confirmation")

    job.progress.connect(progress)
    try:
        job.start(folder, target, {"input_format": "auto"}, overwrite=True)
        wait_for(lambda: bool(done), timeout=30)
        assert not done[0][0], done
        expected_target = b"new report created after overwrite confirmation" if mode == "destination_changed" else target_before
        assert target.read_bytes() == expected_target
        assert source.read_bytes() == (original + b"\0" if mode == "source_changed" else original)
        assert not host.supervisor.sessions
        assert not list(target.parent.glob(".afp-publish-*"))
    finally:
        dialog.close()


def test_format_selection_uses_first_valid_structured_field(tmp_path):
    path = tmp_path / "source.afp"
    source = synthetic()
    first_length = int.from_bytes(source[1:3], "big") + 1
    path.write_bytes(source)
    assert detect_format(path) == "standard"
    path.write_bytes((first_length + 4).to_bytes(2, "big") + b"\0\0" + source)
    assert detect_format(path) == "rdw"


def test_hidden_batch_can_be_cancelled_from_batch_menu(window, tmp_path, monkeypatch):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    monkeypatch.setattr(host.supervisor, "directory", tmp_path / "sessions")
    folder = tmp_path / "source"
    folder.mkdir()
    (folder / "file.afp").write_bytes(synthetic())
    output = tmp_path / "out.xlsx"
    host.batch_report()
    dialog = host.batch_dialog
    dialog.folder.setText(str(folder))
    dialog.output_path.setText(str(output))
    dialog.start_button.click()
    dialog.close()
    host.actions["cancel_batch_report"].trigger()
    wait_for(lambda: not host.is_busy())
    assert not output.exists()
    assert not dialog.isVisible() and host.batch_button.text() == "Batch"


def test_batch_controls_and_six_results_stay_reachable(window):
    window.resize(1280, 800)
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    host.actions["batch_pdf"].trigger()
    dialog = host.batch_pdf_dialog
    dialog.resize(900, 600)
    for number in range(8):
        dialog.files.append({"filename": f"Test {number}.afp", "status": "PDF exported", "note": "Full result path"})
    dialog.output_mode.setCurrentIndex(dialog.output_mode.findData("pdf"))
    assert not dialog.profile_path.isVisible()
    dialog.output_mode.setCurrentIndex(dialog.output_mode.findData("jdf"))
    assert dialog.profile_path.isVisible()
    dialog.folder.setFocus()
    QTest.keyClick(dialog.folder, Qt.Key.Key_Tab)
    assert dialog.focusWidget() is dialog.folder_button
    visible_height = dialog.results.viewport().height()
    assert visible_height >= sum(dialog.results.rowHeight(i) for i in range(6))
    dialog.results.selectRow(0)
    assert dialog.detail.text() == "Full result path"
    dialog.resize(620, 490)
    dialog.source_options.click()
    assert dialog.start_button.isVisible() and dialog.start_button.geometry().bottom() < dialog.height()
    dialog.close()
    window.resize(960, 640)
    assert host.batch_button.isVisible() and host.search.width() >= 90


def test_batch_cancellation_counts_unstarted_files_without_one_model_insert_each(qt_application, tmp_path):
    from afp.batch_job import BatchReport, _BatchFile
    from afp.supervisor import Supervisor

    supervisor = Supervisor(tmp_path / "sessions")
    job = BatchReport(supervisor)
    job.sources = [(tmp_path / "input.afp", None)] * 20_000
    job.rows = []
    job._next_index = 1
    job._active = {0: _BatchFile(0, *job.sources[0])}
    job.busy, job.phase = True, "scan"
    emitted = []
    job.row_added.connect(lambda _index, row: emitted.append(row))
    job.cancel()
    wait_for(lambda: not job.busy)
    assert len(emitted) == 1 and emitted[0]["status"] == "Cancelled"
    assert job.unstarted_cancelled == 19_999


def test_excel_keeps_text_zeroes_and_missing_sheet_quantities(tmp_path):
    report = tmp_path / "batch.xlsx"
    write_workbook(report, [{"filename": "=unsafe.afp", "pages": 2, "groups": 0, "nested": 0,
                              "ungrouped": 2, "sheets": None, "status": "Attention", "note": "",
                              "media": [{"media_type": "004", "pages": 2, "sheets": None,
                                         "status": "Identified", "note": ""}]}])
    workbook = load_workbook(report)
    try:
        assert workbook.sheetnames == ["Files", "Media usage"]
        first = workbook["Files"]
        assert first["A2"].value == "=unsafe.afp" and first["A2"].data_type == "s"
        assert first["C2"].value == 0 and first["F2"].value is None
        assert workbook["Media usage"]["B2"].value == "004"
        assert workbook["Media usage"].auto_filter.ref == "A1:F2"
    finally:
        workbook.close()
