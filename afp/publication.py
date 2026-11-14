"""Atomic report publication with a single host-wide AFP source guard."""
from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path

from .snapshot import local_file, no_reparse


def _check():
    pass


class OutputGuard:
    def __init__(self):
        self._lock = threading.Lock()
        self._sources = {}

    def register(self, session_id, paths):
        paths = tuple(no_reparse(path) for path in paths)
        with self._lock:
            self._sources[session_id] = paths

    def remove(self, session_id):
        with self._lock:
            self._sources.pop(session_id, None)

    def _validate(self, target):
        no_reparse(target)
        if not target.is_absolute() or str(target).startswith(("\\\\", "//")) or ":" in target.name:
            raise ValueError("Select an absolute local report destination.")
        for paths in self._sources.values():
            for path in paths:
                if os.path.normcase(str(path)) == os.path.normcase(str(target)) or (
                    path.exists() and target.exists() and path.samefile(target)
                ):
                    raise ValueError("Report destination is an open AFP source or resource.")

    def publish(self, staged, target, *, overwrite=False, check_cancelled=_check, check_sources=_check):
        staged, target = local_file(staged), Path(target)
        if type(overwrite) is not bool:
            raise ValueError("Explicit report replacement confirmation is required.")
        check_cancelled()
        with self._lock:
            self._validate(target)
            if target.exists() and not overwrite:
                raise ValueError("Report exists; confirm replacement first.")
        temporary = None
        try:
            fd, name = tempfile.mkstemp(prefix=".afp-publish-", dir=target.parent)
            temporary = Path(name)
            with staged.open("rb") as source, os.fdopen(fd, "wb") as output:
                while chunk := source.read(1024 * 1024):
                    check_cancelled()
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            with self._lock:
                self._validate(target)
                check_cancelled()
                check_sources()
                if overwrite:
                    os.replace(temporary, target)
                elif os.name == "nt":
                    os.rename(temporary, target)  # Windows refuses an existing destination.
                else:
                    os.link(temporary, target)
                    temporary.unlink()
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
