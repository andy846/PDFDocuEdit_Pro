"""Artifact paths are relative, bounded and tied to one source snapshot."""
from __future__ import annotations

import hashlib
from pathlib import Path, PureWindowsPath

from .snapshot import local_file, no_reparse

MAX_ARTIFACT = 128 * 1024 * 1024


def _path(root, relative):
    if not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative:
        raise ValueError("Invalid AFP artifact path.")
    part = Path(relative)
    if part.is_absolute() or PureWindowsPath(relative).is_absolute() or ".." in part.parts:
        raise ValueError("AFP artifact escapes its session.")
    root = no_reparse(root)
    target = no_reparse(root / part)
    if not target.is_relative_to(root) or target == root:
        raise ValueError("AFP artifact escapes its session.")
    return local_file(target)


def artifact(root, path, media_type, source_sha256):
    root, path = no_reparse(root), local_file(path)
    relative = path.relative_to(root).as_posix()
    target = _path(root, relative)
    if target.stat().st_size > MAX_ARTIFACT:
        raise ValueError("AFP artifact is too large.")
    return {"path": relative, "bytes": target.stat().st_size,
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "media_type": media_type, "source_sha256": source_sha256}


def read_artifact(root, ref, source_sha256, *, max_bytes=MAX_ARTIFACT):
    if not isinstance(ref, dict) or ref.get("source_sha256") != source_sha256:
        raise ValueError("AFP artifact belongs to another source.")
    target = _path(root, ref.get("path"))
    size = ref.get("bytes")
    if type(size) is not int or not 0 <= size <= max_bytes or target.stat().st_size != size:
        raise ValueError("AFP artifact size is invalid.")
    with target.open("rb") as stream:
        data = stream.read(max_bytes + 1)
    if len(data) != size or hashlib.sha256(data).hexdigest() != ref.get("sha256"):
        raise ValueError("AFP artifact integrity check failed.")
    return data
