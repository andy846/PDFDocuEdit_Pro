"""Immutable local copies and explicit cleanup of this session's owned files."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

OWNER = "PDFDocuEdit-AFP-v1"
SESSION_NAME = re.compile(r"afp-session-[a-z0-9_]{8}")
TOKEN = re.compile(r"[0-9a-f]{32}")
SNAPSHOT_FILE = re.compile(
    r"(?:owner\.json|resources\.json|source\.afp|form-\d{3}\.afp|"
    r"[0-9a-f]{32}\.(?:png|csv|xlsx|json|pdf|afp|cancel)|"
    r"(?:\.afp-report-|\.afp-pdf-|\.afp-edit-|\.afp-documents-|\.[0-9a-f]{32}\.json\.)[a-z0-9_]{8}\.part)"
)
LEGACY_PROFILE_FILE = re.compile(r"(?:active\.json|\.active\.json\.[a-z0-9_]{8}\.part)")
ORPHAN_GRACE_SECONDS = 60


def no_reparse(path):
    path = Path(os.path.abspath(path))
    for part in (path, *path.parents):
        if part.exists() or part.is_symlink():
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ValueError("AFP paths cannot use symbolic links or reparse points.")
    return path


def source_path(path):
    """Normalize a selected file path without contacting its volume."""
    path = Path(path)
    network = str(path).startswith(("\\\\", "//"))
    if not path.is_absolute() or (network and (
        os.name != "nt" or str(path).startswith(("\\\\.\\", "\\\\?\\"))
        or path.drive.rsplit("\\", 1)[-1].casefold() in {"ipc$", "pipe", "mailslot"}
    )):
        raise ValueError("Select an absolute AFP file path or a Windows file share.")
    if os.name == "nt" and any(":" in part for part in path.parts[1:]):
        raise ValueError("Select an AFP file instead of an alternate data stream.")
    return Path(os.path.abspath(path))


def is_network_source(path):
    if str(path).startswith(("\\\\", "//")):
        return True
    if os.name != "nt":
        return False
    import ctypes

    # Defer filesystem access for remote and unavailable Windows drives.
    return ctypes.windll.kernel32.GetDriveTypeW(path.anchor) in (0, 1, 4)


def source_file(path):
    path = no_reparse(source_path(path))
    if not path.is_file():
        raise ValueError("AFP source file is unavailable.")
    return path


def local_file(path):
    path = Path(path)
    if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
        raise ValueError("Select an absolute local file.")
    return source_file(path)


def _signature(path):
    value = path.stat()
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns


def capture_signatures(paths):
    return tuple((path, _signature(path)) for path in map(source_file, paths))


def _check():
    pass


def _copy(source, target, check_cancelled):
    source = source_file(source)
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
    source_file(source)
    if before != _signature(source):
        raise ValueError("AFP source changed while preparing its snapshot.")
    return digest.hexdigest(), before


def _owner_metadata(directory):
    marker = no_reparse(directory / "owner.json")
    if not marker.is_file():
        raise ValueError("Missing AFP snapshot owner.")
    with marker.open("rb") as stream:
        data = stream.read(1025)
    if len(data) > 1024:
        raise ValueError("Invalid AFP snapshot owner marker.")
    return json.loads(data)


def _remove_snapshot_tree(directory):
    def fail(error):
        raise error

    for folder, directories, files in os.walk(directory, followlinks=False, onerror=fail):
        for name in (*directories, *files):
            no_reparse(Path(folder) / name)
    marker = directory / "owner.json"
    for item in directory.iterdir():
        if item == marker:
            continue
        item = no_reparse(item)
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink()
    marker.unlink()
    directory.rmdir()


def _owner_exited(pid):
    if os.name != "nt" or pid == os.getpid():
        return False
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    process = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
    if not process:
        return ctypes.get_last_error() == 87  # The PID does not exist.
    try:
        return kernel.WaitForSingleObject(process, 0) == 0
    finally:
        kernel.CloseHandle(process)


def _known_snapshot_files(directory):
    for child in directory.iterdir():
        child = no_reparse(child)
        if child.name == "profiles" and child.is_dir():
            if any(not LEGACY_PROFILE_FILE.fullmatch(item.name) or not no_reparse(item).is_file()
                   for item in child.iterdir()):
                return False
        elif not SNAPSHOT_FILE.fullmatch(child.name) or not child.is_file():
            return False
    return True


def reap_orphans(parent):
    """Clean abandoned snapshots only after positively verifying an exited owner."""
    try:
        parent = no_reparse(parent)
        entries = list(parent.iterdir())
    except (ValueError, OSError):
        return
    cutoff = time.time() - ORPHAN_GRACE_SECONDS
    for entry in entries:
        if not SESSION_NAME.fullmatch(entry.name):
            continue
        try:
            entry = no_reparse(entry)
            marker = no_reparse(entry / "owner.json")
            if marker.stat().st_mtime >= cutoff:
                continue
            metadata = _owner_metadata(entry)
            if not isinstance(metadata, dict) or set(metadata) != {"owner", "pid", "session_id", "token"}:
                continue
            pid = metadata["pid"]
            if (metadata["owner"] == OWNER and type(pid) is int and 0 < pid <= 0xFFFFFFFF
                    and all(isinstance(metadata[key], str) and TOKEN.fullmatch(metadata[key])
                            for key in ("session_id", "token")) and _owner_exited(pid) and _known_snapshot_files(entry)):
                _remove_snapshot_tree(entry)
        except (OSError, ValueError):
            continue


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
        source = source_path(source)
        if len(form_defs) > 16:
            raise ValueError("Select at most sixteen FormDefs.")
        form_defs = tuple(source_path(path) for path in form_defs)
        parent = source_path(parent)
        if is_network_source(parent):
            raise ValueError("AFP snapshots require a local working folder.")
        parent = no_reparse(parent)
        parent.mkdir(parents=True, exist_ok=True)
        check_cancelled()
        directory = Path(tempfile.mkdtemp(prefix="afp-session-", dir=parent))
        session_id, token = uuid.uuid4().hex, uuid.uuid4().hex
        try:
            metadata = {"owner": OWNER, "pid": os.getpid(),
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
        if capture_signatures(path for path, _ in self.original_signatures) != self.original_signatures:
            raise ValueError("An AFP source or FormDef changed; reopen before exporting.")

    def engineering_reference(self):
        if self.form_defs:
            raise ValueError("Cross-file operations require embedded media definitions.")
        return {"directory": self.directory.name, "session_id": self.session_id,
                "token": self.token, "sha256": self.sha256}

    @staticmethod
    def engineering_peer(root, reference):
        """Only a named, live sibling snapshot belonging to the same host may be read."""
        if (not isinstance(reference, dict) or set(reference) != {"directory", "session_id", "token", "sha256"}
                or not all(isinstance(value, str) for value in reference.values())
                or not SESSION_NAME.fullmatch(reference["directory"])
                or not re.fullmatch(r"[a-f0-9]{64}", reference["sha256"])
                or not all(TOKEN.fullmatch(reference[key]) for key in ("session_id", "token"))):
            raise ValueError("Invalid AFP snapshot reference.")
        peer = no_reparse(root.parent / reference["directory"])
        owner = _owner_metadata(root)
        if (peer == root or not isinstance(owner, dict) or owner.get("owner") != OWNER
                or type(owner.get("pid")) is not int or _owner_metadata(peer) != {
                    "owner": OWNER, "pid": owner["pid"], "session_id": reference["session_id"],
                    "token": reference["token"]}):
            raise ValueError("The second AFP snapshot is no longer available.")
        with local_file(peer / "resources.json").open("rb") as stream:
            if stream.read(3) != b"[]":
                raise ValueError("The second AFP uses external resources.")
        return local_file(peer / "source.afp")

    def cleanup(self):
        if not self.directory.exists():
            return
        directory = no_reparse(self.directory)
        metadata = _owner_metadata(directory)
        if metadata != {"owner": OWNER, "pid": os.getpid(),
                        "session_id": self.session_id, "token": self.token}:
            raise ValueError("Refusing to clean an unowned AFP session.")
        if self.path.parent != directory or directory.name[:12] != "afp-session-":
            raise ValueError("Invalid AFP cleanup scope.")
        _remove_snapshot_tree(directory)
