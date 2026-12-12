"""Private worker bootstrap. Admission precedes every AFP engine import."""
from __future__ import annotations

import contextlib
import json
import shutil
import sys
import time
from copy import copy
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path

from .artifacts import MAX_PDF_BYTES, artifact, discard_export_artifact, discard_pdf_artifact, pdf_artifact
from .contracts import (
    ENGINEERING_OPERATIONS,
    MAX_FRAME,
    PDF_OPERATIONS,
    RENDER_OPERATIONS,
    SEARCH_OPERATIONS,
    TEXT_SEARCH_RESULT_LIMIT,
    FrameDecoder,
    ProtocolError,
    encode,
    envelope,
    validate,
)
from .snapshot import local_file, no_reparse, source_path


def require_access():
    from auth.config import configuration
    from auth.guard import require_worker_access
    config = configuration()
    if getattr(sys, "frozen", False) and config is None:
        raise SystemExit("AFP private worker authentication configuration is missing.")
    require_worker_access()


class Cancelled(Exception):
    pass


class Context:
    def __init__(self, root, request, output):
        self.cancel_path = root / (request["request_id"] + ".cancel")
        self.request = request
        self.output = output
        self.deadline = time.monotonic() + 900
        self.last_progress = 0.0
        self.committed = False

    def check_cancelled(self):
        if self.committed:
            return
        if self.cancel_path.exists():
            raise Cancelled("AFP task cancelled.")
        if time.monotonic() >= self.deadline:
            raise TimeoutError("AFP task exceeded its deadline.")

    def send(self, kind, payload):
        request = self.request
        operation = request["operation"]
        pages = payload.get("pages", []) if kind == "result" and operation in {"preflight", "recheck", "profile"} else []
        for page in pages:
            page["requested"].pop("call_tray_evidence", None)
        message = envelope(request["session_id"], request["generation"], request["source_sha256"],
                           operation, payload, request_id=request["request_id"], kind=kind)
        try:
            encoded = encode(message)
        except ProtocolError:
            if not pages:
                raise
            # Retain the legacy preflight page window. Explicit Media queries can
            # fetch selector metadata without packing the production findings.
            for page in pages:
                page["requested"].pop("call_tray_selectors", None)
                page["requested"].pop("call_tray_status", None)
            encoded = encode(message)
        self.output.write(encoded)
        self.output.flush()

    def progress(self, fraction, message=""):
        self.check_cancelled()
        now = time.monotonic()
        if now - self.last_progress >= .1 or fraction >= 1:
            self.send("progress", {"fraction": max(0.0, min(1.0, fraction)), "message": message[:160]})
            self.last_progress = now
            if self.request["operation"] == "batch_pdf_render":
                self.deadline = now + 900

    def publish(self, action):
        self.check_cancelled()
        action()
        self.committed = True


def _validate_profile_for_document(service, handle, profile, context):
    # The pinned headless service assigns a fresh preflight report and profile
    # metadata to its session. Share the read-only index and parser for this
    # trial, but keep those assignments off the active session and its report.
    current = service._state(handle)
    trial = copy(service)
    trial._opened = {handle.document_id: replace(current, document=copy(current.document))}
    trial.set_profile(handle, profile, context)


def _render_print_selection(service, handle, path, pages, limit, context):
    from afpstudio.engineering.inline_fonts import InlineFonts
    from afpstudio.engineering.pdf_export import PdfExportError, export_pdf
    from afpstudio.viewer.renderer import PageResourceCache

    document = service._state(handle).document
    if handle.diagnostic_only or document.index.page_count != document.page_count:
        raise PdfExportError("Complete, explicitly bracketed AFP pages are required.", code="production_layout")
    fonts = InlineFonts(document.path, document.index, context.check_cancelled)
    resources = PageResourceCache(document.path, document.index, inline_fonts=fonts)
    result = export_pdf(
        document, path, pages, dpi=300, strict=True, standalone=True, max_bytes=limit,
        render_page=lambda page: document.page_svg(page, resources=resources),
        check_cancelled=context.check_cancelled,
        progress=lambda progress: context.progress(progress, "Rendering selected AFP pages"),
        diagnostic_progress=lambda progress: context.progress(progress, "Checking AFP font findings"),
    )
    service._state(handle)
    return result


def dispatch(service, handle, root, request, context, state):
    # This function is reached only after admission and the first input frame.
    from afpstudio.printer_profiles.schema import validate_profile
    from afpstudio.services.contracts import OpenOptions, RenderRequest, SourceSnapshot

    payload, operation = request["payload"], request["operation"]
    if operation == "open":
        if handle is not None:
            raise ValueError("One AFP source per worker is allowed.")
        definitions = payload.get("form_defs", [])
        if not isinstance(definitions, list) or len(definitions) > 16:
            raise ValueError("At most sixteen staged FormDefs are allowed.")
        paths = []
        for relative in definitions:
            if not isinstance(relative, str) or Path(relative).name != relative or ":" in relative or "\\" in relative:
                raise ValueError("Use session-local FormDefs.")
            paths.append(local_file(root / relative))
        profile = validate_profile(payload["profile"]) if payload.get("profile") is not None else None
        input_format = payload.get("input_format", "standard")
        if input_format == "auto":
            from .batch_report import detect_format
            input_format = detect_format(local_file(root / "source.afp"))
        options = OpenOptions(input_format=input_format,
                              codepage=payload.get("codepage", "cp500"), profile=profile, form_defs=tuple(paths))
        original = source_path(payload["original_path"]) if payload.get("original_path") is not None else None
        handle = service.open_source(SourceSnapshot(local_file(root / "source.afp"), request["source_sha256"], original), options, context)
        state["profile"] = profile
        native_engineering = find_spec("afpstudio.engineering.organizer") is not None
        return handle, {**handle.as_dict(), "native_engineering": native_engineering}
    if handle is None:
        raise ValueError("Open the AFP source before submitting another operation.")
    if operation == "fields":
        result = service.inspect_fields(handle, cursor=payload.get("cursor", 0), limit=payload.get("limit", 100),
                                        page_index0=payload.get("page_index0"))
        result["page_index0"] = payload.get("page_index0")
    elif operation in ENGINEERING_OPERATIONS:
        from .engineering_worker import engineering_operation

        result = engineering_operation(service, handle, root, operation, payload, context, state)
    elif operation in RENDER_OPERATIONS:
        from .renderer_quality import PREVIEW_DPI

        requested = RenderRequest(payload.get("dpi", 96)).dpi
        if operation == "capture_preview" and requested != 300:
            raise ValueError("QC captures require exactly 300 DPI.")
        candidates = ((requested,) if operation == "capture_preview" else
                      (requested, *(dpi for dpi in reversed(PREVIEW_DPI) if dpi < requested)))
        for dpi in candidates:
            try:
                rendered = service.render_page(handle, payload.get("page_index0"), RenderRequest(dpi), context)
                break
            except ValueError as error:
                if getattr(error, "code", None) != "page_too_large" or dpi == candidates[-1]:
                    raise
        path = root / (request["request_id"] + ".png")
        path.write_bytes(rendered.png)
        result = {"artifact": artifact(root, path, "image/png", handle.source_sha256),
                  "width": rendered.width, "height": rendered.height, "page_index0": rendered.page_index0, "dpi": dpi,
                  "issues": list(rendered.issues), "preview_status": rendered.preview_status, "fidelity": rendered.fidelity,
                  "page_size_mm": getattr(rendered, "page_size_mm", None)}
    elif operation == "preflight":
        result = service.preflight(handle, cursor=payload.get("cursor", 0), limit=payload.get("limit", 100))
    elif operation == "recheck":
        context.progress(0, "Rechecking AFP media and resources")
        state.pop("media", None)
        state.pop("organizer", None)
        state.pop("resources", None)
        result = service.set_profile(handle, state["profile"], context)
    elif operation == "media":
        from .media import MediaIndex

        if handle.diagnostic_only:
            raise ValueError("Media preflight needs an explicitly paginated document.")
        if "media" in state:
            # The engine checks all staged source signatures during inspection.
            try:
                service.inspect_fields(handle, limit=1)
            except Exception:
                state.pop("media", None)
                raise
        else:
            state["media"] = MediaIndex(lambda **window: service.preflight(handle, **window), context)
        result = state["media"].query(payload, context)
    elif operation == "media_definitions":
        from .media import media_row

        cursor = payload.get("cursor", 0)
        number = payload.get("page")
        if type(number) is not int or handle.diagnostic_only or not 1 <= number <= handle.page_count:
            raise ValueError("Select a source page for CALL TRAY details.")
        result = {**service.call_tray_definitions(handle, cursor=cursor, limit=50), "cursor": cursor}
        page = service.preflight(handle, cursor=number - 1, limit=1)["pages"][0]
        result["page"] = media_row(page)
        result["page_evidence"] = page["requested"]["call_tray_evidence"]
    elif operation == "sheet_preview":
        from .media import media_row

        result = service.sheet_preview(handle, payload.get("page"), context=context)
        if result["eligible"]:
            for key in ("front_media", "back_media"):
                record = result[key]
                if record:
                    requested_media = record["requested"]
                    width, height = requested_media["medium_width_mm"], requested_media["medium_height_mm"]
                    result[key] = {**media_row(record), "paper": f"{width:.1f} × {height:.1f} mm"}
    elif operation == "resource_details":
        result = service.resource_details(handle, page=payload.get("page"), cursor=payload.get("cursor", 0), context=context)
    elif operation == "batch_summary":
        cursor = payload.get("cursor", 0)
        if type(cursor) is not int or cursor < 0:
            raise ValueError("Select a valid batch statistics window.")
        if "batch_summary" not in state:
            state["batch_summary"] = service.batch_summary(handle, context=context)
        summary = state["batch_summary"]
        media = summary["media"]
        limit = cursor + 100
        result = {**summary, "media": media[cursor:limit], "cursor": cursor,
                  "next_cursor": limit if limit < len(media) else None}
    elif operation == "batch_pdf_plan":
        plan = service.production_pdf_plan(handle, context)
        path = root / (request["request_id"] + ".json")
        path.write_text(json.dumps(plan, ensure_ascii=True, separators=(",", ":"), allow_nan=False), encoding="utf-8")
        state["batch_pdf_plan"] = plan
        result = {"artifact": artifact(root, path, "application/json", handle.source_sha256)}
    elif operation in {"batch_pdf_render", "print_pdf_render"}:
        limit = payload.get("max_bytes")
        printing = operation == "print_pdf_render"
        pdf_only = printing or payload.get("pdf_only", False)
        if type(limit) is not int or not 1 <= limit <= MAX_PDF_BYTES or type(pdf_only) is not bool:
            raise ValueError("Select a valid AFP PDF export mode and file size limit.")
        if not pdf_only and "batch_pdf_plan" not in state:
            raise ValueError("A verified page plan is required for PDF and JDF output.")
        if shutil.disk_usage(root).free < min(limit, 16 * 1024 * 1024):
            raise OSError("Insufficient space for the staged AFP PDF.")
        path = root / (request["request_id"] + ".pdf")
        plan = None if printing else state.pop("batch_pdf_plan", None)
        pages = payload.get("pages") if printing else None
        if pages is None:
            report = service.production_pdf_render(handle, path, None if pdf_only else plan, limit, context)
        else:
            report = _render_print_selection(service, handle, path, pages, limit, context)
        context.progress(1, "Checking rendered PDF integrity")
        result = {"artifact": pdf_artifact(root, path, handle.source_sha256, context.check_cancelled, limit),
                  "page_count": report["page_count"], "dpi": report["dpi"]}
        if pdf_only:
            result["text_mapping_pages"] = len(report["warning_pages"])
    elif operation == "statistics":
        result = service.statistics(handle)
    elif operation == "search":
        cursor = payload.get("cursor", 0)
        limit = payload.get("limit", TEXT_SEARCH_RESULT_LIMIT)
        if type(cursor) is not int or cursor < 0:
            raise ValueError("Invalid AFP text search cursor.")
        if type(limit) is not int or not 1 <= limit <= TEXT_SEARCH_RESULT_LIMIT:
            raise ValueError("Invalid AFP text search result limit.")
        result = service.search(handle, payload.get("query"), context=context, include_groups=True, cursor=cursor, limit=limit)
    elif operation == "search_index":
        result = service.search_index(handle, payload.get("query", ""), kind=payload.get("kind", "all"),
                                      codec=payload.get("codec"), cursor=payload.get("cursor", 0),
                                      tag_name=payload.get("tag_name", ""), tag_value=payload.get("tag_value", ""),
                                      context=context)
    elif operation == "navigate_index":
        result = service.navigate_index(handle, parent=payload.get("parent"), cursor=payload.get("cursor", 0),
                                        page=payload.get("page"), context=context)
    elif operation == "page_context":
        from .media import media_row

        page = payload.get("page")
        if type(page) is not int or handle.diagnostic_only or not 1 <= page <= handle.page_count:
            raise ValueError("Select a source page.")
        entry = service.preflight(handle, cursor=page - 1, limit=1)["pages"]
        requested = entry[0]["requested"] if entry else {}
        result = {"page": page, "media": media_row(entry[0]) if entry else None,
                  "page_size_mm": [requested.get("page_width_mm"), requested.get("page_height_mm")],
                  "group": service.index_page_group(handle, page, context=context)}
    elif operation == "index_tag_details":
        result = service.index_tag_details(handle, payload.get("offset"), cursor=payload.get("cursor", 0), context=context)
    elif operation == "profile":
        profile = validate_profile(payload["profile"]) if payload.get("profile") is not None else None
        if payload.get("save") is True and profile is not None:
            from afpstudio.printer_profiles.store import ProfileStore
            _validate_profile_for_document(service, handle, profile, context)
            name = request["request_id"]
            path = root / (name + ".json")
            ProfileStore(root).save(name, profile.as_dict())
            try:
                context.check_cancelled()
                result = {"profile_name": profile.name,
                          "profile_artifact": artifact(root, path, "application/json", handle.source_sha256)}
            except Exception:
                discard_export_artifact(root, {"path": path.name, "source_sha256": handle.source_sha256}, handle.source_sha256)
                raise
        else:
            state.pop("media", None)
            state.pop("organizer", None)
            state.pop("resources", None)
            result = service.set_profile(handle, profile, context)
            state["profile"] = profile
    elif operation == "report":
        fmt = payload.get("format")
        if fmt not in ("csv", "xlsx"):
            raise ValueError("Select CSV or Excel report.")
        path = root / (request["request_id"] + "." + fmt)
        service.export_report(handle, path, fmt, context=context)
        try:
            result = {"artifact": artifact(root, path, "text/csv" if fmt == "csv" else
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", handle.source_sha256)}
        except Exception:
            discard_export_artifact(root, {"path": path.name, "source_sha256": handle.source_sha256}, handle.source_sha256)
            raise
    elif operation == "close":
        service.close(handle)
        return None, {"closed": True}
    else:
        raise ProtocolError("Unsupported AFP request.")
    return handle, result


def run(root, session_id, source_sha256, input_stream, output_stream):
    root = no_reparse(root)
    service, handle = None, None
    state = {}
    decoder = FrameDecoder()
    try:
        while raw := input_stream.readline(MAX_FRAME + 2):
            frames = decoder.feed(raw)
            if not frames:
                raise ProtocolError("Truncated AFP request.")
            request = validate(frames[0], session_id=session_id, generation=0, source_sha256=source_sha256)
            if request["kind"] != "request":
                raise ProtocolError("Worker accepts requests only.")
            context = Context(root, request, output_stream)
            print_delivered = False
            try:
                context.check_cancelled()
                if service is None:
                    require_access()
                    # Legacy diagnostic prints must never corrupt the control pipe.
                    with contextlib.redirect_stdout(sys.stderr):
                        from afpstudio.services.documents import DocumentService
                        service = DocumentService()
                with contextlib.redirect_stdout(sys.stderr):
                    handle, result = dispatch(service, handle, root, request, context, state)
                if request["operation"] in {"recheck", "media", "media_definitions", "batch_summary"} | (
                    SEARCH_OPERATIONS | PDF_OPERATIONS | ENGINEERING_OPERATIONS
                ):
                    context.check_cancelled()
                context.send("result", result)
                print_delivered = True
                if request["operation"] == "close":
                    return 0
            except (Cancelled, TimeoutError) as error:
                context.send("error", {"code": "cancelled" if isinstance(error, Cancelled) else "timeout",
                                       "message": str(error)})
            except Exception as error:
                # Error details can contain document text or paths; expose a safe category.
                if request["operation"] in ENGINEERING_OPERATIONS:
                    from afpstudio.engineering.organizer import OrganizerError

                    if isinstance(error, OrganizerError):
                        context.send("error", {"code": "engineering_blocked", "message": str(error)})
                        continue
                messages = {
                    "unknown_geometry": "Page dimensions are unavailable. Check the page descriptor and external FormDefs.",
                    "page_too_large": "The page exceeds the supported preview dimensions.",
                    "invalid_svg": "The generated preview could not pass SVG safety validation.",
                }
                code = getattr(error, "code", None)
                if request["operation"] in PDF_OPERATIONS:
                    from afpstudio.engineering.pdf_export import PdfExportError

                    if isinstance(error, PdfExportError):
                        page = error.details.get("page")
                        issues = error.details.get("issues", ())
                        issue = next((item["code"] for item in issues if item.get("impact") == "omission"),
                                     next(iter(issues), {}).get("code"))
                        issue = issue if issue and issue.isascii() and issue.replace("_", "").isalnum() else ""
                        message = {
                            "CID_GLYPH_NOT_MAPPED": "The embedded AFP font has no glyph mapping for a source character. Use Preview findings to identify the code point.",
                            "GLYPH_NOT_RENDERED": "An AFP character shape could not be drawn. Check the source font resources.",
                            "TEXT_NOT_FULLY_RENDERED": "Some AFP text could not be decoded. Check the source font and code-page resources.",
                            "TRUETYPE_FONT_NOT_VERIFIED": "The source TrueType font cannot be verified for PDF output. Use Preview findings to inspect this page.",
                            "EMBEDDED_GLYPH_TEXT_MAPPING_UNAVAILABLE": "The rendered glyphs have no verified Unicode mapping.",
                        }.get(issue, str(error))
                        if page:
                            message = f"Page {page}: {message}"
                        if issue:
                            message += f" ({issue})"
                        if ranges := error.details.get("font_page_ranges"):
                            count = error.details["font_page_count"]
                            message += f" · {count:,} page(s) with font or text findings: {ranges}"
                        context.send("error", {"code": error.code, "message": message})
                        continue
                    if isinstance(error, OSError):
                        context.send("error", {"code": "output_failed",
                                              "message": "Cannot stage the PDF. Check local storage space and permissions."})
                        continue
                if not isinstance(code, str) or code not in messages:
                    code = "engine_error"
                message = messages.get(code, type(error).__name__ +
                    ": AFP operation failed; check input format, source structure and resources.")
                context.send("error", {"code": code, "message": message})
            finally:
                if request["operation"] == "engineering_export" and not print_delivered:
                    for extension in ("afp", "xlsx", "json"):
                        (root / (request["request_id"] + "." + extension)).unlink(missing_ok=True)
                if request["operation"] == "print_pdf_render" and not print_delivered:
                    discard_pdf_artifact(root, {"path": request["request_id"] + ".pdf",
                                                "source_sha256": request["source_sha256"]}, request["source_sha256"])
        return 0
    except (ValueError, OSError):
        return 2
    finally:
        if service is not None and handle is not None:
            service.close(handle)


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3:
        return 2
    return run(Path(args[0]), args[1], args[2], sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    raise SystemExit(main())
