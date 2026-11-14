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
