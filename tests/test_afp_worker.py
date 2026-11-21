"""Exercise the real AFP facade through a fresh, non-Qt child process."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from afp.artifacts import read_artifact
from afp.contracts import FrameDecoder, encode, envelope
from afp.snapshot import Snapshot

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
        assert preview["fidelity"] == "preview_not_production_validated"
        assert read_artifact(snapshot.directory, preview["artifact"], snapshot.sha256).startswith(b"\x89PNG")
        assert completed[3]["payload"]["mailpieces"]["value"] is None
        assert read_artifact(snapshot.directory, completed[4]["payload"]["artifact"], snapshot.sha256)
        assert source.read_bytes() == synthetic()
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
                [("open", {}), ("profile", {"profile": profile, "save": True}), ("close", {})]]
    try:
        result = launch(snapshot, requests)
        frames = FrameDecoder().feed(result.stdout)
        answer = next(frame for frame in frames if frame["operation"] == "profile" and frame["kind"] == "result")
        assert answer["payload"]["profile_name"] == "Native test"
        data = read_artifact(snapshot.directory, answer["payload"]["profile_artifact"], snapshot.sha256)
        assert json.loads(data)["printer_profile"] == "Native test"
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
