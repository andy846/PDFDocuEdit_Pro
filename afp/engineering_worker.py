"""AFP Engineering operations executed by the private worker."""

import json
import os

from .artifacts import MAX_NATIVE_AFP_BYTES, artifact
from .contracts import DOCUMENT_EDITS, PAIRED_EDITS
from .snapshot import Snapshot


def engineering_operation(service, handle, root, operation, payload, context, state):
    from afpstudio.engineering.organizer import Organizer, OrganizerError, resource_inventory

    opened = service._state(handle)
    document = opened.document
    if handle.diagnostic_only:
        raise OrganizerError("Engineering requires explicitly paginated AFP.")
    if operation == "resource_inventory":
        cursor = payload.get("cursor", 0)
        if type(cursor) is not int or cursor < 0:
            raise OrganizerError("Use a valid resource cursor.")
        if "resources" not in state:
            state["resources"] = resource_inventory(document, context)
        resources, coverage = state["resources"]
        query = payload.get("resource", "")
        if not isinstance(query, str) or len(query) > 256:
            raise OrganizerError("Use a valid resource search.")
        if query:
            resources = [item for item in resources if any(query.casefold() in str(item.get(key, "")).casefold()
                         for key in ("kind", "name", "role", "status", "code"))]
        end = cursor + 100
        return {"items": resources[cursor:end], "next_cursor": end if end < len(resources) else None,
                "total": len(resources), "coverage": coverage}

    kind = payload.get("kind", "groups")
    if not isinstance(kind, str) or kind not in DOCUMENT_EDITS | PAIRED_EDITS | {"groups"}:
        raise OrganizerError("Select a supported engineering operation.")
    if "organizer" not in state:
        state["organizer"] = Organizer(document, context, opened.settings_fingerprint)
    organizer = state["organizer"]
    if operation == "engineering_groups":
        if kind in DOCUMENT_EDITS:
            cursor = payload.get("cursor", 0)
            if type(cursor) is not int or cursor < 0:
                raise OrganizerError("Use a valid Document cursor.")
            rows = organizer.document_rows()
            end = cursor + 100
            return {"items": [row.row() for row in rows[cursor:end]], "total": len(rows),
                    "next_cursor": end if end < len(rows) else None, "complete": organizer.complete,
                    "reason": "", "mode": kind}
        return organizer.page(payload.get("cursor", 0), payload.get("tle", ""), context)

    if kind in PAIRED_EDITS:
        from afpstudio.document_model.model import DocumentStore
        from afpstudio.engineering.paired import pair_plan

        if payload.get("groups") != []:
            raise OrganizerError("Cross-file operations apply to all groups.")
        peer = payload.get("peer")
        store = DocumentStore()
        try:
            path = Snapshot.engineering_peer(root, peer)
            other = store.open(path, check_cancelled=context.check_cancelled, require_explicit_pages=True)
        except (ValueError, OSError) as exc:
            raise OrganizerError("Reopen a standard AFP in another tab without external FormDefs.") from exc
        try:
            if other.preflight.file_digest != peer["sha256"]:
                raise OrganizerError("The second AFP changed. Reopen it and review again.")
            other.renderer.codepage = organizer.codec
            right = Organizer(other, context)
            name = payload.get("medium_map" if kind == "replace" else "resource_name")
            plan = pair_plan(organizer, right, kind, name, context)
            return _deliver(handle, root, operation, payload, context, organizer, plan, right)
        finally:
            store.close(other.document_id)
    numbers = payload.get("groups")
    plan = organizer.plan(numbers, context) if kind == "groups" else organizer.document_plan(numbers, kind, context)
    return _deliver(handle, root, operation, payload, context, organizer, plan)


def _deliver(handle, root, operation, payload, context, organizer, plan, right=None):
    from afpstudio.engineering.organizer import OrganizerError

    kind = payload.get("kind", "groups")
    if sum(end - start for start, end in plan.ranges) > MAX_NATIVE_AFP_BYTES:
        raise OrganizerError("The derived AFP exceeds the native output size limit.")

    def source_at(index):
        split = len(organizer.documents) if kind in DOCUMENT_EDITS else len(organizer.groups)
        return right if right and index >= split else organizer

    if operation == "engineering_plan":
        return {"groups": len(plan.groups), "pages": plan.pages, "mode": plan.mode,
                "plan_sha256": plan.digest, "detail": getattr(plan, "detail", ""),
                "preview": [group.row() if kind in DOCUMENT_EDITS else source_at(i).group_row(group)
                            for i, group in enumerate(plan.groups[:100])]}
    if payload.get("plan_sha256") != plan.digest:
        raise OrganizerError("The approved AFP selection changed. Review the plan again.")
    stem = context.request["request_id"]
    afp_path, xlsx_path, json_path = (root / f"{stem}.{ext}" for ext in ("afp", "xlsx", "json"))
    delivered = False
    try:
        if right:
            from afpstudio.engineering.paired import write_pair
            verification = write_pair(organizer, right, plan, afp_path, context)
        else:
            verification = (organizer.write(plan, afp_path, context) if kind == "groups"
                            else organizer.write_document_plan(plan, afp_path, context))
        verification.update(source_sha256=handle.source_sha256, media_mode=plan.mode,
                            production_status="uat_pending")
        _write_report(xlsx_path, plan, verification, context, source_at)
        json_path.write_text(json.dumps(verification, indent=2), encoding="utf-8")
        context.check_cancelled()
        result = {"afp": {"path": afp_path.name, "bytes": verification["bytes"],
                          "sha256": verification["sha256"], "source_sha256": handle.source_sha256},
                  "report": artifact(root, xlsx_path, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                     handle.source_sha256),
                  "verification": artifact(root, json_path, "application/json", handle.source_sha256)}
        delivered = True
        return result
    finally:
        if not delivered:
            for path in (afp_path, xlsx_path, json_path):
                path.unlink(missing_ok=True)


def _write_report(path, plan, verification, context, source_at):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell

    def literal(sheet, value):
        cell = WriteOnlyCell(sheet, value=value)
        cell.data_type = "s"
        return cell

    workbook = Workbook(write_only=True)
    try:
        summary = workbook.create_sheet("Verification")
        summary.append(("Check", "Result"))
        for key, value in verification.items():
            value = ", ".join(map(str, value)) if isinstance(value, list) else value
            summary.append((key, literal(summary, value) if isinstance(value, str) else value))
        unit = "Document" if plan.mode in DOCUMENT_EDITS else "Group"
        mapping = workbook.create_sheet(f"{unit} Mapping")
        mapping.freeze_panes = "A2"
        mapping.append((f"Output {unit}", f"Source {unit}", "Source Offset", "Source First Page", "Source Last Page",
                        "Output First Page", "Output Last Page", "Source SHA-256", "Medium Map", "Sides",
                        "Source IMM Offset", "Source CALL TRAY", "Output CALL TRAY", "Source copy ranges to tray", "Copies"))
        start = 1
        for i, row in enumerate(plan.groups, 1):
            context.check_cancelled()
            end = start + row.last - row.first
            source = source_at(i-1)
            media = source.group_row(row) if unit == "Group" else {}
            selector = media.get("selectors")
            target = verification.get("new_selector") if plan.mode == "replace" and (
                media.get("medium_map") == verification["medium_map"]) else selector
            mapping.append((i, row.number, row.offset, row.first, row.last, start, end, source.source_digest,
                            literal(mapping, media["medium_map"]) if media else None, media.get("sides"),
                            media.get("imm_offset"), selector, target, media.get("copy_trays"), media.get("copies")))
            start = end + 1
        context.check_cancelled()
        workbook.save(path)
    finally:
        for sheet in workbook.worksheets:
            if not sheet.closed:
                sheet.close()
            if sheet._writer is not None and os.path.isfile(sheet._writer.out):
                sheet._writer.cleanup()
        workbook.close()
