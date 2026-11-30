"""AFP control messages and owned files never become PDF sessions."""
import hashlib
import json
from pathlib import Path

import pytest

from afp.artifacts import artifact, read_artifact
from afp.contracts import MAX_FRAME, FrameDecoder, ProtocolError, envelope, validate
from afp.snapshot import Snapshot, local_file, source_path


def test_protocol_incremental_and_identity():
    value = envelope("s" * 32, 2, "a" * 64, "open", {"input_format": "standard"})
    wire = json.dumps(value).encode() + b"\n"
    decoder = FrameDecoder()
    assert decoder.feed(wire[:7]) == []
    assert decoder.feed(wire[7:]) == [value]
    assert validate(value, session_id="s" * 32, generation=2, source_sha256="a" * 64) == value
    with pytest.raises(ProtocolError):
        validate(value, session_id="other", generation=2, source_sha256="a" * 64)


@pytest.mark.parametrize("key,value", [("version", 2), ("generation", True),
                                      ("source_sha256", "bad"), ("request_id", "../x"),
                                      ("operation", "send_to_pdf")])
def test_protocol_rejects_unknown_or_invalid(key, value):
    frame = envelope("s" * 32, 0, "a" * 64, "fields", {})
    frame[key] = value
    with pytest.raises(ProtocolError):
        validate(frame)


@pytest.mark.parametrize("wire", [b"x" * (MAX_FRAME + 1), b"{}\n", b"\xff\n", b"NaN\n"],
                         ids=["oversize", "missing_fields", "bad_utf8", "nonfinite"])
def test_protocol_rejects_bad_frames(wire):
    with pytest.raises(ProtocolError):
        FrameDecoder().feed(wire)


def test_snapshot_copy_hash_and_owned_cleanup(tmp_path):
    source = tmp_path / "source.afp"
    source.write_bytes(b"known synthetic AFP")
    scratch = tmp_path / "sessions"
    scratch.mkdir()
    snapshot = Snapshot.create(source, scratch)
    directory = snapshot.directory
    assert snapshot.sha256 == hashlib.sha256(source.read_bytes()).hexdigest()
    assert snapshot.path != source
    assert snapshot.path.read_bytes() == source.read_bytes()
    assert snapshot.original_path == source.resolve()
    snapshot.cleanup()
    snapshot.cleanup()
    assert not directory.exists()
    assert source.read_bytes() == b"known synthetic AFP"


def test_snapshot_cancellation_cleans_partial(tmp_path):
    source = tmp_path / "source.afp"
    source.write_bytes(b"synthetic")
    scratch = tmp_path / "sessions"
    scratch.mkdir()
    def cancel():
        raise InterruptedError("cancel")
    with pytest.raises(InterruptedError):
        Snapshot.create(source, scratch, check_cancelled=cancel)
    assert list(scratch.iterdir()) == []


def test_snapshot_cleanup_refuses_foreign_directory(tmp_path):
    source = tmp_path / "source.afp"
    source.write_bytes(b"synthetic")
    snapshot = Snapshot.create(source, tmp_path)
    (snapshot.directory / "owner.json").write_text('{}')
    with pytest.raises(ValueError):
        snapshot.cleanup()
    assert snapshot.path.exists()


def test_cleanup_failure_retains_owner_marker_for_retry(tmp_path, monkeypatch):
    source = tmp_path / "source.afp"
    source.write_bytes(b"synthetic")
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    unlink = Path.unlink

    def locked(path, *args, **kwargs):
        if path == snapshot.path:
            raise PermissionError("Snapshot still in use")
        return unlink(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", locked)
        with pytest.raises(PermissionError):
            snapshot.cleanup()
    assert (snapshot.directory / "owner.json").is_file()
    snapshot.cleanup()
    assert not snapshot.directory.exists()


@pytest.mark.parametrize(("operation", "payload", "key", "suffix"), [
    ("report", {"format": "csv"}, "artifact", ".csv"),
    ("profile", {"profile": {}, "save": True}, "profile_artifact", ".json"),
])
def test_export_reply_cannot_claim_other_requests_artifact(operation, payload, key, suffix):
    from afp.artifacts import check_export_reply

    digest = "a" * 64
    request = envelope("session", 0, digest, operation, payload)
    other = {"path": "f" * 32 + suffix, "source_sha256": digest}
    with pytest.raises(ValueError, match="does not belong"):
        check_export_reply(request, {key: other})
    check_export_reply(request, {key: {**other, "path": request["request_id"] + suffix}})


def test_local_paths_reject_unc_and_links(tmp_path):
    with pytest.raises(ValueError):
        local_file(Path(r"\\server\share\sample.afp"))
    source = tmp_path / "source.afp"
    source.write_bytes(b"synthetic")
    try:
        (tmp_path / "link.afp").symlink_to(source)
    except OSError:
        pytest.skip("Windows symlink privilege unavailable")
    with pytest.raises(ValueError):
        local_file(tmp_path / "link.afp")


@pytest.mark.parametrize("path", [r"\\?\UNC\server\share\source.afp", r"\\.\pipe\source.afp",
                                  r"\\server\pipe\source.afp", r"\\server\IPC$\source.afp"])
def test_afp_source_rejects_non_file_network_namespaces(path):
    with pytest.raises(ValueError, match="absolute AFP file path or a Windows file share"):
        source_path(path)


def test_artifact_integrity_and_association(tmp_path):
    target = tmp_path / "page.png"
    target.write_bytes(b"test artifact")
    ref = artifact(tmp_path, target, "image/png", "a" * 64)
    assert read_artifact(tmp_path, ref, "a" * 64) == b"test artifact"
    with pytest.raises(ValueError):
        read_artifact(tmp_path, ref, "b" * 64)
    target.write_bytes(b"changed")
    with pytest.raises(ValueError):
        read_artifact(tmp_path, ref, "a" * 64)


@pytest.mark.parametrize("relative", ["../other", "C:/outside", "sub/../../other", "\\\\server\\share", "page.png:stream"])
def test_artifact_paths_cannot_escape(tmp_path, relative):
    ref = {"path": relative, "bytes": 0, "sha256": "a" * 64,
           "media_type": "image/png", "source_sha256": "b" * 64}
    with pytest.raises(ValueError):
        read_artifact(tmp_path, ref, "b" * 64)
