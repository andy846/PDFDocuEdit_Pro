"""Exercise the real AFP facade through a fresh, non-Qt child process."""
import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from afp.artifacts import read_artifact
from afp.contracts import FrameDecoder, encode, envelope
from afp.snapshot import Snapshot
from afp.worker_entry import Context

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT.parent / "AFP-Production-Studio"
PYTHON = ENGINE / ".venv-dev/Scripts/python.exe"


def synthetic(*, outside_text=None):
    # BPG + PGD (A4 in 1440 units/inch) + EPG, no customer text.
    def sf(identifier, payload=b""):
        return b"\x5a" + (8 + len(payload)).to_bytes(2, "big") + bytes.fromhex(identifier) + b"\0\0\0" + payload
    pgd = b"\0\0" + (14400).to_bytes(2, "big") * 2 + (11906).to_bytes(3, "big") + (16838).to_bytes(3, "big") + b"\0\0\0"
    page = sf("d3a8af", b"PAGE0001") + sf("d3a6af", pgd) + sf("d3a9af", b"PAGE0001")
    text = sf("d3ee9b", b"\x2b\xd3\x05\xda" + "AFP".encode("cp500"))
    if outside_text == "overlay":
        return sf("d3a8df", "OVERLAY ".encode("cp500")) + text + sf("d3a9df") + page
    if outside_text == "loose":
        return page + text
    return page


def launch(snapshot, requests):
    if not PYTHON.exists():
        pytest.skip("Independent D-drive AFP development runtime is unavailable")
    environment = {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT), str(ENGINE / "backend"),
                   str(ENGINE / "backend/vendor/readafp/src")]), "PYTHONIOENCODING": "utf-8"}
    return subprocess.run([str(PYTHON), "-m", "afp.worker_entry", str(snapshot.directory),
                           snapshot.session_id, snapshot.sha256], input=b"".join(map(encode, requests)),
                          capture_output=True, env=environment, cwd=ROOT, timeout=25)


def mixed_media_source(path):
    if not PYTHON.exists():
        pytest.skip("Independent D-drive AFP development runtime is unavailable")
    script = """
import sys
from pathlib import Path
from afpstudio.testing import synthetic as sf

maps = [sf.MediumMapSpec('WHITE', duplex=sf.DUPLEX_SIMPLEX, source_selector=3),
        sf.MediumMapSpec('BLUE', duplex=sf.DUPLEX_LONG_EDGE),
        sf.MediumMapSpec('UNKNOWN', duplex=sf.DUPLEX_SIMPLEX)]
Path(sys.argv[1]).write_bytes(sf.DocumentSpec(medium_maps=maps,
    page_invokes=['WHITE'] * 110 + ['BLUE'] * 120 + ['UNKNOWN']).build())
"""
    subprocess.run([str(PYTHON), "-c", script, str(path)], cwd=ENGINE,
                   env={**os.environ, "PYTHONPATH": str(ENGINE / "backend")}, check=True, timeout=20)
    return {"schema_version": "1.0", "printer_profile": "Test printer", "rules": [], "media_maps": {
        "WHITE": {"stock_name": "White", "tray": "Tray 1", "duplex": "simplex"},
        "BLUE": {"stock_name": "Blue", "tray": "Tray 2", "duplex": "duplex-long-edge"},
    }}


def test_page_text_search_resumes_after_200_hits_without_skipping_a_page(tmp_path):
    if not PYTHON.exists():
        pytest.skip("Independent D-drive AFP development runtime is unavailable")
    source = tmp_path / "many-search-hits.afp"
    script = """
from pathlib import Path
from sys import argv
from afpstudio.testing import synthetic as sf
lines = [(f'Reference {number:02} MATCH', 80 + number * 30) for number in range(21)]
page = sf.bpg() + sf.pgd(210, 297) + sf.ptx_text(lines) + sf.epg()
Path(argv[1]).write_bytes(sf.bdt() + page * 15 + sf.edt())
"""
    subprocess.run([str(PYTHON), "-c", script, str(source)], cwd=ENGINE,
                   env={**os.environ, "PYTHONPATH": str(ENGINE / "backend")}, check=True, timeout=20)
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    try:
        def request(operation, payload):
            return envelope(snapshot.session_id, 0, snapshot.sha256, operation, payload)

        search = {"query": "MATCH", "cursor": 0}
        first_run = launch(snapshot, [request("open", {}), request("search", search)])
        first = FrameDecoder().feed(first_run.stdout)[-1]["payload"]
        assert first["limited"] and len(first["items"]) == 200
        assert first["next_cursor"] is not None
        second_run = launch(snapshot, [request("open", {}), request("search", {**search, "cursor": first["next_cursor"]})])
        second = FrameDecoder().feed(second_run.stdout)[-1]["payload"]
        assert len(second["items"]) == 115
        assert (first["items"][-1]["page"], second["items"][0]["page"], second["items"][-1]["page"]) == (10, 10, 15)
        assert first["items"][-1]["text"] != second["items"][0]["text"]
        assert second["next_cursor"] is None
    finally:
        snapshot.cleanup()


def test_afp_resource_diagnostics_keep_declaration_source_and_unscoped_rows(tmp_path):
    def sf(identifier, payload=b""):
        return b"\x5a" + (8 + len(payload)).to_bytes(2, "big") + bytes.fromhex(identifier) + b"\0\0\0" + payload

    # Include Page Overlay uses an 8-byte name and positioning data.
    overlay = sf("d3afd8", "OVERLAY ".encode("cp500") + b"\0" * 6)
    page = synthetic()
    end = sf("d3a9af", b"PAGE0001")
    source = tmp_path / "resources.afp"
    source.write_bytes(sf("d3a8a8") + page[:-len(end)] + overlay + end + sf("d3a9a8"))
    snapshot = Snapshot.create(source, tmp_path)
    packets = [envelope(snapshot.session_id, 0, snapshot.sha256, op, payload)
               for op, payload in [("open", {}), ("resource_details", {"page": 1}), ("close", {})]]
    try:
        result = launch(snapshot, packets)
        assert result.returncode == 0, result.stderr[-1000:]
        responses = FrameDecoder().feed(result.stdout)
        rows = next(item["payload"]["items"] for item in responses if
                    item["kind"] == "result" and item["operation"] == "resource_details")
        assert any((row["page"], row["evidence"], row["offset"]) ==
                   (1, "external_unverified", source.read_bytes().index(overlay)) for row in rows)
    finally:
        snapshot.cleanup()


def test_capture_rejects_oversize_300_dpi_instead_of_reusing_preview_fallback(tmp_path):
    source = tmp_path / "wide.afp"
    width = (round(450 / 25.4 * 1440)).to_bytes(3, "big")
    source.write_bytes(synthetic().replace((11906).to_bytes(3, "big"), width, 1))
    snapshot = Snapshot.create(source, tmp_path)
    packets = [envelope(snapshot.session_id, 0, snapshot.sha256, op, payload)
               for op, payload in [("open", {}), ("render", {"page_index0": 0, "dpi": 300}),
                                    ("capture_preview", {"page_index0": 0, "dpi": 300}), ("close", {})]]
    try:
        result = launch(snapshot, packets)
        assert result.returncode == 0, result.stderr[-1000:]
        responses = FrameDecoder().feed(result.stdout)
        rendered = next(item for item in responses if item["kind"] == "result" and item["operation"] == "render")
        capture = next(item for item in responses if item["kind"] == "error" and item["operation"] == "capture_preview")
        assert rendered["payload"]["dpi"] == 240
        assert capture["payload"]["code"] == "page_too_large"
        assert not (snapshot.directory / (packets[2]["request_id"] + ".png")).exists()
    finally:
        snapshot.cleanup()


def test_native_worker_real_roundtrip_and_artifacts(tmp_path):
    source = tmp_path / "synthetic.afp"
    source.write_bytes(synthetic())
    snapshot = Snapshot.create(source, tmp_path)
    requests = [envelope(snapshot.session_id, 0, snapshot.sha256, op, payload) for op, payload in
                [("open", {}), ("fields", {"limit": 10}), ("render", {"page_index0": 0, "dpi": 72}),
                 ("statistics", {}), ("report", {"format": "csv"}), ("close", {})]]
    try:
        result = launch(snapshot, requests)
        assert result.returncode == 0, result.stderr[-2000:]
        frames = FrameDecoder().feed(result.stdout)
        completed = [frame for frame in frames if frame["kind"] == "result"]
        errors = [frame for frame in frames if frame["kind"] == "error"]
        assert not errors, errors
        assert [frame["request_id"] for frame in completed] == [request["request_id"] for request in requests]
        assert completed[0]["payload"]["page_count"] == 1
        assert completed[1]["payload"]["offset_kind"] == "source_physical_byte"
        preview = completed[2]["payload"]
        assert preview["dpi"] == 72
        assert preview["fidelity"] == "preview_not_production_validated"
        assert read_artifact(snapshot.directory, preview["artifact"], snapshot.sha256).startswith(b"\x89PNG")
        assert completed[3]["payload"]["mailpieces"]["value"] is None
        assert read_artifact(snapshot.directory, completed[4]["payload"]["artifact"], snapshot.sha256)
        assert source.read_bytes() == synthetic()
    finally:
        snapshot.cleanup()


def test_render_reports_actual_dpi_after_page_size_limit(tmp_path):
    source = tmp_path / "wide-sheet.afp"
    source.write_bytes(synthetic().replace((11906).to_bytes(3, "big"), (28800).to_bytes(3, "big")))
    snapshot = Snapshot.create(source, tmp_path)
    requests = [envelope(snapshot.session_id, 0, snapshot.sha256, op, payload) for op, payload in
                [("open", {}), ("render", {"page_index0": 0, "dpi": 300}), ("close", {})]]
    try:
        frames = FrameDecoder().feed(launch(snapshot, requests).stdout)
        assert not [frame["payload"] for frame in frames if frame["kind"] == "error"]
        preview = next(frame["payload"] for frame in frames if frame["operation"] == "render" and frame["kind"] == "result")
        assert preview["dpi"] == 240
        assert preview["width"] == 4800
    finally:
        snapshot.cleanup()


def test_preflight_keeps_original_frame_budget_when_tray_metadata_is_large(tmp_path):
    request = envelope("session", 0, "a" * 64, "preflight", {})
    output = io.BytesIO()
    context = Context(tmp_path, request, output)
    pages = [{"requested": {"previous_key": "x" * 10150, "call_tray_evidence": "é" * 4096,
                            "call_tray_selectors": list(range(256)), "call_tray_status": "conflict"}} for _ in range(100)]
    context.send("result", {"pages": pages})
    payload = FrameDecoder().feed(output.getvalue())[0]["payload"]
    assert len(payload["pages"]) == 100
    assert all(set(page["requested"]) == {"previous_key"} for page in payload["pages"])


def test_index_search_pages_fit_the_worker_frame_with_maximum_length_tags(tmp_path):
    def field(identifier, payload=b""):
        return b"\x5a" + (8 + len(payload)).to_bytes(2, "big") + bytes.fromhex(identifier) + b"\0\0\0" + payload

    source = tmp_path / "index.afp"
    name = "GROUP000".encode("cp500")
    prefix = field("d3a8a8") + field("d3a8ad", name)
    value = ("é" * 250).encode("cp500")
    tag = field("d3a090", b"\xfe\x02\x0b\x00" + value + b"\xfe\x36\x00\x00" + value)
    page = synthetic().replace(b"PAGE0001", "PAGE0001".encode("cp500"))
    source.write_bytes(prefix + tag * 120 + page + field("d3a9ad", name) + field("d3a9a8"))
    snapshot = Snapshot.create(source, tmp_path)
    operations = [("open", {}), ("search_index", {"kind": "tags"}), ("search_index", {"kind": "tags", "cursor": 100}),
                  ("index_tag_details", {"offset": len(prefix)}), ("close", {})]
    requests = [envelope(snapshot.session_id, 0, snapshot.sha256, operation, payload) for operation, payload in operations]
    try:
        frames = FrameDecoder().feed(launch(snapshot, requests).stdout)
        assert not [frame for frame in frames if frame["kind"] == "error"]
        results = [frame["payload"] for frame in frames if frame["kind"] == "result"]
        assert len(results[1]["items"]) == results[1]["next_cursor"] == 100
        assert len(results[2]["items"]) == 20 and results[2]["next_cursor"] is None
        assert results[1]["items"][0]["value"] == "é" * 250, results[1]["items"][0]["status"]
        assert bytes.fromhex(results[3]["items"][1]["raw_hex"]) == b"\0\0" + value
    finally:
        snapshot.cleanup()


def test_worker_rejects_source_identity_and_out_of_band_cancel(tmp_path):
    source = tmp_path / "synthetic.afp"
    source.write_bytes(synthetic())
    snapshot = Snapshot.create(source, tmp_path)
    request = envelope(snapshot.session_id, 0, snapshot.sha256, "open", {})
    (snapshot.directory / (request["request_id"] + ".cancel")).write_bytes(b"cancel")
    try:
        result = launch(snapshot, [request])
        frames = FrameDecoder().feed(result.stdout)
        assert frames[-1]["kind"] == "error"
        assert frames[-1]["payload"]["code"] == "cancelled"
        request["source_sha256"] = hashlib.sha256(b"other").hexdigest()
        result = launch(snapshot, [request])
        assert result.returncode != 0
        assert b"page_count" not in result.stdout
    finally:
        snapshot.cleanup()


def test_private_frozen_admission_fails_closed(monkeypatch):
    from afp.worker_entry import require_access
    from auth import config
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(config, "configuration", lambda: None)
    with pytest.raises(SystemExit):
        require_access()


def test_worker_bootstrap_import_is_lightweight():
    script = "import sys; import afp.worker_entry; print(sorted(set(sys.modules) & {'afpstudio', 'flask', 'fitz', 'PyQt6', 'webview'}))"
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, cwd=ROOT, timeout=10)
    assert result.returncode == 0
    assert json.loads(result.stdout.decode().replace("'", '"')) == []


def test_profile_uses_existing_schema_and_store(tmp_path):
    source = tmp_path / "synthetic.afp"
    source.write_bytes(synthetic())
    snapshot = Snapshot.create(source, tmp_path)
    profile = {"schema_version": "1.0", "printer_profile": "Native test", "media_maps": {}, "rules": []}
    requests = [envelope(snapshot.session_id, 0, snapshot.sha256, op, payload) for op, payload in
                [("open", {}), ("profile", {"profile": profile, "save": True}), ("preflight", {}),
                 ("profile", {"profile": profile}), ("preflight", {}), ("close", {})]]
    try:
        result = launch(snapshot, requests)
        frames = FrameDecoder().feed(result.stdout)
        answer = next(frame for frame in frames if frame["operation"] == "profile" and frame["kind"] == "result")
        assert answer["payload"]["profile_name"] == "Native test"
        data = read_artifact(snapshot.directory, answer["payload"]["profile_artifact"], snapshot.sha256)
        assert json.loads(data)["printer_profile"] == "Native test"
        assert [frame["payload"]["profile_name"] for frame in frames
                if frame["operation"] == "preflight" and frame["kind"] == "result"] == [None, "Native test"]
    finally:
        snapshot.cleanup()


def test_reports_keep_logical_original_identity(tmp_path):
    for name in ("Original A.afp", "Original B.afp"):
        source = tmp_path / name
        source.write_bytes(synthetic())
        snapshot = Snapshot.create(source, tmp_path)
        try:
            requests = [envelope(snapshot.session_id, 0, snapshot.sha256, op, payload) for op, payload in
                        [("open", {"original_path": str(source)}), ("report", {"format": "csv"}), ("close", {})]]
            result = launch(snapshot, requests)
            frames = FrameDecoder().feed(result.stdout)
            answer = next(frame for frame in frames if frame["operation"] == "report" and frame["kind"] == "result")
            text = read_artifact(snapshot.directory, answer["payload"]["artifact"], snapshot.sha256).decode("utf-8-sig")
            assert name in text
            assert str(source) in text
        finally:
            snapshot.cleanup()


def test_recheck_retains_profile_and_media_locates_a_page_beyond_first_batch(tmp_path):
    source = tmp_path / "large.afp"
    source.write_bytes(synthetic() * 230)
    snapshot = Snapshot.create(source, tmp_path)
    profile = {"schema_version": "1.0", "printer_profile": "Recheck profile", "media_maps": {}, "rules": []}
    operations = [("open", {"profile": profile}), ("recheck", {}),
                  ("media", {"anchor": 225, "filters": {"unresolved": True}}), ("close", {})]
    try:
        requests = [envelope(snapshot.session_id, 0, snapshot.sha256, op, payload) for op, payload in operations]
        result = launch(snapshot, requests)
        frames = FrameDecoder().feed(result.stdout)
        assert result.returncode == 0, result.stderr[-2000:]
        assert not [frame for frame in frames if frame["kind"] == "error"]
        answers = {frame["operation"]: frame["payload"] for frame in frames if frame["kind"] == "result"}
        assert answers["recheck"]["profile_name"] == "Recheck profile"
        assert answers["media"]["offset"] == 200
        assert answers["media"]["matched"] == 230
        assert answers["media"]["rows"][24]["page_number"] == 225
    finally:
        snapshot.cleanup()
