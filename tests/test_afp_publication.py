"""One parent guard protects originals across otherwise isolated workers."""
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from afp.publication import OutputGuard
from afp.snapshot import Snapshot


def test_report_publication_protects_other_open_source_and_hardlink(tmp_path):
    first = tmp_path / "first.afp"
    first.write_bytes(b"synthetic source")
    link = tmp_path / "report.csv"
    link.hardlink_to(first)
    snapshot = Snapshot.create(first, tmp_path)
    report = snapshot.directory / "report.csv"
    report.write_bytes(b"new report")
    guard = OutputGuard()
    guard.register("first", [first, snapshot.path])
    try:
        with pytest.raises(ValueError):
            guard.publish(report, link, overwrite=True)
        assert first.read_bytes() == b"synthetic source"
    finally:
        snapshot.cleanup()


def test_cancelled_export_discards_only_its_staged_artifact(tmp_path):
    from types import SimpleNamespace
    from uuid import uuid4

    from afp.artifacts import artifact
    from afp.reports import Export

    source = tmp_path / "source.afp"
    source.write_bytes(b"synthetic")
    snapshot = Snapshot.create(source, tmp_path)
    staged = snapshot.directory / (uuid4().hex + ".csv")
    staged.write_bytes(b"report")
    unrelated = snapshot.directory / (uuid4().hex + ".csv")
    unrelated.write_bytes(b"another report")
    target = tmp_path / "output.csv"
    pane = SimpleNamespace(session=SimpleNamespace(snapshot=snapshot))
    try:
        task = Export(pane, artifact(snapshot.directory, staged, "text/csv", snapshot.sha256), target, OutputGuard())
        task.cancel()
        task.run()
        assert not target.exists() and not staged.exists()
        assert unrelated.read_bytes() == b"another report"
        assert snapshot.path.read_bytes() == source.read_bytes()
    finally:
        snapshot.cleanup()


def test_late_source_registration_is_checked_at_publication(tmp_path):
    report, target = tmp_path / "staged.csv", tmp_path / "target.csv"
    report.write_bytes(b"report")
    target.write_bytes(b"original")
    guard = OutputGuard()
    waiting, release = threading.Event(), threading.Event()
    def check():
        if not waiting.is_set():
            waiting.set()
            assert release.wait(5)
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(guard.publish, report, target, overwrite=True, check_cancelled=check)
        assert waiting.wait(5)
        guard.register("late", [target])
        release.set()
        with pytest.raises(ValueError):
            pending.result(timeout=5)
    assert target.read_bytes() == b"original"
    assert not list(tmp_path.glob(".afp-publish-*"))


def test_atomic_report_cancel_and_explicit_overwrite(tmp_path):
    report, target = tmp_path / "staged.csv", tmp_path / "target.csv"
    report.write_bytes(b"report")
    target.write_bytes(b"keep")
    guard = OutputGuard()
    with pytest.raises(ValueError):
        guard.publish(report, target)
    def cancel():
        raise InterruptedError()
    with pytest.raises(InterruptedError):
        guard.publish(report, target, overwrite=True, check_cancelled=cancel)
    assert target.read_bytes() == b"keep"
    guard.publish(report, target, overwrite=True)
    assert target.read_bytes() == b"report"


def test_snapshot_stages_formdefs_and_checks_source_changes(tmp_path):
    source, definition = tmp_path / "source.afp", tmp_path / "formdef.afp"
    source.write_bytes(b"source")
    definition.write_bytes(b"formdef")
    snapshot = Snapshot.create(source, tmp_path, form_defs=[definition])
    try:
        assert len(snapshot.form_defs) == 1
        assert snapshot.form_defs[0].read_bytes() == b"formdef"
        snapshot.check_originals()
        definition.write_bytes(b"changed")
        with pytest.raises(ValueError):
            snapshot.check_originals()
    finally:
        snapshot.cleanup()


def test_changed_report_artifact_is_not_published(tmp_path):
    staged, target = tmp_path / "staged.csv", tmp_path / "output.csv"
    staged.write_bytes(b"changed")
    target.write_bytes(b"keep")
    with pytest.raises(ValueError):
        OutputGuard().publish(staged, target, overwrite=True, expected_sha256="0" * 64, expected_size=7)
    assert target.read_bytes() == b"keep"


def test_background_export_rejects_missing_hash_and_revoked_access(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from afp.artifacts import artifact
    from afp.reports import Export
    from auth import guard
    source = tmp_path / "source.afp"
    source.write_bytes(b"synthetic")
    snapshot = Snapshot.create(source, tmp_path)
    staged = snapshot.directory / "report.csv"
    staged.write_bytes(b"report")
    target = tmp_path / "output.csv"
    pane = SimpleNamespace(session=SimpleNamespace(snapshot=snapshot))
    reference = artifact(snapshot.directory, staged, "text/csv", snapshot.sha256)
    try:
        monkeypatch.setattr(guard, "runtime_access", None)
        task = Export(pane, {**reference, "sha256": None}, target, OutputGuard())
        task.run()
        assert not target.exists()
        monkeypatch.setattr(guard, "runtime_access", False)
        task = Export(pane, reference, target, OutputGuard())
        task.run()
        assert not target.exists()
    finally:
        snapshot.cleanup()
