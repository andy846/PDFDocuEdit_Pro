import json
import os
import subprocess

import pymupdf
import pytest
from PyQt6.QtWidgets import QFileDialog

from tests.composition import test_workspace_modes as shared
from tests.test_afp_supervisor import wait_for
from tests.test_afp_worker import PYTHON

app = shared.app
window = shared.window


def source_afp(path, *, second_mode=2, second_selector=4, width=210, height=297, count=4, font_error=False,
               medium_orientation=None, first_mode=2):
    # Generate MO:DCA with the engine's existing synthetic fixture builders.
    root = PYTHON.parents[2]
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(str(root / p) for p in ("backend", "backend/vendor/readafp/src")))
    script = """
from pathlib import Path
from sys import argv
from afpstudio.testing import synthetic as sf

width, height = float(argv[4]), float(argv[5])
orientation = int(width > height) if argv[8] == 'None' else int(argv[8])

def medium(name, mode, selector):
    groups = [(1, 1, 1), (1, 1, 2)] if mode in (2, 3) else [(1, 1, 1)]
    return (sf.bmm(name) + sf.mdd(width, height, orientation=orientation) + sf.mcc(groups)
            + b''.join(sf.mmc(group[2], mode, source_selector=selector) for group in groups)
            + sf.structured_field(0xD3ACAF, b'\\0' * 6) + sf.emm(name))

if argv[7] == 'True':
    content = sf.ptx_text([('Testing missing font', 120)], font_local_id=77)
else:
    # Blue PTOCA rule, inset 120 units, with a 90-unit span and 12-unit thickness.
    content = sf.structured_field(0xD3EE9B, bytes.fromhex('2bd3 04c70078 04d30078 04750001 06e4005a000c'))
page = sf.bpg() + sf.pgd(width, height) + content + sf.epg()
Path(argv[1]).write_bytes(
    sf.bdt() + sf.bfm() + medium('BLUE', int(argv[9]), 3) + medium('WHITE', int(argv[2]), int(argv[3])) + sf.efm()
    + sf.imm('BLUE') + page + sf.imm('WHITE') + page * (int(argv[6]) - 1) + sf.edt())
"""
    arguments = (path, second_mode, second_selector, width, height, count, font_error, medium_orientation, first_mode)
    subprocess.run([str(PYTHON), "-c", script, *map(str, arguments)], check=True, env=env, capture_output=True)


def reference_profile(tmp_path, **overrides):
    target = tmp_path / "press.json"
    profile = {
        "schema": 1, "family": "i300", "controller_version": "Synthetic controller",
        "catalog_revision": "Synthetic catalog", "rendering": "300dpi-lossless-rgb",
        "stocks": [
            {"form_def": "FORM01", "medium_map": name, "call_tray": selector, "tray": tray,
             "catalog_id": name, "width_mm": 210, "height_mm": 297, "weight_gsm": 80}
            for name, selector, tray in (("BLUE", 3, "Tray 1"), ("WHITE", 4, "Tray 2"))
        ],
    }
    target.write_text(json.dumps({**profile, **overrides}), encoding="utf-8")
    return target


def test_pdf_batch_lists_source_files_before_conversion(window, tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    for name in ("a.afp", "B.AFP", "notes.txt"):
        (first / name).touch()
    (first / "directory.afp").mkdir()
    (second / "c.afp").touch()
    controller = window._mode_controller
    controller.request_mode("afp")
    controller.afp_host.actions["batch_pdf"].trigger()
    dialog = controller.afp_host.batch_pdf_dialog

    dialog.folder.setText(str(first))
    wait_for(lambda: dialog.files.rowCount() == 2)
    assert [row["filename"] for row in dialog.files.rows] == ["a.afp", "B.AFP"]
    assert "2 AFP files" in dialog.source_status.text()
    assert not dialog.job.busy

    dialog.folder.setText(str(second))
    wait_for(lambda: dialog.files.rowCount() == 1)
    assert dialog.files.rows[0]["filename"] == "c.afp"
    assert "1 AFP file" in dialog.source_status.text()
    dialog.folder.clear()
    assert dialog.files.rowCount() == 0


def test_pdf_batch_keeps_rows_and_updates_each_file_during_conversion(window, tmp_path, monkeypatch):
    folder = tmp_path / "inputs"
    out = tmp_path / "out"
    folder.mkdir()
    out.mkdir()
    for name in ("a.afp", "b.afp", "c.afp"):
        (folder / name).touch()
    controller = window._mode_controller
    controller.request_mode("afp")
    controller.afp_host.actions["batch_pdf"].trigger()
    dialog = controller.afp_host.batch_pdf_dialog
    dialog.output_mode.setCurrentIndex(dialog.output_mode.findData("pdf"))
    dialog.folder.setText(str(folder))
    dialog.output_folder.setText(str(out))
    wait_for(lambda: dialog.files.rowCount() == 3)
    dialog.results.selectRow(1)
    # Hold each file at the normal dispatch boundary to observe the running UI.
    monkeypatch.setattr(dialog.job, "_before_file", lambda _: False)

    def statuses():
        return [row["status"] for row in dialog.files.rows]

    dialog.start_button.click()
    try:
        assert statuses() == ["Queued", "Queued", "Queued"]
        wait_for(lambda: len(dialog.job._active) == 2)
        assert statuses() == ["Converting", "Converting", "Queued"]
        assert dialog.results.currentIndex().row() == 1
        second = dialog.job._active[1]
        dialog.job._worker_progress(second, .5, "Rendering PDF · 14 / 26 source pages")
        assert dialog.detail.text() == "Rendering PDF · 14 / 26 source pages"
        assert "0 / 3 files finished" in dialog.status.text()
        dialog.job._record(second, {"status": "PDF exported", "pages": 26, "note": str(out / "b.pdf")})
        assert dialog.detail.text() == str(out / "b.pdf")
        wait_for(lambda: 2 in dialog.job._active)
        assert statuses() == ["Converting", "PDF exported", "Converting"]
    finally:
        dialog.job.cancel()
        wait_for(lambda: not dialog.job.busy)
    assert statuses() == ["Cancelled", "PDF exported", "Cancelled"]
    assert dialog.files.rows[1]["pages"] == 26
    assert "2 cancelled" in dialog.status.text()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_batch_pdf_exports_matching_page_plan_and_jdf(window, tmp_path, monkeypatch):
    from xml.etree import ElementTree

    from afp.batch_pdf import load_profile

    folder = tmp_path / "in"
    folder.mkdir()
    source = folder / "02-valid.AFP"
    source_afp(source)
    source_afp(folder / "03-mixed.afp", second_mode=1)
    (folder / "01-bad.afp").write_bytes(b"invalid")
    (folder / "04-collision.afp").write_bytes(b"preserve destination")
    source_afp(folder / "05-simplex.afp", first_mode=1, second_mode=1)
    output = tmp_path / "out"
    output.mkdir()
    (output / "04-collision").mkdir()
    original = source.read_bytes()
    profile = reference_profile(tmp_path)
    fingerprint = load_profile(profile)
    evidence = {"profile_sha256": fingerprint.sha256, "converter": fingerprint.converter,
                "proof_reference": "Synthetic simplex proof", "mode": "simplex",
                "binding_edge": None, "stock_ids": ["stock_1", "stock_2"]}
    profile = reference_profile(tmp_path, qualification=evidence)

    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    monkeypatch.setattr(host.supervisor, "directory", tmp_path / "sessions")
    action = host.actions.get("batch_pdf")
    assert action is not None and action.isEnabled()
    assert action in host.batch_menu.actions()
    action.trigger()
    dialog = host.batch_pdf_dialog
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *args: str(output))
    dialog.folder.setText(str(folder))
    dialog.output_button.click()
    assert dialog.output_folder.text() == str(output)
    dialog.start_button.click()
    assert not dialog.job.busy and "required" in dialog.status.text().casefold()
    dialog.profile_path.setText(str(profile))
    dialog.start_button.click()
    wait_for(lambda: not dialog.job.busy, timeout=120)

    package = output / "02-valid"
    assert [(row["filename"], row["status"]) for row in dialog.job.rows] == [
        ("01-bad.afp", "Failed"), ("02-valid.AFP", "Proof pending"),
        ("03-mixed.afp", "Blocked"), ("04-collision.afp", "Skipped"), ("05-simplex.afp", "Profile qualified"),
    ], dialog.job.rows
    manifest = json.loads((package / "job.json").read_text(encoding="utf-8"))
    assert manifest["device_validation"] == "pending"
    assert (manifest["source_pages"], manifest["pdf_pages"], manifest["sheets"]) == (4, 6, 3)
    assert manifest["stock_sheets"] == {"stock_1": 1, "stock_2": 2}
    with pymupdf.open(package / "02-valid.pdf") as pdf:
        assert len(pdf) == 6 and not pdf.is_repaired
        assert [len(page.get_images()) for page in pdf] == [1, 0, 1, 1, 1, 0]
        assert all(page.rect.height == pytest.approx(297 * 72 / 25.4, abs=.4) for page in pdf)
        assert min(pdf[0].get_pixmap().samples) < 255
        assert set(pdf[1].get_pixmap().samples) == {255}
    rows = (package / "media-plan.csv").read_text(encoding="utf-8-sig")
    assert "AFP medium map eject" in rows and "AFP end of document" in rows
    ticket = ElementTree.parse(package / "default_ticket.jdf")
    layout = ticket.find(".//{*}LayoutPreparationParams")
    assert layout.attrib["BindingEdge"] == "Left"
    assert [p.attrib["RunIndex"] for p in ticket.findall(".//{*}DigitalPrintingParams") if p.find("{*}MediaRef") is not None] == [
        "0 ~ 1", "2 ~ 5",
    ]
    simplex = ElementTree.parse(output / "05-simplex/default_ticket.jdf").find(".//{*}LayoutPreparationParams")
    assert simplex.get("Sides") == "OneSidedFront"
    assert simplex.get("BindingEdge") is None
    assert source.read_bytes() == original
    assert not list(output.glob(".afp-publish-*"))
    assert host.tabs.count() == 0
    dialog.close()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_pdf_only_exports_source_pages_without_a_press_profile(window, tmp_path, monkeypatch):
    folder = tmp_path / "in"
    folder.mkdir()
    output = tmp_path / "out"
    output.mkdir()
    source = folder / "Mixed trays.afp"
    source_afp(source, second_mode=1, second_selector=5, width=25.4, height=38.1)
    sibling = folder / "Already exported.afp"
    sibling.write_bytes(source.read_bytes())
    existing = output / "Already exported.pdf"
    existing.write_bytes(b"keep this")
    controller = window._mode_controller
    controller.request_mode("afp")
    host = controller.afp_host
    monkeypatch.setattr(host.supervisor, "directory", tmp_path / "sessions")
    host.actions["batch_pdf"].trigger()
    dialog = host.batch_pdf_dialog
    dialog.output_mode.setCurrentIndex(dialog.output_mode.findData("pdf"))
    dialog.folder.setText(str(folder))
    dialog.output_folder.setText(str(output))
    assert not dialog.profile_button.isEnabled()
    assert not dialog.profile_path.text()
    rendered_rows = []

    def during_render(_done, _total, message):
        if message.startswith("Rendering PDF"):
            rendered_rows.append([row["status"] for row in dialog.files.rows])

    dialog.job.progress.connect(during_render)
    dialog.start_button.click()
    wait_for(lambda: not dialog.job.busy, timeout=40)
    assert rendered_rows and all(rows == ["Skipped", "Converting"] for rows in rendered_rows)
    assert [(row["filename"], row["status"]) for row in dialog.job.rows] == [
        ("Already exported.afp", "Skipped"), ("Mixed trays.afp", "PDF exported"),
    ], dialog.job.rows
    assert dialog.files.rows == dialog.job.rows
    assert {path.name for path in output.iterdir()} == {"Already exported.pdf", "Mixed trays.pdf"}
    assert existing.read_bytes() == b"keep this"
    with pymupdf.open(output / "Mixed trays.pdf") as pdf:
        assert pdf.page_count == 4 and not pdf.is_repaired
        assert pdf.metadata["subject"] == "AFP logical pages in source order"
        assert all(len(page.get_images()) == 1 and min(page.get_pixmap().samples) < 255 for page in pdf)
    assert not list(host.supervisor.directory.iterdir())
    dialog.close()


def test_profile_uses_bound_qualification_and_rejects_unverified_quality(tmp_path):
    from afp.batch_pdf import load_profile

    profile_path = reference_profile(tmp_path, rendering="pure-black")
    with pytest.raises(ValueError, match="300 DPI"):
        load_profile(profile_path)
    profile_path = reference_profile(tmp_path)
    profile = load_profile(profile_path)
    assert not profile.proof_for("simplex", None, {"stock_1"})
    evidence = {"profile_sha256": profile.sha256, "converter": profile.converter, "proof_reference": "Local proof #12",
                "mode": "simplex", "binding_edge": None, "stock_ids": ["stock_1"]}
    approved = load_profile(reference_profile(tmp_path, qualification=evidence))
    assert approved.proof_for("simplex", None, {"stock_1"}) == "Local proof #12"
    assert not approved.proof_for("duplex-long-edge", "Left", {"stock_1"})
    assert not approved.proof_for("simplex", None, {"stock_1", "stock_2"})
    changed = load_profile(reference_profile(tmp_path, catalog_revision="Changed", qualification=evidence))
    assert not changed.proof_for("simplex", None, {"stock_1"})


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
@pytest.mark.parametrize(("font_error", "limit", "expected"), [
    (True, 1_000_000, "production_render_issue"), (False, 512, "production_size_limit"),
])
def test_render_failures_leave_no_partial_pdf(tmp_path, font_error, limit, expected):
    from afp.contracts import FrameDecoder, envelope
    from afp.snapshot import Snapshot
    from tests.test_afp_worker import launch

    source = tmp_path / "source.afp"
    source_afp(source, font_error=font_error, width=25.4, height=38.1)
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    try:
        requests = [envelope(snapshot.session_id, 0, snapshot.sha256, op, payload) for op, payload in
                    (("open", {}), ("batch_pdf_plan", {}), ("batch_pdf_render", {"max_bytes": limit}))]
        process = launch(snapshot, requests)
        messages = FrameDecoder().feed(process.stdout)
        assert messages[-1]["payload"].get("code") == expected, messages
        assert not list(snapshot.directory.glob("*.pdf"))
        assert not list(snapshot.directory.glob("*.part"))
    finally:
        snapshot.cleanup()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
@pytest.mark.parametrize(("operation", "options", "finding"), [
    ("batch_pdf_render", {"pdf_only": True}, "4 page(s) with font or text findings: 1–4"),
    ("print_pdf_render", {"pages": [2]}, "Page 3:"),
])
def test_worker_reports_unrenderable_font_pages_and_leaves_no_partial_pdf(tmp_path, operation, options, finding):
    from afp.contracts import FrameDecoder, envelope
    from afp.snapshot import Snapshot
    from tests.test_afp_worker import launch

    source = tmp_path / "source.afp"
    source_afp(source, font_error=True, width=25.4, height=38.1, count=4)
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    try:
        requests = [
            envelope(snapshot.session_id, 0, snapshot.sha256, command, payload)
            for command, payload in (("open", {}), (operation, {"max_bytes": 1_000_000, **options}))
        ]
        result = FrameDecoder().feed(launch(snapshot, requests).stdout)[-1]["payload"]
        assert result["code"] == "production_render_issue"
        assert finding in result["message"]
        assert not list(snapshot.directory.glob("*.pdf"))
        assert not list(snapshot.directory.glob("*.part"))
    finally:
        snapshot.cleanup()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_reverse_medium_orientation_is_blocked_before_render(tmp_path):
    from afp.contracts import FrameDecoder, envelope
    from afp.snapshot import Snapshot
    from tests.test_afp_worker import launch

    source = tmp_path / "reverse.afp"
    source_afp(source, medium_orientation=2)
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    try:
        requests = [envelope(snapshot.session_id, 0, snapshot.sha256, operation, {})
                    for operation in ("open", "batch_pdf_plan")]
        messages = FrameDecoder().feed(launch(snapshot, requests).stdout)
        assert messages[-1]["payload"].get("code") == "production_layout", messages[-1]
        assert "orientation" in messages[-1]["payload"]["message"]
    finally:
        snapshot.cleanup()


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
@pytest.mark.parametrize(("interrupt", "pdf_only"), [
    ("cancel", False), ("source_changed", False), ("storage", False), ("collision", False),
    ("cancel", True), ("source_changed", True), ("collision", True),
])
def test_batch_pdf_never_publishes_an_interrupted_package(window, tmp_path, monkeypatch, interrupt, pdf_only):
    from collections import namedtuple

    from afp.batch_pdf_job import BatchPdf
    from afp.supervisor import Supervisor

    folder = tmp_path / "in"
    out = tmp_path / "out"
    folder.mkdir()
    out.mkdir()
    source = folder / "valid.afp"
    source_afp(source)
    original = source.read_bytes()
    profile = reference_profile(tmp_path)
    supervisor = Supervisor(tmp_path / "sessions", window)
    job = BatchPdf(supervisor, window)

    def advance(_done, _total, label):
        if not label.startswith("Checking PDF ·" if pdf_only else "Checking PDF and JDF ·"):
            return
        if interrupt == "cancel":
            job.cancel()
        elif interrupt == "source_changed":
            source.write_bytes(original + b"\0")
        elif interrupt == "storage":
            usage = namedtuple("Usage", "free")
            monkeypatch.setattr("afp.batch_pdf.shutil.disk_usage", lambda _: usage(1))
        elif pdf_only:
            (out / "valid.pdf").write_bytes(b"existing output")
        else:
            (out / "valid").mkdir()
            (out / "valid/keep.txt").write_bytes(b"existing output")

    job.progress.connect(advance)
    job.start(folder, out, {"input_format": "auto"}, None if pdf_only else profile)
    wait_for(lambda: not job.busy, timeout=40)
    status = {"cancel": "Cancelled", "source_changed": "Failed", "storage": "Failed", "collision": "Skipped"}
    assert [row["status"] for row in job.rows] == [status[interrupt]], job.rows
    if interrupt == "collision" and pdf_only:
        assert list(out.iterdir()) == [out / "valid.pdf"]
        assert (out / "valid.pdf").read_bytes() == b"existing output"
    elif interrupt == "collision":
        assert list((out / "valid").iterdir()) == [out / "valid/keep.txt"]
        assert (out / "valid/keep.txt").read_bytes() == b"existing output"
    else:
        assert not list(out.iterdir())
    assert not list(supervisor.directory.iterdir())


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
@pytest.mark.parametrize("cancel", [False, True])
def test_pdf_only_parallel_results_and_cancellation(window, tmp_path, monkeypatch, cancel):
    from threading import Event

    import afp.batch_pdf_job as batch
    from afp.supervisor import Supervisor

    folder = tmp_path / "in"
    out = tmp_path / "out"
    folder.mkdir()
    out.mkdir()
    source_afp(folder / "a.afp", width=25.4, height=38.1, count=2)
    for name in ("b.afp", "c.afp"):
        (folder / name).write_bytes((folder / "a.afp").read_bytes())
    supervisor = Supervisor(tmp_path / "sessions", window)
    job = batch.BatchPdf(supervisor, window)
    first_is_publishing = Event()
    release_first = Event()
    published = batch.publish_standalone_pdf
    completion_order = []

    def publish(target, *args):
        if target.name == "a.pdf":
            first_is_publishing.set()
            if not release_first.wait(25):
                raise RuntimeError("The second file did not complete in parallel.")
        elif target.name == "b.pdf" and not first_is_publishing.wait(15):
            raise RuntimeError("The first file did not start publication.")
        return published(target, *args)

    def completed(_index, row):
        completion_order.append(row["filename"])
        if row["filename"] == "b.afp" and cancel:
            job.cancel()

    monkeypatch.setattr(batch, "publish_standalone_pdf", publish)
    job.row_added.connect(completed)
    job.start(folder, out, {"input_format": "auto"})
    try:
        wait_for(first_is_publishing.is_set, timeout=15)
        wait_for(lambda: "b.afp" in completion_order, timeout=10)
        assert completion_order[0] == "b.afp"
        assert (out / "b.pdf").is_file() and not (out / "a.pdf").exists()
    finally:
        release_first.set()
        wait_for(lambda: not job.busy, timeout=30)

    assert not supervisor.sessions
    assert not list(supervisor.directory.iterdir())
    if cancel:
        assert [(row["filename"], row["status"]) for row in job.rows] == [
            ("a.afp", "Cancelled"), ("b.afp", "PDF exported"),
        ]
        assert job.unstarted_cancelled == 1
        assert {path.name for path in out.iterdir()} == {"b.pdf"}
    else:
        assert [row["filename"] for row in job.rows] == ["a.afp", "b.afp", "c.afp"]
        assert {path.name for path in out.iterdir()} == {"a.pdf", "b.pdf", "c.pdf"}
        assert len({path.read_bytes() for path in out.glob("*.pdf")}) == 1
    for path in out.glob("*.pdf"):
        with pymupdf.open(path) as pdf:
            assert pdf.page_count == 2 and not pdf.is_repaired


@pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")
def test_explicit_reserved_duplex_control_is_blocked(tmp_path):
    from afp.contracts import FrameDecoder, envelope
    from afp.snapshot import Snapshot
    from tests.test_afp_worker import launch

    source = tmp_path / "reserved.afp"
    source_afp(source, first_mode=0, second_mode=0)
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    try:
        requests = [envelope(snapshot.session_id, 0, snapshot.sha256, operation, {})
                    for operation in ("open", "batch_pdf_plan")]
        messages = FrameDecoder().feed(launch(snapshot, requests).stdout)
        assert messages[-1]["payload"] == {
            "code": "production_layout", "message": "Page 1: Whole-file single-sided or one duplex mode is required, with one copy.",
        }
    finally:
        snapshot.cleanup()
