"""AFP reports cannot replace any source that is open in the workspace."""
from tests import test_afp_reports_ui as shared
from tests.test_afp_reports_ui import open_ready
from tests.test_afp_supervisor import wait_for

app = shared.app
window = shared.window
pytestmark = shared.pytestmark


def test_export_explains_protected_hardlink_and_allows_retry(window, tmp_path):
    host, pane, source = open_ready(window, tmp_path)
    original = source.read_bytes()
    alias = tmp_path / "protected.csv"
    alias.hardlink_to(source)

    host.export_report("csv", target=alias, overwrite=True)
    wait_for(lambda: pane.report_target is None and not host.exports and not pane.pending)
    assert source.read_bytes() == original
    assert alias.samefile(source)
    status = pane.status.text().lower()
    assert "open afp source" in status
    assert "different filename" in status
    assert str(tmp_path).lower() not in status

    output = tmp_path / "safe.csv"
    host.export_report("csv", target=output)
    wait_for(lambda: output.is_file() and not host.exports)
    assert output.stat().st_size > 0
    assert source.read_bytes() == original
