"""Regression reproductions from the independent whole-branch review."""
from types import SimpleNamespace

import pytest
from PyQt6 import sip
from PyQt6.QtCore import QCoreApplication
from PyQt6.QtWidgets import QDialog, QLabel, QPushButton

from tests import test_private_auth_ui as auth_shared
from tests.composition import test_workspace_modes as shared
from tests.test_afp_reports_ui import open_ready
from tests.test_afp_supervisor import wait_for

app, window, private = shared.app, shared.window, auth_shared.private


@pytest.mark.parametrize("order", [(0, 1), (1, 0)])
@pytest.mark.parametrize("exit_app", [False, True])
def test_all_exports_finish_before_session_and_pane_close(window, tmp_path, order, exit_app):
    host, pane, _ = open_ready(window, tmp_path)
    tasks = [SimpleNamespace(pane=pane, profile_request=None, target=tmp_path / str(index),
                             signals=QLabel(), cancel=lambda: None) for index in range(2)]
    host.exports.extend(tasks)
    try:
        if exit_app:
            assert not host.shutdown()
        else:
            host.close_tab(host.tabs.indexOf(pane))
        host._export_finished(tasks[order[0]], "Export cancelled.")
        QCoreApplication.processEvents()
        assert pane.session.state not in {"closed", "closing"}
        assert not sip.isdeleted(pane)
        host._export_finished(tasks[order[1]], "Export cancelled.")
        wait_for(lambda: not host.supervisor.sessions)
    finally:
        host.exports.clear()
        if pane.session.state != "closed":
            pane.session.close()
        wait_for(lambda: not host.supervisor.sessions)


def test_access_revocation_reaches_afp_and_admission_restore(private):
    private.controller.commit_approval(auth_shared.approved())
    calls = []
    private.viewer._mode_controller = SimpleNamespace(host=None, afp_host=SimpleNamespace(set_access=lambda value: calls.append(value)))
    private.lock("Revoked")
    assert calls == [False]
    private.controller.commit_approval(auth_shared.approved())
    assert calls == [False, True]


def test_cancel_queued_profile_allows_retry(window, tmp_path, monkeypatch):
    host, pane, _ = open_ready(window, tmp_path)
    monkeypatch.setattr(host.supervisor, "_pump", lambda: None)
    dialog = QDialog(pane)
    dialog.save, dialog.status = QPushButton(dialog), QLabel(dialog)
    dialog.save.setEnabled(False)
    profile = {"schema_version": "1.0", "printer_profile": "Queued", "media_maps": {}, "rules": []}
    host.apply_profile(profile, save_name="Queued", dialog=dialog)
    assert pane.session.state == "queued"
    host.cancel()
    assert pane.profile_request is None
    assert dialog.save.isEnabled()
    host.apply_profile(profile, save_name="Queued")
    host.cancel()


def test_resource_summary_discloses_partial_rows(window, tmp_path):
    host, pane, _ = open_ready(window, tmp_path)
    data = {key: {"value": None, "basis": "unknown"} for key in ("total_pages", "estimated_sheets", "mailpieces", "dispatched")}
    data.update(missing_resources=[{"kind": "font", "name": f"F{index}"} for index in range(100)], missing_resources_count=150)
    pane._received("statistics", data)
    text = pane.resources_status.text().lower()
    assert "100" in text and "150" in text and "complete report" in text


def test_revoked_workspace_cannot_queue_new_work(window, tmp_path):
    host, pane, source = open_ready(window, tmp_path)
    host.set_access(False)
    assert not host.supervisor.access_allowed
    with pytest.raises(ValueError):
        pane.session.request("statistics", {})
    with pytest.raises(ValueError):
        host.supervisor.open(source)
    host.set_access(True)
    wait_for(lambda: pane.session.state == "ready")


def test_oversized_profile_does_not_poison_retry_state(window, tmp_path):
    from afp.contracts import MAX_FRAME
    host, pane, _ = open_ready(window, tmp_path)
    profile = {"schema_version": "1.0", "printer_profile": "x" * MAX_FRAME, "media_maps": {}, "rules": []}
    with pytest.raises(ValueError):
        host.apply_profile(profile, save_name="Large")
    assert pane.profile_request is None
    assert pane.session.state == "ready"
