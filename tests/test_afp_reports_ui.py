"""Real native report exports and profile round trips remain AFP-owned."""
import json
import os

import pytest
from PyQt6.QtWidgets import QFileDialog

from tests.composition import test_workspace_modes as shared
from tests.test_afp_supervisor import wait_for
from tests.test_afp_worker import PYTHON, synthetic

app = shared.app
window = shared.window
pytestmark = pytest.mark.skipif(os.name != "nt" or not PYTHON.exists(), reason="Independent Windows AFP runtime not provisioned")


def open_ready(window, tmp_path):
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    source = tmp_path / "source.afp"
    source.write_bytes(synthetic())
    pane = host.open_path(source)
    wait_for(lambda: pane.session.state == "ready" and not pane.pending and pane.preview.has_image)
    return host, pane, source


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_export_dialog_and_atomic_background_publication(window, tmp_path, monkeypatch, fmt):
    host, pane, source = open_ready(window, tmp_path)
    target = tmp_path / ("report." + fmt)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **kw: (str(target), ""))
    host.export_report(fmt)
    wait_for(lambda: target.exists() and not host.exports)
    assert target.stat().st_size > 0
    assert source.read_bytes() == synthetic()
    assert "saved" in pane.status.text().lower()
    assert not list(tmp_path.glob(".afp-publish-*"))


def test_profile_save_reuse_and_unknown_quantities(window, tmp_path, monkeypatch):
    host, pane, source = open_ready(window, tmp_path)
    monkeypatch.setattr(host, "profile_directory", tmp_path / "profiles")
    profile = {"schema_version": "1.0", "printer_profile": "Reusable", "media_maps": {}, "rules": []}
    host.apply_profile(profile, save_name="Reusable")
    target = host.profile_directory / "Reusable.json"
    wait_for(lambda: target.exists() and not host.exports)
    assert json.loads(target.read_text())["schema_version"] == "1.0"
    assert pane.profile_name == "Reusable"
    assert "Unknown" in pane.summary.text()
    assert source.read_bytes() == synthetic()


def test_close_during_background_export_waits_for_cleanup(window, tmp_path):
    host, pane, _ = open_ready(window, tmp_path)
    target = tmp_path / "report.csv"
    host.export_report("csv", target=target)
    host.close_tab(host.tabs.indexOf(pane))
    wait_for(lambda: not host.supervisor.sessions and not host.exports)
    assert not list(tmp_path.glob(".afp-publish-*"))
