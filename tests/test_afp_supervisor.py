"""Owned native workers remain separate from editor sessions and close cleanly."""
import os
import time

import pytest
from PyQt6.QtCore import QCoreApplication, QEvent

from afp.supervisor import Session, Supervisor
from tests.test_afp_worker import PYTHON, synthetic

pytestmark = pytest.mark.skipif(os.name != "nt" or not PYTHON.exists(), reason="Independent Windows AFP runtime not provisioned")


def wait_for(predicate, timeout=15):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError("AFP worker condition timed out")


def test_supervisor_real_open_render_close(qt_application, tmp_path):
    source = tmp_path / "source.afp"
    source.write_bytes(synthetic())
    supervisor = Supervisor(tmp_path / "sessions")
    assert supervisor.sessions == []
    session = supervisor.open(source)
    responses = []
    session.result.connect(lambda operation, payload: responses.append((operation, payload)))
    try:
        wait_for(lambda current=session: current.state in {"ready", "failed"})
        assert session.state == "ready", session.error
        assert session.handle["page_count"] == 1
        assert supervisor.private_bytes() > 10 * 1024**2, "Measure the actual engine, not a venv launcher"
        session.request("render", {"page_index0": 0, "dpi": 72})
        wait_for(lambda: any(op == "render" for op, _ in responses) or session.state == "failed")
        assert session.state == "ready", session.error
        assert responses[-1][1]["width"] > 0
        assert supervisor.private_bytes() < 2 * 1024**3
        directory, pid = session.snapshot.directory, session.pid
        assert pid > 0
        session.close()
        wait_for(lambda current=session: current.state == "closed")
        assert not directory.exists()
        assert supervisor.sessions == []
    finally:
        supervisor.shutdown()
        wait_for(lambda: not supervisor.sessions)
    assert source.read_bytes() == synthetic()


def test_close_during_snapshot_never_leaves_worker_or_files(qt_application, tmp_path):
    source = tmp_path / "source.afp"
    source.write_bytes(synthetic() * 1000)
    supervisor = Supervisor(tmp_path / "sessions")
    session = supervisor.open(source)
    session.close()
    wait_for(lambda: session.state == "closed")
    wait_for(lambda: not supervisor.sessions)
    assert not list((tmp_path / "sessions").glob("afp-session-*"))


def test_worker_crash_does_not_break_other_session(qt_application, tmp_path):
    source = tmp_path / "source.afp"
    source.write_bytes(synthetic())
    supervisor = Supervisor(tmp_path / "sessions")
    first, second = supervisor.open(source), supervisor.open(source)
    try:
        wait_for(lambda: first.state == second.state == "ready")
        first.process.kill()
        wait_for(lambda: first.state == "failed")
        results = []
        second.result.connect(lambda op, data: results.append(op))
        second.request("fields", {})
        wait_for(lambda: "fields" in results)
        assert second.state == "ready"
    finally:
        supervisor.shutdown()
        wait_for(lambda: not supervisor.sessions)


def test_supervisor_session_limit(qt_application, tmp_path, monkeypatch):
    supervisor = Supervisor(tmp_path / "sessions")
    monkeypatch.setattr(supervisor, "_prepare", lambda session: None)
    source = tmp_path / "source.afp"
    source.write_bytes(synthetic())
    sessions = [supervisor.open(source) for _ in range(4)]
    with pytest.raises(ValueError):
        supervisor.open(source)
    for session in sessions:
        session.close()
    assert not supervisor.sessions


def test_cancel_unresponsive_worker_closes_within_five_seconds(qt_application, tmp_path, monkeypatch):
    source = tmp_path / "source.afp"
    source.write_bytes(synthetic())
    supervisor = Supervisor(tmp_path / "sessions")
    def stalled(snapshot):
        program, _, environment = Supervisor.command(supervisor, snapshot)
        return program, ["-c", "import time; time.sleep(60)"], environment
    monkeypatch.setattr(supervisor, "command", stalled)
    session = supervisor.open(source)
    try:
        wait_for(lambda: session.pid > 0)
        start = time.monotonic()
        session.cancel()
        wait_for(lambda: session.state == "failed", timeout=6)
        assert time.monotonic() - start < 5.8
        wait_for(lambda: session.pid == 0)
    finally:
        supervisor.shutdown()
        wait_for(lambda: not supervisor.sessions)


def test_repeated_open_close_releases_qt_objects(qt_application, tmp_path):
    source = tmp_path / "source.afp"
    source.write_bytes(synthetic())
    supervisor = Supervisor(tmp_path / "sessions")
    for _ in range(100):
        session = supervisor.open(source)
        wait_for(lambda current=session: current.state in {"ready", "failed"})
        assert session.state == "ready", session.error
        session.close()
        wait_for(lambda current=session: current.state == "closed")
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert not supervisor.findChildren(Session)
    assert not list((tmp_path / "sessions").iterdir())
