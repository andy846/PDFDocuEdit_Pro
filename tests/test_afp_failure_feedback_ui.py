"""Rendering failures must stay visible after automatic preflight finishes."""
import io
import sys
from types import ModuleType

import pytest

from afp import worker_entry
from afp.contracts import FrameDecoder, encode, envelope
from tests.composition import test_workspace_modes as shared
from tests.test_afp_reports_ui import open_ready

app, window = shared.app, shared.window


@pytest.mark.parametrize("failure", ["worker", "artifact"])
def test_render_failure_survives_later_summary(window, tmp_path, failure):
    host, pane, source = open_ready(window, tmp_path)
    pane.preview.message("Rendering first preview…")
    request = {"sequence": pane._preview_sequence, "dpi": 96}
    if failure == 'worker':
        pane._received('error', {'operation': 'render', 'code': 'unknown_geometry',
                                'message': 'Page geometry is unavailable.', 'preview_request': request})
    else:
        pane._received('render', {'page_index0': 0, 'dpi': 96, 'preview_status': 'not_verified',
            'preview_request': request, 'artifact': {'path': 'missing.png',
            'bytes': 1, 'sha256': 'a' * 64, 'source_sha256': pane.session.snapshot.sha256}})
    stats = {key: {'value': None, 'basis': 'unknown'} for key in
             ('total_pages', 'estimated_sheets', 'mailpieces', 'dispatched')}
    stats.update(missing_resources=[], missing_resources_count=0)
    pane._received('statistics', stats)
    assert not pane.preview.has_image
    assert 'unavailable' in ' '.join(item.toPlainText() for item in pane.preview.scene().items()).lower()
    assert 'preview' in host.bottom_bar._status.toolTip().lower() and 'unavailable' in host.bottom_bar._status.toolTip().lower()


def test_failed_refinement_keeps_current_image_and_ignores_old_navigation_errors(window, tmp_path):
    _, pane, _ = open_ready(window, tmp_path)
    displayed = pane.preview.last_key
    request = {"sequence": pane._preview_sequence, "dpi": 300}
    error = {"operation": "render", "code": "engine_error", "message": "Rendering could not finish."}
    pane._received("error", {**error, "preview_request": {**request, "sequence": request["sequence"] - 1}})
    assert "unavailable" not in pane.fidelity.text().lower()
    pane._received("error", {**error, "preview_request": request})
    assert pane.preview.has_image and pane.preview.last_key == displayed
    assert "higher resolution unavailable" in pane.fidelity.text().lower()


def test_worker_exposes_safe_geometry_category(tmp_path, monkeypatch):
    class GeometryError(ValueError):
        code = 'unknown_geometry'
    module = ModuleType('afpstudio.services.documents')
    module.DocumentService = lambda: object()
    monkeypatch.setitem(sys.modules, 'afpstudio.services.documents', module)
    monkeypatch.setattr(worker_entry, 'require_access', lambda: None)
    def fail(*args):
        raise GeometryError('private customer text must not be exposed')
    monkeypatch.setattr(worker_entry, 'dispatch', fail)
    request = envelope('session', 0, 'a' * 64, 'open', {})
    output = io.BytesIO()
    worker_entry.run(tmp_path, 'session', 'a' * 64, io.BytesIO(encode(request)), output)
    response = FrameDecoder().feed(output.getvalue())[-1]['payload']
    assert response['code'] == 'unknown_geometry'
    assert 'private customer' not in response['message']
