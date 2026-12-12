"""Atomic report publication with a single host-wide AFP source guard."""
from __future__ import annotations

import hashlib
import os
import tempfile
import threading
from pathlib import Path

from .snapshot import is_network_source, local_file, no_reparse, source_path


def _check():
    pass


class ProtectedReportDestination(ValueError):
    """The destination belongs to an open AFP document, including aliases."""


class OutputGuard:
    def __init__(self):
        self._lock = threading.Lock()
        self._sources = {}

    def register(self, session_id, paths):
        normalized = map(source_path, paths)
        paths = tuple(path if is_network_source(path) else no_reparse(path) for path in normalized)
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
                    raise ProtectedReportDestination("Report destination is an open AFP source or resource.")

    def publish(self, staged, target, *, overwrite=False, check_cancelled=_check, check_sources=_check,
                expected_sha256=None, expected_size=None, publish=None):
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
            digest, size = hashlib.sha256(), 0
            with staged.open("rb") as source, os.fdopen(fd, "wb") as output:
                while chunk := source.read(1024 * 1024):
                    check_cancelled()
                    output.write(chunk)
                    digest.update(chunk)
                    size += len(chunk)
                output.flush()
                os.fsync(output.fileno())
            if (expected_sha256 is not None and digest.hexdigest() != expected_sha256 or
                    expected_size is not None and size != expected_size):
                raise ValueError("AFP report artifact changed before publication.")
            with self._lock:
                self._validate(target)
                check_cancelled()
                check_sources()
                def commit():
                    if overwrite:
                        os.replace(temporary, target)
                    elif os.name == "nt":
                        os.rename(temporary, target)  # Windows refuses an existing destination.
                    else:
                        os.link(temporary, target)
                        temporary.unlink()
                if publish is None:
                    commit()
                else:
                    publish(commit)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def publish_directory(self, staged, target, *, check_cancelled, check_sources, publish=None):
        staged, target = no_reparse(staged), no_reparse(target)
        if os.name != "nt" or staged.parent != target.parent or not staged.is_dir():
            raise ValueError("The AFP proof needs a local Windows staging folder beside its destination.")
        with self._lock:
            self._validate(target)
            check_cancelled()
            check_sources()
            def commit():
                os.rename(staged, target)  # On Windows this cannot replace an existing destination.
            (publish or (lambda action: action()))(commit)
