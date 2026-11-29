"""Owned native workers remain separate from editor sessions and close cleanly."""
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PyQt6.QtCore import QCoreApplication, QEvent

from afp.snapshot import Snapshot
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


def test_frozen_afp_uses_only_the_worker_bundled_with_that_application(qt_application, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from afp.enabled import is_enabled

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "PDFDocuEdit Pro.exe"))
    monkeypatch.delenv("PDFDOCUEDIT_ENABLE_AFP", raising=False)
    monkeypatch.setenv("PYTHONPATH", "unrelated-checkout")
    assert not is_enabled()

    runtime = tmp_path / "afp-runtime"
    runtime.mkdir()
    worker = runtime / "AFPWorker.exe"
    worker.write_bytes(b"isolated worker")
    assert not is_enabled()
    (runtime / "BUNDLE_INFO.json").write_text(json.dumps({
        "schema": 1, "engine_commit": "a" * 40,
        "worker_sha256": hashlib.sha256(worker.read_bytes()).hexdigest(),
    }), encoding="utf-8")
    assert is_enabled()
    snapshot = SimpleNamespace(directory=tmp_path / "session", session_id="test", sha256="b" * 64)
    program, args, env = Supervisor.command(None, snapshot)
    assert Path(program) == worker
    assert args == [str(snapshot.directory), snapshot.session_id, snapshot.sha256]
    assert not env.contains("PYTHONPATH")
    assert env.value("PYINSTALLER_RESET_ENVIRONMENT") == "1"

    worker.write_bytes(b"different content")
    with pytest.raises(ValueError, match="integrity"):
        Supervisor.command(None, snapshot)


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


def test_media_cache_rejects_changed_staged_source(qt_application, tmp_path):
    source = tmp_path / "source.afp"
    source.write_bytes(synthetic())
    supervisor = Supervisor(tmp_path / "sessions")
    session = supervisor.open(source)
    responses = []
    session.result.connect(lambda operation, payload: responses.append((operation, payload)))
    try:
        wait_for(lambda: session.state == "ready")
        session.request("media", {})
        wait_for(lambda: any(operation == "media" for operation, _ in responses))
        session.snapshot.path.write_bytes(synthetic() * 2)
        session.request("media", {})
        wait_for(lambda: any(operation == "error" for operation, _ in responses))
        assert responses[-1][1]["operation"] == "media"
        assert sum(operation == "media" for operation, _ in responses) == 1
        assert source.read_bytes() == synthetic()
    finally:
        supervisor.shutdown()
        wait_for(lambda: not supervisor.sessions)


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


def test_close_when_cancel_marker_cannot_be_written(qt_application, tmp_path, monkeypatch):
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
        with monkeypatch.context() as patch:
            patch.setattr(Path, "write_bytes", lambda *args: (_ for _ in ()).throw(PermissionError("simulated full temp drive")))
            session.close()
            wait_for(lambda: not supervisor.sessions, timeout=7)
    finally:
        supervisor.shutdown()
        wait_for(lambda: not supervisor.sessions)


def test_startup_reclaims_only_old_owned_snapshots(qt_application, tmp_path, monkeypatch):
    from afp import snapshot

    source = tmp_path / "source.afp"
    source.write_bytes(synthetic())
    scratch = tmp_path / "sessions"
    dead, live, foreign, recent, unknown_contents = [Snapshot.create(source, scratch) for _ in range(5)]
    for entry, pid, age in ((dead, 123, 120), (live, os.getpid(), 120), (recent, 123, 0), (unknown_contents, 123, 120)):
        marker = entry.directory / "owner.json"
        marker.write_text(json.dumps({**json.loads(marker.read_text()), "pid": pid}))
        then = time.time() - age
        os.utime(marker, (then, then))
    (foreign.directory / "owner.json").write_text("{}")
    (unknown_contents.directory / "unrelated.txt").write_text("preserve")
    monkeypatch.setattr(snapshot, "_owner_exited", lambda pid: pid == 123, raising=False)
    supervisor = Supervisor(scratch)
    assert supervisor.pool.waitForDone(5000)
    assert not dead.directory.exists()
    assert all(entry.directory.exists() for entry in (live, foreign, recent, unknown_contents))
    assert source.read_bytes() == synthetic()


def test_startup_reclaims_snapshot_of_exited_windows_process(qt_application, tmp_path):
    source = tmp_path / "source.afp"
    source.write_bytes(synthetic())
    scratch = tmp_path / "sessions"
    command = ("from pathlib import Path; import os,sys; from afp.snapshot import Snapshot; "
               "Snapshot.create(Path(sys.argv[1]), Path(sys.argv[2])); os._exit(0)")
    subprocess.run([sys.executable, "-c", command, str(source), str(scratch)],
                   check=True, timeout=10, cwd=Path(__file__).resolve().parents[1])
    [abandoned] = scratch.iterdir()
    marker = abandoned / "owner.json"
    then = time.time() - 120
    os.utime(marker, (then, then))
    supervisor = Supervisor(scratch)
    assert supervisor.pool.waitForDone(5000)
    assert not abandoned.exists() and source.read_bytes() == synthetic()
