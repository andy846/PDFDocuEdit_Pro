"""AFP batches over the existing worker supervisor."""
from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from PyQt6.QtCore import QObject, QRunnable, QTimer, pyqtSignal

from .artifacts import MAX_ARTIFACT
from .batch_report import MAX_ROWS, enumerate_sources, write_workbook
from .snapshot import capture_signatures, no_reparse
from .supervisor import Session


class _Result(QObject):
    done = pyqtSignal(object, str)


class _Background(QRunnable):
    def __init__(self, task, callback, parent):
        super().__init__()
        self.task = task
        self.result = _Result(parent)
        self.result.done.connect(callback)

    def run(self):
        try:
            data = self.task()
        except (ValueError, OSError, RuntimeError) as error:
            self.result.done.emit(None, str(error))
        except Exception as error:
            self.result.done.emit(None, f"{type(error).__name__}: AFP batch operation failed.")
        else:
            self.result.done.emit(data, "")
        self.result.deleteLater()


@dataclass
class _BatchFile:
    index: int
    path: Path
    signature: tuple | None
    session: Session | None = None
    phase: str = "scan"
    recorded: bool = False
    closing: bool = False


class BatchJob(QObject):
    progress = pyqtSignal(int, int, str)
    finished = pyqtSignal(bool, str)
    sources_ready = pyqtSignal(object)
    file_progress = pyqtSignal(int, str)
    row_added = pyqtSignal(int, object)
    file_type = _BatchFile
    parallelism = 1

    def __init__(self, supervisor, parent=None):
        super().__init__(parent)
        self.supervisor = supervisor
        self.busy = False
        self.phase = ""
        self._cancelled = threading.Event()
        self._commit_lock = threading.Lock()
        self._committed = False
        self.next_timer = QTimer(self)
        self.next_timer.setSingleShot(True)
        self.next_timer.timeout.connect(self._next_file)
        self.supervisor.changed.connect(self._schedule)

    def _start(self, folder, target, options):
        if self.busy or self.supervisor.closing or not self.supervisor.access_allowed:
            raise ValueError("AFP batch processing is currently unavailable.")
        self.target = Path(target)
        self.options = options.copy()
        self.sources = []
        self.rows = []
        self.form_signatures = ()
        self._active = {}
        self._next_index = 0
        self.unstarted_cancelled = 0
        self._cancelled.clear()
        self._committed = False
        self.busy, self.phase = True, "prepare"
        self.progress.emit(0, 0, "Looking for AFP files…")

        def prepare():
            self._check()
            self._check_target()
            sources, forms = enumerate_sources(folder, self.options.get("form_defs", ()), self._check)
            if not sources:
                raise ValueError("No AFP files were found in the selected folder.")
            protected = [path for path, signature in sources if signature is not None]
            self.supervisor.outputs.register(id(self), (*protected, *(path for path, _ in forms)))
            self._check()
            return sources, forms

        self.supervisor.pool.start(_Background(prepare, self._prepared, self))

    def _stopping(self):
        return self._cancelled.is_set() or self.supervisor.closing or not self.supervisor.access_allowed

    def _check(self):
        if self._stopping():
            raise InterruptedError("AFP batch cancelled.")

    def cancel(self):
        if not self.busy:
            return
        with self._commit_lock:
            if self._committed or self._cancelled.is_set():
                return
            self._cancelled.set()
        self.progress.emit(len(self.rows), len(self.sources), "Cancelling AFP batch…")
        self._schedule()

    def _prepared(self, data, error):
        if error or self._stopping():
            self._finish(False, error or "AFP batch cancelled.")
            return
        self.sources, self.form_signatures = data
        self.phase = "scan"
        self.sources_ready.emit(self.sources)
        self._schedule()

    def _schedule(self):
        if self.busy and self.phase == "scan" and not self.next_timer.isActive():
            self.next_timer.start(0)

    def _next_file(self):
        if not self.busy or self.phase != "scan":
            return
        if self._stopping():
            for file in tuple(self._active.values()):
                if file.phase == "scan":
                    self._close_file(file)
            if not self._active:
                self._finish(False, "AFP batch cancelled.")
            return
        if self._next_index == len(self.sources):
            if not self._active:
                self._save()
            return
        available = min(self.parallelism - len(self._active), len(self.sources) - self._next_index)
        for _ in range(available):
            if self._stopping():
                break
            path, signature = self.sources[self._next_index]
            if not self._can_start(path):
                break
            if len(self.supervisor.sessions) >= 4:
                self.progress.emit(len(self.rows), len(self.sources),
                                   "Waiting for an AFP session. Close an AFP tab to free a slot.")
                break
            file = self.file_type(self._next_index, path, signature)
            self._next_index += 1
            self._active[file.index] = file
            self._open_file(file)

    def _can_start(self, _path):
        return True

    def _open_file(self, file):
        self._show_file_progress(file, f"Reading {file.path.name}")
        if self._stopping():
            self._close_file(file)
            return
        if file.signature is None:
            self._file_error(file, "Source is unavailable or is not a regular local AFP file.")
            return
        try:
            if not self._before_file(file):
                return
            if capture_signatures((file.path,)) != ((file.path, file.signature),):
                raise ValueError("Source changed after folder enumeration.")
            if capture_signatures(self.options.get("form_defs", ())) != self.form_signatures:
                raise ValueError("An external FormDef changed after folder enumeration.")
            file.session = self.supervisor.open(file.path, self.options)
        except (ValueError, OSError) as error:
            self._file_error(file, str(error))
            return
        file.session.result.connect(lambda operation, data: self._receive(file, operation, data))
        file.session.changed.connect(lambda: self._session_changed(file))
        file.session.progress.connect(lambda fraction, message: self._worker_progress(file, fraction, message))

    def _before_file(self, _file):
        return True

    def _worker_progress(self, _file, _fraction, _message):
        pass

    def _show_file_progress(self, file, message):
        if not file.recorded and not self._stopping():
            self.file_progress.emit(file.index, message)
            self.progress.emit(len(self.rows), len(self.sources), message)

    def _record(self, file, row):
        self._append_result(file, row)
        self._close_file(file)

    def _append_result(self, file, row):
        item = {"filename": file.path.name, **row}
        file.recorded = True
        self.rows.append(item)
        self.row_added.emit(file.index, item)
        if not self._stopping():
            self.progress.emit(len(self.rows), len(self.sources), f"{file.path.name} · {item['status']}")

    def _close_file(self, file):
        if file.session is not None:
            if not file.closing:
                file.closing = True
                file.session.close()
            return
        if not file.recorded:
            row = ({"status": "Cancelled", "note": "File processing cancelled."} if self._stopping()
                   else {"status": "Failed", "note": "AFP worker closed before it completed this file."})
            self._append_result(file, row)
        self._active.pop(file.index, None)
        self._schedule()

    def _file_error(self, file, error):
        self._record(file, {"status": "Failed", "note": error})

    def _session_changed(self, file):
        session = file.session
        if session.state == "closed":
            file.session = None
            if file.phase == "scan":
                self._close_file(file)
        elif session.state == "failed" and file.phase == "scan" and not file.closing:
            if self._stopping():
                self._close_file(file)
            else:
                self._file_error(file, session.error or "AFP worker failed.")

    def _finish(self, ok, message):
        self.unstarted_cancelled = len(self.sources) - self._next_index if self._stopping() else 0
        if self.parallelism > 1:
            results = {row["filename"]: row for row in self.rows}
            self.rows = [results[path.name] for path, _ in self.sources[:self._next_index]]
        self.supervisor.outputs.remove(id(self))
        self.busy, self.phase = False, ""
        self.finished.emit(ok, message)


class BatchReport(BatchJob):
    def start(self, folder, target, options, overwrite=False, *, replacement_signature=None):
        if self.busy:
            raise ValueError("An AFP batch report is already running.")
        target = Path(target).with_suffix(".xlsx")
        self.replacement_signature = (
            (capture_signatures((target,)) if target.exists() else ())
            if overwrite and replacement_signature is None else replacement_signature
        )
        self.overwrite = overwrite and bool(self.replacement_signature)
        self.result_signatures = []
        self._start(folder, target, options)

    def _check_target(self):
        target = self.target
        if (not target.is_absolute() or str(target).startswith(("\\\\", "//"))
                or not no_reparse(target.parent).is_dir()):
            raise ValueError("Choose an existing local folder for the Excel report.")
        if target.exists() and not self.overwrite:
            raise ValueError("Report already exists; confirm replacement first.")
        self._check_replacement()

    def _check_replacement(self):
        if self.overwrite and (
            not self.target.exists() or capture_signatures((self.target,)) != self.replacement_signature
        ):
            raise ValueError("The existing Excel report changed after replacement was confirmed.")

    def _before_file(self, _file):
        self.current_media = []
        self.cursor = 0
        return True

    def _receive(self, file, operation, data):
        if self._stopping():
            self._close_file(file)
            return
        if operation == "error":
            self._file_error(file, data.get("message", "AFP read failed."))
            return
        try:
            if operation == "open":
                file.session.request("batch_summary", {"cursor": 0})
            elif operation == "batch_summary":
                if data["cursor"] != self.cursor:
                    raise ValueError("Unexpected AFP statistics window.")
                self.current_media.extend(data["media"])
                next_cursor = data["next_cursor"]
                if next_cursor is not None:
                    if type(next_cursor) is not int or next_cursor != len(self.current_media):
                        raise ValueError("Invalid AFP Media Type window.")
                    self.cursor = next_cursor
                    file.session.request("batch_summary", {"cursor": next_cursor})
                    return
                snapshot = file.session.snapshot
                signature = (file.path, file.signature)
                if snapshot.original_signatures != (signature, *self.form_signatures):
                    raise ValueError("Source or FormDef changed during snapshot preparation.")
                snapshot.check_originals()
                result = {key: data[key] for key in ("pages", "groups", "nested", "ungrouped", "sheets", "status", "note")}
                if result["pages"] is not None and sum(item["pages"] for item in self.current_media) != result["pages"]:
                    raise ValueError("Media Type totals did not reconcile against source pages.")
                self.result_signatures.append(signature)
                self._record(file, {**result, "media": self.current_media})
        except (ValueError, KeyError, TypeError, OSError) as error:
            self._file_error(file, str(error))

    def _save(self):
        self.phase = "write"
        self.progress.emit(len(self.rows), len(self.sources), "Writing Excel report…")

        def publish():
            self._check()
            if len(self.rows) >= MAX_ROWS:
                raise ValueError("The report exceeds the Excel row limit. Select a smaller batch.")
            root = no_reparse(self.supervisor.directory)
            root.mkdir(parents=True, exist_ok=True)
            expected = (*self.result_signatures, *self.form_signatures)

            def check_sources():
                if capture_signatures(path for path, _ in expected) != expected:
                    raise ValueError("An AFP source or FormDef changed. Run the batch again.")
                self._check_replacement()

            def commit(action):
                with self._commit_lock:
                    self._check()
                    action()
                    self._committed = True

            with TemporaryDirectory(prefix="afp-batch-", dir=root) as directory:
                staged = Path(directory) / "report.xlsx"
                write_workbook(staged, self.rows, self._check)
                size = staged.stat().st_size
                if size > MAX_ARTIFACT:
                    raise ValueError("The Excel report exceeds 128 MiB. Select a smaller batch.")
                digest = hashlib.sha256()
                with staged.open("rb") as stream:
                    while chunk := stream.read(1024 * 1024):
                        self._check()
                        digest.update(chunk)
                self.supervisor.outputs.publish(
                    staged, self.target, overwrite=self.overwrite, check_cancelled=self._check,
                    check_sources=check_sources, expected_sha256=digest.hexdigest(), expected_size=size, publish=commit,
                )
            return True

        self.supervisor.pool.start(_Background(publish, self._saved, self))

    def _saved(self, _, error):
        failed = sum(row["status"] == "Failed" for row in self.rows)
        if error:
            self._finish(False, error)
        else:
            self._finish(True, f"Saved {len(self.rows):,} file(s), {failed:,} failed · {self.target}")
