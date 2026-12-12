"""Artifact paths are relative, bounded and tied to one source snapshot."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path, PureWindowsPath

from .snapshot import local_file, no_reparse

MAX_ARTIFACT = 128 * 1024 * 1024
MAX_PDF_BYTES = 2_000_000_000
MAX_NATIVE_AFP_BYTES = 2_000_000_000
EXPORT_ARTIFACT = re.compile(r"[0-9a-f]{32}\.(?:csv|xlsx|json)")
RENDER_ARTIFACT = re.compile(r"[0-9a-f]{32}\.png")
PDF_ARTIFACT = re.compile(r"[0-9a-f]{32}\.pdf")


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


def pdf_digest(stream, check_cancelled, limit, destination=None):
    digest, size = hashlib.sha256(), 0
    while chunk := stream.read(1024 * 1024):
        check_cancelled()
        size += len(chunk)
        if size > limit:
            raise ValueError("AFP PDF exceeds its output size limit.")
        digest.update(chunk)
        if destination is not None:
            destination.write(chunk)
    return size, digest.hexdigest()


def pdf_artifact(root, path, source_sha256, check_cancelled, limit):
    target = _path(root, path.name)
    with target.open("rb") as stream:
        size, digest = pdf_digest(stream, check_cancelled, limit)
    return {"path": path.name, "bytes": size, "sha256": digest, "source_sha256": source_sha256}


def pdf_artifact_path(root, ref, source_sha256, limit):
    if (not isinstance(ref, dict) or ref.get("source_sha256") != source_sha256
            or not PDF_ARTIFACT.fullmatch(str(ref.get("path", "")))):
        raise ValueError("AFP PDF artifact does not belong to the source snapshot.")
    source = _path(root, ref["path"])
    if type(ref.get("bytes")) is not int or not 0 < ref["bytes"] <= limit or source.stat().st_size != ref["bytes"]:
        raise ValueError("AFP PDF artifact size is invalid.")
    return source


def copy_pdf_artifact(root, ref, source_sha256, destination, check_cancelled, limit):
    source = pdf_artifact_path(root, ref, source_sha256, limit)
    with source.open("rb") as stream, destination.open("xb") as output:
        size, digest = pdf_digest(stream, check_cancelled, limit, output)
    if (size, digest) != (ref["bytes"], ref.get("sha256")):
        raise ValueError("AFP PDF failed its integrity check.")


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


def discard_export_artifact(root, ref, source_sha256):
    _discard_artifact(root, ref, source_sha256, EXPORT_ARTIFACT)


def discard_render_artifact(root, ref, source_sha256):
    _discard_artifact(root, ref, source_sha256, RENDER_ARTIFACT)


def discard_pdf_artifact(root, ref, source_sha256):
    _discard_artifact(root, ref, source_sha256, PDF_ARTIFACT)


def _discard_artifact(root, ref, source_sha256, allowed):
    if not isinstance(ref, dict) or ref.get("source_sha256") != source_sha256:
        return
    name = ref.get("path")
    if not isinstance(name, str) or not allowed.fullmatch(name):
        return
    try:
        _path(root, name).unlink()
    except (OSError, ValueError):
        # A locked artifact is still covered by session cleanup.
        pass


def check_render_reply(request, response):
    payload = request["payload"]
    reference = response.get("artifact")
    dpi = response.get("dpi")
    if (not isinstance(reference, dict) or reference.get("path") != request["request_id"] + ".png"
            or reference.get("source_sha256") != request["source_sha256"]
            or response.get("page_index0") != payload.get("page_index0")
            or type(dpi) is not int or not 72 <= dpi <= payload.get("dpi", 96)
            or (request["operation"] == "capture_preview" and dpi != 300)):
        raise ValueError("AFP preview does not belong to this request.")


def check_export_reply(request, response):
    operation, payload = request["operation"], request["payload"]
    if operation == "report":
        key, extension = "artifact", payload.get("format")
        if extension not in ("csv", "xlsx"):
            raise ValueError("Unexpected AFP report format.")
    elif operation == "profile" and payload.get("save") is True and payload.get("profile") is not None:
        key, extension = "profile_artifact", "json"
    elif operation == "batch_pdf_plan":
        key, extension = "artifact", "json"
    elif operation == "batch_pdf_render":
        ref = response.get("artifact")
        if (not isinstance(ref, dict) or ref.get("path") != request["request_id"] + ".pdf"
                or ref.get("source_sha256") != request["source_sha256"]
                or type(ref.get("bytes")) is not int or not 0 < ref["bytes"] <= MAX_PDF_BYTES
                or not re.fullmatch(r"[0-9a-f]{64}", str(ref.get("sha256", "")))):
            raise ValueError("AFP PDF artifact does not belong to this request.")
        return
    else:
        if operation == "profile" and "profile_artifact" in response:
            raise ValueError("Unexpected AFP profile artifact.")
        return
    ref = response.get(key)
    expected = request["request_id"] + "." + extension
    if (not isinstance(ref, dict) or ref.get("path") != expected or not EXPORT_ARTIFACT.fullmatch(expected)
            or ref.get("source_sha256") != request["source_sha256"]):
        raise ValueError("AFP export artifact does not belong to this request.")
