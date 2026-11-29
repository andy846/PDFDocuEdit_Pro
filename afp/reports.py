"""Background report copying with cancellation serialized against final publication."""
import re
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, QRunnable, pyqtSignal

from .artifacts import MAX_ARTIFACT, _path, discard_export_artifact
from .publication import ProtectedReportDestination
from .snapshot import no_reparse


class Finished(QObject):
    done = pyqtSignal(object, str)


class Export(QRunnable):
    def __init__(self, pane, reference, target, guard, *, overwrite=False, parent=None):
        super().__init__()
        self.pane, self.reference, self.target = pane, reference, Path(target)
        self.guard, self.overwrite = guard, overwrite
        self.signals = Finished(parent)
        self.cancelled, self.commit_lock = threading.Event(), threading.Lock()
        self.committed = False

    def cancel(self):
        with self.commit_lock:
            if not self.committed:
                self.cancelled.set()

    def check(self):
        from auth import guard
        if guard.runtime_access is False:
            raise InterruptedError("AFP access has been revoked.")
        if self.cancelled.is_set() and not self.committed:
            raise InterruptedError("AFP export cancelled.")

    def publish(self, action):
        with self.commit_lock:
            self.check()
            action()
            self.committed = True

    def run(self):
        error = ""
        snapshot, reference = self.pane.session.snapshot, self.reference
        try:
            self.check()
            if (reference.get("source_sha256") != snapshot.sha256 or type(reference.get("bytes")) is not int
                    or not 0 <= reference["bytes"] <= MAX_ARTIFACT or
                    not isinstance(reference.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", reference["sha256"])):
                raise ValueError("Invalid AFP report artifact.")
            staged = _path(snapshot.directory, reference.get("path"))
            no_reparse(self.target.parent).mkdir(parents=True, exist_ok=True)
            self.guard.publish(staged, self.target, overwrite=self.overwrite,
                check_cancelled=self.check, check_sources=snapshot.check_originals,
                expected_sha256=reference["sha256"], expected_size=reference["bytes"], publish=self.publish)
        except ProtectedReportDestination:
            error = "Cannot replace an open AFP source or resource. Choose a different filename."
        except Exception as failure:
            error = "Export cancelled." if isinstance(failure, InterruptedError) else type(failure).__name__ + ": report was not published."
        finally:
            discard_export_artifact(snapshot.directory, reference, snapshot.sha256)
        self.signals.done.emit(self, error)
