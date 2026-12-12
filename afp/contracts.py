"""Versioned, bounded JSONL control protocol for owned AFP workers."""
from __future__ import annotations

import json
import re
import uuid

VERSION = 1
MAX_FRAME = 1024 * 1024
TEXT_SEARCH_RESULT_LIMIT = 200
SEARCH_OPERATIONS = frozenset({"search", "search_index", "index_tag_details"})
RENDER_OPERATIONS = frozenset({"render", "sheet_render", "capture_preview"})
PDF_OPERATIONS = frozenset({"batch_pdf_plan", "batch_pdf_render", "print_pdf_render"})
ENGINEERING_OPERATIONS = frozenset({"resource_inventory", "engineering_groups", "engineering_plan", "engineering_export"})
RESOURCE_EDITS = {"replace": "Medium Map", "replace_overlay": "Overlay", "replace_segment": "Page Segment",
                  "replace_font": "TrueType"}
PAIRED_EDITS = frozenset({"merge", "merge_documents", "merge_rename", *RESOURCE_EDITS})
DOCUMENT_EDITS = frozenset({"documents", "merge_documents", "merge_rename", "replace_font", "copy"})
PAGE_OPERATIONS = frozenset({"navigate_index", "page_context", "resource_details", "sheet_preview"})
OPERATIONS = frozenset({"open", "fields", "preflight", "recheck", "media", "media_definitions", "statistics",
                        "profile", "report", "batch_summary", "close"}) | (
                            SEARCH_OPERATIONS | RENDER_OPERATIONS | PAGE_OPERATIONS | PDF_OPERATIONS | ENGINEERING_OPERATIONS
                        )
KINDS = frozenset({"request", "result", "progress", "error"})


class ProtocolError(ValueError):
    pass


def validate(value, *, session_id=None, generation=None, source_sha256=None):
    if not isinstance(value, dict) or set(value) != {
        "version", "session_id", "generation", "source_sha256", "request_id", "operation", "kind", "payload"
    }:
        raise ProtocolError("Invalid AFP control message.")
    if type(value["version"]) is not int or value["version"] != VERSION:
        raise ProtocolError("Unsupported AFP protocol version.")
    for key in ("session_id", "request_id"):
        if not isinstance(value[key], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value[key]):
            raise ProtocolError("Invalid AFP message identity.")
    if type(value["generation"]) is not int or not 0 <= value["generation"] < 2**53:
        raise ProtocolError("Invalid AFP generation.")
    if not isinstance(value["source_sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", value["source_sha256"]):
        raise ProtocolError("Invalid AFP source identity.")
    if (not isinstance(value["operation"], str) or value["operation"] not in OPERATIONS or
            not isinstance(value["kind"], str) or value["kind"] not in KINDS or not isinstance(value["payload"], dict)):
        raise ProtocolError("Unknown AFP operation or payload.")
    for key, expected in (("session_id", session_id), ("generation", generation), ("source_sha256", source_sha256)):
        if expected is not None and value[key] != expected:
            raise ProtocolError("Stale or unrelated AFP response.")
    return value


def envelope(session_id, generation, source_sha256, operation, payload, *, request_id=None, kind="request"):
    return validate({"version": VERSION, "session_id": session_id, "generation": generation,
                     "source_sha256": source_sha256, "operation": operation,
                     "request_id": request_id or uuid.uuid4().hex, "kind": kind, "payload": payload})


def encode(value):
    raw = json.dumps(validate(value), ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_FRAME:
        raise ProtocolError("AFP control message exceeds 1 MiB; use a paginated result or artifact.")
    return raw + b"\n"


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ProtocolError("Duplicate AFP message key.")
        result[key] = value
    return result


class FrameDecoder:
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, chunk):
        self.buffer.extend(chunk)
        results = []
        while b"\n" in self.buffer:
            boundary = self.buffer.index(b"\n")
            if boundary > MAX_FRAME:
                raise ProtocolError("AFP control frame is too large.")
            raw = bytes(self.buffer[:boundary])
            del self.buffer[:boundary + 1]
            try:
                value = json.loads(raw, object_pairs_hook=_unique,
                                   parse_constant=lambda _: (_ for _ in ()).throw(ProtocolError("Nonfinite JSON value.")))
            except (ValueError, UnicodeError, RecursionError) as error:
                raise ProtocolError("Malformed AFP control frame.") from error
            results.append(validate(value))
        if len(self.buffer) > MAX_FRAME:
            raise ProtocolError("AFP control frame is too large.")
        return results
