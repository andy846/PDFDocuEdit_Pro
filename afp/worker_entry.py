"""Private worker bootstrap. Admission precedes every AFP engine import."""
from __future__ import annotations

import contextlib
import sys
import time
from pathlib import Path

from .artifacts import artifact
from .contracts import MAX_FRAME, FrameDecoder, ProtocolError, encode, envelope, validate
from .snapshot import local_file, no_reparse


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
        self.output.write(encode(envelope(request["session_id"], request["generation"], request["source_sha256"],
            request["operation"], payload, request_id=request["request_id"], kind=kind)))
        self.output.flush()

    def progress(self, fraction, message=""):
        self.check_cancelled()
        now = time.monotonic()
        if now - self.last_progress >= .1 or fraction >= 1:
            self.send("progress", {"fraction": max(0.0, min(1.0, fraction)), "message": message[:160]})
            self.last_progress = now

    def publish(self, action):
        self.check_cancelled()
        action()
        self.committed = True


def dispatch(service, handle, root, request, context):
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
        options = OpenOptions(input_format=payload.get("input_format", "standard"),
                              codepage=payload.get("codepage", "cp500"), profile=profile, form_defs=tuple(paths))
        original = local_file(payload["original_path"]) if payload.get("original_path") is not None else None
        handle = service.open_source(SourceSnapshot(local_file(root / "source.afp"), request["source_sha256"], original), options, context)
        return handle, handle.as_dict()
    if handle is None:
        raise ValueError("Open the AFP source before submitting another operation.")
    if operation == "fields":
        result = service.inspect_fields(handle, cursor=payload.get("cursor", 0), limit=payload.get("limit", 100),
                                        page_index0=payload.get("page_index0"))
        result["page_index0"] = payload.get("page_index0")
    elif operation == "render":
        rendered = service.render_page(handle, payload.get("page_index0"), RenderRequest(payload.get("dpi", 96)), context)
        path = root / (request["request_id"] + ".png")
        path.write_bytes(rendered.png)
        result = {"artifact": artifact(root, path, "image/png", handle.source_sha256),
                  "width": rendered.width, "height": rendered.height, "page_index0": rendered.page_index0,
                  "issues": list(rendered.issues), "preview_status": rendered.preview_status, "fidelity": rendered.fidelity}
    elif operation == "preflight":
        result = service.preflight(handle, cursor=payload.get("cursor", 0), limit=payload.get("limit", 100))
    elif operation == "statistics":
        result = service.statistics(handle)
    elif operation == "search":
        result = service.search(handle, payload.get("query"), context=context)
    elif operation == "profile":
        profile = validate_profile(payload["profile"]) if payload.get("profile") is not None else None
        result = service.set_profile(handle, profile, context)
        if payload.get("save") is True and profile is not None:
            from afpstudio.printer_profiles.store import ProfileStore
            directory = no_reparse(root / "profiles")
            ProfileStore(directory).save("active", profile.as_dict())
            result["profile_artifact"] = artifact(root, directory / "active.json", "application/json", handle.source_sha256)
    elif operation == "report":
        fmt = payload.get("format")
        if fmt not in ("csv", "xlsx"):
            raise ValueError("Select CSV or Excel report.")
        path = root / (request["request_id"] + "." + fmt)
        service.export_report(handle, path, fmt, context=context)
        result = {"artifact": artifact(root, path, "text/csv" if fmt == "csv" else
                  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", handle.source_sha256)}
    elif operation == "close":
        service.close(handle)
        return None, {"closed": True}
    else:
        raise ProtocolError("Unsupported AFP request.")
    return handle, result


def run(root, session_id, source_sha256, input_stream, output_stream):
    root = no_reparse(root)
    service, handle = None, None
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
            try:
                context.check_cancelled()
                if service is None:
                    require_access()
                    # Legacy diagnostic prints must never corrupt the control pipe.
                    with contextlib.redirect_stdout(sys.stderr):
                        from afpstudio.services.documents import DocumentService
                        service = DocumentService()
                with contextlib.redirect_stdout(sys.stderr):
                    handle, result = dispatch(service, handle, root, request, context)
                context.send("result", result)
                if request["operation"] == "close":
                    return 0
            except (Cancelled, TimeoutError) as error:
                context.send("error", {"code": "cancelled" if isinstance(error, Cancelled) else "timeout",
                                       "message": str(error)})
            except Exception as error:
                # Error details can contain document text or paths; expose a safe category.
                messages = {
                    "unknown_geometry": "Page dimensions are unavailable. Check the page descriptor and external FormDefs.",
                    "page_too_large": "The page exceeds the supported preview dimensions.",
                    "invalid_svg": "The generated preview could not pass SVG safety validation.",
                }
                code = getattr(error, "code", None)
                if not isinstance(code, str) or code not in messages:
                    code = "engine_error"
                message = messages.get(code, type(error).__name__ +
                    ": AFP operation failed; check input format, source structure and resources.")
                context.send("error", {"code": code, "message": message})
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
