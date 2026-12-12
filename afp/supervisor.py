"""Qt owns AFP sessions/processes; AFP engine modules never enter the host."""
from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, QProcess, QProcessEnvironment, QRunnable, QThreadPool, QTimer, pyqtSignal

from .artifacts import (
    check_export_reply,
    check_render_reply,
    discard_export_artifact,
    discard_pdf_artifact,
    discard_render_artifact,
)
from .contracts import (
    ENGINEERING_OPERATIONS,
    PAGE_OPERATIONS,
    RENDER_OPERATIONS,
    SEARCH_OPERATIONS,
    FrameDecoder,
    ProtocolError,
    encode,
    envelope,
    validate,
)
from .enabled import bundled_worker
from .publication import OutputGuard
from .resources import AGGREGATE_LIMIT, WindowsJob, private_bytes
from .snapshot import Snapshot, capture_signatures, is_network_source, reap_orphans, source_path


class _Prepared(QObject):
    done = pyqtSignal(object, object)


class _Prepare(QRunnable):
    def __init__(self, session, parent):
        super().__init__()
        self.source, self.parent = session.source, parent
        self.cancel, self.signals = session._prepare_cancel, session._prepared
        self.form_defs = session.options.get("form_defs", ())
        self.open_signatures = session.open_signatures

    def run(self):
        def check():
            if self.cancel.is_set():
                raise InterruptedError("AFP preparation cancelled.")
        try:
            snapshot = Snapshot.create(self.source, self.parent, check_cancelled=check, form_defs=self.form_defs)
            if self.open_signatures is not None and snapshot.original_signatures != self.open_signatures:
                snapshot.cleanup()
                self.signals.done.emit(None, "Source or FormDef changed during open. Reopen the current files.")
                return
        except (OSError, ValueError) as error:
            if self.open_signatures is None:
                message = str(error) if isinstance(error, ValueError) else "Could not read the selected files."
                self.signals.done.emit(None, message + " Check the network share connection and read permissions.")
            else:
                self.signals.done.emit(None, type(error).__name__)
        except Exception as error:
            self.signals.done.emit(None, type(error).__name__)
        else:
            self.signals.done.emit(snapshot, None)


class Session(QObject):
    changed = pyqtSignal()
    result = pyqtSignal(str, dict)
    progress = pyqtSignal(float, str)
    search_progress = pyqtSignal(int, float, str)

    def __init__(self, supervisor, source, options):
        super().__init__(supervisor)
        self.supervisor, self.source, self.options = supervisor, source, options
        self.state, self.error = "preparing", ""
        self.snapshot, self.handle, self.process, self.job = None, None, None, None
        self.open_signatures = ()
        self.generation, self.pid = 0, 0
        self._request, self._queued = None, None
        self._preparing = False
        self._prepare_cancel = threading.Event()
        self._prepared = _Prepared(self)
        self._prepared.done.connect(self._on_prepared)
        self.decoder = FrameDecoder()
        self.cancel_timer = QTimer(self)
        self.cancel_timer.setSingleShot(True)
        self.cancel_timer.timeout.connect(self._cancel_timeout)
        self.deadline_timer = QTimer(self)
        self.deadline_timer.setSingleShot(True)
        self.deadline_timer.timeout.connect(lambda: self._fail("AFP task timed out; reopen this document."))

    def _on_prepared(self, snapshot, error):
        self._preparing = False
        self.snapshot = snapshot
        if self.state == "closing":
            self._cleanup()
        elif not self.supervisor.access_allowed:
            self._fail("Sign in again before opening this AFP document.")
        elif error:
            self._fail("AFP snapshot preparation failed or was cancelled: " + error)
        else:
            self.supervisor.outputs.register(id(self), [self.source, self.snapshot.path,
                *self.snapshot.form_defs, *(path for path, _ in self.snapshot.original_signatures)])
            self.request("open", {**self.options, "form_defs": [path.name for path in snapshot.form_defs],
                                  "original_path": str(snapshot.original_path)})

    def request(self, operation, payload):
        if not self.supervisor.access_allowed:
            raise ValueError("Sign in again before starting AFP work.")
        if self.state in {"closing", "closed", "failed"} or self._request or self._queued:
            raise ValueError("AFP session is unavailable or already running a task.")
        if self.snapshot is None:
            raise ValueError("AFP source preparation has not completed.")
        message = envelope(self.snapshot.session_id, self.generation, self.snapshot.sha256, operation, payload)
        encode(message)
        self._queued = message
        self.state = "queued"
        self.changed.emit()
        self.supervisor._pump()

    def _begin(self):
        self._request, self._queued = self._queued, None
        self.state = "busy"
        self.deadline_timer.start(900000)
        self.changed.emit()
        if self.process is not None:
            self._write()
            return
        program, arguments, environment = self.supervisor.command(self.snapshot)
        self.process = QProcess(self)
        self.process.setProcessEnvironment(environment)
        self.process.setWorkingDirectory(str(Path(__file__).resolve().parents[1]))
        self.process.setProgram(program)
        self.process.setArguments(arguments)
        self.process.started.connect(self._started)
        self.process.readyReadStandardOutput.connect(self._read)
        # Discard legacy diagnostics (which may include customer content), not into a product log.
        self.process.readyReadStandardError.connect(lambda: self.process.readAllStandardError())
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        self.process.start()

    def _started(self):
        self.pid = int(self.process.processId())
        try:
            self.job = WindowsJob(self.pid)
            if self.state == "closing":
                self.process.closeWriteChannel()
            else:
                self._write()
        except OSError:
            self._fail("AFP worker isolation could not be established.")

    def _write(self):
        try:
            message = encode(self._request)
            if self.process.write(message) != len(message):
                self._fail("AFP worker control pipe is unavailable.")
        except (ValueError, OSError):
            self._fail("AFP request exceeds the supported control limits.")

    def _read(self):
        try:
            frames = self.decoder.feed(bytes(self.process.readAllStandardOutput()))
            for frame in frames:
                if self.state in {"closing", "closed", "failed"}:
                    continue
                validate(frame, session_id=self.snapshot.session_id, generation=self.generation,
                         source_sha256=self.snapshot.sha256)
                if self._request is None or frame["request_id"] != self._request["request_id"] or frame["operation"] != self._request["operation"]:
                    raise ProtocolError("Unrelated AFP worker callback.")
                kind, payload, operation = frame["kind"], frame["payload"], frame["operation"]
                if kind == "result":
                    check_export_reply(self._request, payload)
                    if operation in RENDER_OPERATIONS:
                        check_render_reply(self._request, payload)
                if operation in RENDER_OPERATIONS and kind in {"result", "error"}:
                    payload["preview_request"] = self._request["payload"]
                if operation in PAGE_OPERATIONS and kind in {"result", "error"}:
                    payload["afp_request"] = self._request["payload"]
                if operation == "media" and kind == "error":
                    payload["media_sequence"] = self._request["payload"].get("sequence")
                if operation in SEARCH_OPERATIONS and kind in {"result", "error"}:
                    payload["search_sequence"] = self._request["payload"].get("sequence")
                if operation in ENGINEERING_OPERATIONS and kind in {"result", "error"}:
                    payload["engineering_sequence"] = self._request["payload"].get("sequence")
                if not self.supervisor.access_allowed:
                    if kind in {"result", "error"}:
                        if kind == "result" and self.applying_profile():
                            self._fail("Profile state changed during sign-out. Reopen this AFP document.")
                            continue
                        if kind == "result" and operation in {"report", "profile"}:
                            ref = payload.get("artifact" if operation == "report" else "profile_artifact")
                            discard_export_artifact(self.snapshot.directory, ref, self.snapshot.sha256)
                        if kind == "result" and operation in RENDER_OPERATIONS:
                            discard_render_artifact(self.snapshot.directory, payload.get("artifact"), self.snapshot.sha256)
                        if kind == "result" and operation == "print_pdf_render":
                            discard_pdf_artifact(self.snapshot.directory, payload.get("artifact"), self.snapshot.sha256)
                        if kind == "result" and operation == "engineering_export":
                            from .engineering_output import discard_engineering

                            discard_engineering(self.snapshot, payload)
                        self._request = None
                        self.deadline_timer.stop()
                        self.cancel_timer.stop()
                        self.state = "ready" if self.handle else "failed"
                        self.error = "Sign in again before starting AFP work."
                        self.changed.emit()
                    continue
                if kind == "progress":
                    if operation in {"batch_pdf_render", "print_pdf_render"}:
                        self.deadline_timer.start(900000)
                    fraction = float(payload.get("fraction", 0))
                    message = str(payload.get("message", ""))[:160]
                    sequence = self._request["payload"].get("sequence")
                    if operation in SEARCH_OPERATIONS and type(sequence) is int:
                        self.search_progress.emit(sequence, fraction, message)
                    else:
                        self.progress.emit(fraction, message)
                elif kind in {"result", "error"}:
                    self.cancel_timer.stop()
                    self.deadline_timer.stop()
                    self._request = None
                    self.state = "ready"
                    if kind == "result":
                        if operation == "open":
                            self.handle = payload
                        self.result.emit(operation, payload)
                    else:
                        self.error = str(payload.get("message", "AFP operation failed."))[:300]
                        if operation == "open":
                            self.state = "failed"
                        self.result.emit("error", {**payload, "operation": operation})
                    self.changed.emit()
                    self.supervisor._pump()
                else:
                    raise ProtocolError("Invalid AFP callback kind.")
        except (ValueError, TypeError, OSError):
            self._fail("AFP worker returned an invalid or stale response.")

    def applying_profile(self):
        request = self._request
        return bool(request and request["operation"] == "profile" and not request["payload"].get("save"))

    def cancel(self):
        if self._preparing:
            self._prepare_cancel.set()
        if self._queued:
            self._queued = None
            self.state = "ready" if self.handle else "failed"
            self.error = "AFP task cancelled."
            self.changed.emit()
        if self._request and self.snapshot:
            if not self.cancel_timer.isActive():
                self.cancel_timer.start(5000)
            try:
                (self.snapshot.directory / (self._request["request_id"] + ".cancel")).write_bytes(b"cancel")
            except OSError:
                # The watchdog can stop our owned worker even if disk signalling fails.
                pass

    def _cancel_timeout(self):
        if self.state == "closing":
            self._kill()
        elif self._request:
            self._fail("AFP task did not stop within five seconds; reopen this document.")

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._fail("AFP runtime could not be started.")
            if self.state == "closing":
                self._cleanup()

    def _finished(self, *args):
        self.pid = 0
        if self.job:
            self.job.close()
            self.job = None
        if self.state == "closing":
            self._cleanup()
        elif self.state != "failed":
            self._fail("AFP worker stopped unexpectedly; other workspaces are unaffected.")

    def _kill(self):
        if self.job:
            self.job.close()
            self.job = None
        if self.process and self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()

    def _fail(self, message):
        if self.state in {"closed", "closing"}:
            return
        self.error, self.state = message, "failed"
        self._request, self._queued = None, None
        self.deadline_timer.stop()
        self.cancel_timer.stop()
        self._kill()
        self.changed.emit()
        self.supervisor._pump()

    def close(self):
        if self.state in {"closed", "closing"}:
            return
        self.cancel()
        self.state = "closing"
        self.generation += 1
        self._queued = None
        self.deadline_timer.stop()
        self.changed.emit()
        if self.process and self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.closeWriteChannel()
            if not self.cancel_timer.isActive():
                self.cancel_timer.start(5000)
        elif not self._preparing:
            self._cleanup()

    def _cleanup(self):
        self.cancel_timer.stop()
        if self.snapshot:
            try:
                self.snapshot.cleanup()
            except (ValueError, OSError):
                self.error = "AFP temporary files retained: ownership or cleanup could not be verified."
        self.state = "closed"
        self._request, self._queued = None, None
        if self in self.supervisor.sessions:
            self.supervisor.sessions.remove(self)
        self.supervisor.outputs.remove(id(self))
        self.changed.emit()
        self.supervisor.changed.emit()
        self.supervisor._pump()
        self.deleteLater()


class Supervisor(QObject):
    changed = pyqtSignal()

    def __init__(self, directory, parent=None):
        super().__init__(parent)
        self.directory = Path(directory)
        self.sessions = []
        self.closing = False
        from auth import guard
        self.access_allowed = guard.runtime_access is not False
        self.outputs = OutputGuard()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.pool.start(lambda: reap_orphans(self.directory))

    def command(self, snapshot):
        environment = QProcessEnvironment.systemEnvironment()
        arguments = [str(snapshot.directory), snapshot.session_id, snapshot.sha256]
        environment.insert("PYTHONIOENCODING", "utf-8")
        if getattr(sys, "frozen", False):
            program = bundled_worker(verify=True)
            if program is None:
                raise ValueError("The bundled AFP runtime is unavailable or invalid.")
            environment.remove("PYTHONPATH")
            environment.remove("PYTHONHOME")
            environment.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
            return str(program), arguments, environment
        root = Path(__file__).resolve().parents[1]
        engine = root.parent / "AFP-Production-Studio"
        environment_root = engine / ".venv-dev"
        program = Path(sys._base_executable)
        if not (environment_root / "Scripts/python.exe").is_file() or not program.is_file() or sys.version_info[:2] != (3, 12):
            raise ValueError("Independent D-drive AFP development runtime is unavailable.")
        # Windows venv python.exe is a launcher which spawns another process.
        # Start the verified shared base interpreter directly, with only AFP's
        # site-packages, so Job Object admission precedes engine imports and
        # processId()/memory accounting refer to the actual engine process.
        environment.insert("PYTHONPATH", os.pathsep.join([str(root), str(engine / "backend"),
            str(engine / "backend/vendor/readafp/src"), str(environment_root / "Lib/site-packages")]))
        environment.insert("PYTHONNOUSERSITE", "1")
        return str(program), ["-S", "-m", "afp.worker_entry", *arguments], environment

    def open(self, source, options=None):
        if not self.access_allowed:
            raise ValueError("Sign in again before opening an AFP document.")
        if self.closing or len(self.sessions) >= 4:
            raise ValueError("Close an AFP document first; at most four may be open.")
        options = options or {}
        source = source_path(source)
        originals = (source, *(source_path(path) for path in options.get("form_defs", ())))
        signatures = None if any(map(is_network_source, originals)) else capture_signatures(originals)
        session = Session(self, source, options)
        session.open_signatures = signatures
        self.outputs.register(id(session), originals)
        self.sessions.append(session)
        self._prepare(session)
        self.changed.emit()
        return session

    def _prepare(self, session):
        session._preparing = True
        self.pool.start(_Prepare(session, self.directory))

    def private_bytes(self):
        return sum(private_bytes(session.pid) for session in self.sessions if session.pid)

    def _pump(self):
        if self.closing or not self.access_allowed:
            return
        active = sum(session._request is not None for session in self.sessions)
        for session in list(self.sessions):
            if active >= 2:
                break
            if session._queued is not None:
                if self.private_bytes() >= AGGREGATE_LIMIT:
                    session._fail("AFP memory admission limit reached; close another AFP document.")
                    continue
                try:
                    session._begin()
                    active += 1
                except (ValueError, OSError):
                    session._fail("AFP runtime is unavailable or could not be verified.")

    def shutdown(self):
        self.closing = True
        for session in list(self.sessions):
            session.close()

    def set_access(self, allowed):
        self.access_allowed = bool(allowed)
        if not allowed:
            for session in list(self.sessions):
                session.cancel()
