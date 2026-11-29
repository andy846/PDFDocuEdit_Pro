"""Page-level Media queries over the engine's existing preflight results."""
import re

MEDIA_BATCH = 100

CALL_TRAY_STATUS = {"declared": "Declared", "not_declared": "Not declared", "unresolved": "Undetermined",
                    "conflict": "Conflicting selectors"}


def selector_label(values):
    return ", ".join(f"{value} (0x{value:02X})" for value in values)


def media_row(page):
    requested, resolved = page["requested"], page["resolved"]
    sides = resolved.get("duplex")
    sides_label = sides
    if sides in (None, "unknown"):
        sides = requested.get("duplex")
        sides_label = f"{sides} (AFP request)" if sides not in (None, "unknown") else sides
    definition = requested.get("form_map")
    source = {"document": "Embedded", "external_form_def": "External"}.get(requested.get("definition_source"))
    if definition and source:
        definition = f"{definition} ({source})"
    selectors = requested.get("call_tray_selectors", [])
    status = requested.get("call_tray_status")
    selector_status = CALL_TRAY_STATUS.get(status, "Undetermined")
    label = selector_label(selectors)
    if label and status != "declared":
        label = f"{selector_status} · {label}"
    return {
        "page_number": page["page_number"], "medium_map": page["medium_map"],
        "stock": resolved["stock_name"], "tray": resolved["tray"], "sides": sides, "sides_label": sides_label,
        "status": page["status"], "form_def": definition or source,
        "call_tray": label or selector_status, "call_tray_selectors": selectors,
        "call_tray_status": status,
    }


class MediaIndex:
    def __init__(self, preflight, context):
        first = preflight(cursor=0, limit=500)
        total = first["page_total"]
        self.status = first["status"]
        self.rows = []
        for cursor in range(0, total or 0, 500):
            context.progress(cursor / total, "Preparing Media table")
            batch = first if cursor == 0 else preflight(cursor=cursor, limit=500)
            self.rows.extend(media_row(page) for page in batch["pages"])

    def query(self, payload, context):
        offset, anchor, sequence = (payload.get("offset", 0), payload.get("anchor"), payload.get("sequence", 0))
        if (type(offset) is not int or offset < 0 or type(sequence) is not int or sequence < 0
                or (anchor is not None and (type(anchor) is not int or anchor < 1))):
            raise ValueError("Invalid AFP Media page request.")
        filters = payload.get("filters", {})
        if not isinstance(filters, dict) or filters.keys() - {"stock", "tray", "selector", "sides", "unresolved", "unresolved_tray"}:
            raise ValueError("Invalid AFP Media filters.")
        stock, tray = (filters.get(key, "") for key in ("stock", "tray"))
        selector = filters.get("selector", "")
        sides, unresolved = filters.get("sides", ""), filters.get("unresolved", False)
        unresolved_tray = filters.get("unresolved_tray", False)
        if (not all(isinstance(value, str) and len(value) <= 120 for value in (stock, tray))
                or sides not in ("", "simplex", "duplex", "unknown") or type(unresolved) is not bool
                or type(unresolved_tray) is not bool):
            raise ValueError("Invalid AFP Media filters.")
        stock, tray = stock.casefold(), tray.casefold()
        selector = parse_selector(selector)
        matches = []
        anchor_position = None
        for index, row in enumerate(self.rows):
            if index % 500 == 0:
                context.check_cancelled()
            mode = row["sides"] or "unknown"
            if mode.startswith("duplex"):
                mode = "duplex"
            if (stock not in (row["stock"] or "").casefold() or tray not in (row["tray"] or "").casefold()
                    or (selector is not None and selector not in row["call_tray_selectors"])
                    or (sides and mode != sides)
                    or (unresolved and row["status"] != "unresolved")
                    or (unresolved_tray and row["call_tray_status"] not in {"unresolved", "conflict"})):
                continue
            if row["page_number"] == anchor:
                anchor_position = len(matches)
            matches.append(row)
        if anchor_position is not None:
            offset = anchor_position // MEDIA_BATCH * MEDIA_BATCH
        offset = min(offset, (max(0, len(matches) - 1) // MEDIA_BATCH) * MEDIA_BATCH)
        return {"rows": matches[offset:offset + MEDIA_BATCH], "offset": offset, "matched": len(matches),
                "total": len(self.rows), "status": self.status, "sequence": sequence,
                "anchor_filtered": anchor is not None and anchor_position is None}


def parse_selector(text):
    if text == "":
        return None
    if isinstance(text, str) and re.fullmatch(r"(?:[0-9]{1,3}|0[xX][0-9a-fA-F]{1,2})", text):
        value = int(text, 16 if text.lower().startswith("0x") else 10)
        if value <= 255:
            return value
    raise ValueError("Enter a CALL TRAY value from 0 to 255 or in hexadecimal (for example, 0x03).")
