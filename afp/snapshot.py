"""Immutable local copies and explicit cleanup of this session's owned files."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path


def no_reparse(path):
    path = Path(os.path.abspath(path))
    for part in (path, *path.parents):
        if part.exists() or part.is_symlink():
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError("AFP paths cannot use symbolic links or reparse points.")
    return path


def local_file(path):
    path = Path(path)
    if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
        raise ValueError("Select an absolute local file; network sources are not supported yet.")
    path = no_reparse(path)
    if not path.is_file():
        raise ValueError("AFP source file is unavailable.")
    return path


def _signature(path):
    value = path.stat()
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns


def _check():
    pass


def _copy(source, target, check_cancelled):
    source = local_file(source)
    before = _signature(source)
    digest = hashlib.sha256()
    with source.open("rb") as original, target.open("xb") as copy:
        while chunk := original.read(1024 * 1024):
            check_cancelled()
            digest.update(chunk)
            copy.write(chunk)
        copy.flush()
        os.fsync(copy.fileno())
    check_cancelled()
    local_file(source)
    if before != _signature(source):
        raise ValueError("AFP source changed while preparing its snapshot.")
    return digest.hexdigest(), before


@dataclass(frozen=True)
class Snapshot:
    directory: Path
    path: Path
    original_path: Path
    sha256: str
    session_id: str
    token: str
    size: int
    form_defs: tuple[Path, ...] = ()
    original_signatures: tuple[tuple[Path, tuple], ...] = ()

    @classmethod
    def create(cls, source, parent, *, check_cancelled=_check, form_defs=()):
        source = local_file(source)
        if len(form_defs) > 16:
            raise ValueError("Select at most sixteen FormDefs.")
        form_defs = tuple(local_file(path) for path in form_defs)
        parent = no_reparse(parent)
        parent.mkdir(parents=True, exist_ok=True)
        check_cancelled()
        directory = Path(tempfile.mkdtemp(prefix="afp-session-", dir=parent))
        session_id, token = uuid.uuid4().hex, uuid.uuid4().hex
        try:
            metadata = {"owner": "PDFDocuEdit-AFP-v1", "pid": os.getpid(),
                        "session_id": session_id, "token": token}
            (directory / "owner.json").write_text(json.dumps(metadata), encoding="utf-8")
            target = directory / "source.afp"
            digest, before = _copy(source, target, check_cancelled)
            copies, signatures, manifest = [], [(source, before)], []
            for index, original in enumerate(form_defs):
                copy = directory / f"form-{index:03d}.afp"
                resource_digest, signature = _copy(original, copy, check_cancelled)
                copies.append(copy)
                signatures.append((original, signature))
                manifest.append({"path": copy.name, "sha256": resource_digest})
            (directory / "resources.json").write_text(json.dumps(manifest), encoding="utf-8")
            return cls(directory, target, source, digest, session_id, token, before[2], tuple(copies), tuple(signatures))
        except BaseException:
            # Only the freshly created directory, before it is shared with a worker.
            shutil.rmtree(directory)
            raise

    def check_originals(self):
        for path, signature in self.original_signatures:
            if _signature(local_file(path)) != signature:
                raise ValueError("An AFP source or FormDef changed; reopen before exporting.")

    def cleanup(self):
        if not self.directory.exists():
            return
        directory = no_reparse(self.directory)
        metadata = json.loads((directory / "owner.json").read_text(encoding="utf-8"))
        if metadata != {"owner": "PDFDocuEdit-AFP-v1", "pid": os.getpid(),
                        "session_id": self.session_id, "token": self.token}:
            raise ValueError("Refusing to clean an unowned AFP session.")
        if self.path.parent != directory or directory.name[:12] != "afp-session-":
            raise ValueError("Invalid AFP cleanup scope.")
        for folder, directories, files in os.walk(directory, followlinks=False):
            for name in (*directories, *files):
                no_reparse(Path(folder) / name)
        shutil.rmtree(directory)
