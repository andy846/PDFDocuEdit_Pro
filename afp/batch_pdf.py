"""AFP-to-PDF proof profiles, page reconciliation and offline package assembly."""
from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from composition.media.model import MediaSpec, PrinterProfile
from composition.media.ticket import export_rows

from .artifacts import MAX_PDF_BYTES, copy_pdf_artifact, pdf_artifact_path, pdf_digest, read_artifact
from .snapshot import local_file, no_reparse

CONVERTER = "afp-pdf-rgb300-v1"
RENDERING = "300dpi-lossless-rgb"
MAX_PROFILE_BYTES = 256 * 1024
DIMENSION_TOLERANCE_MM = .25
MODES = ("simplex", "duplex-long-edge", "duplex-short-edge")


class ProofBlocked(ValueError):
    """The job does not meet the supported production proof rules."""


@dataclass(frozen=True)
class ProofQualification:
    mode: str
    binding_edge: str | None
    stock_ids: frozenset
    reference: str


@dataclass(frozen=True)
class ProofProfile:
    media: MediaSpec
    stocks: dict
    catalog_revision: str
    max_bytes: int
    sha256: str
    qualification: ProofQualification | None
    converter: str = CONVERTER

    def proof_for(self, mode, binding_edge, stock_ids):
        proof = self.qualification
        if proof and (proof.mode, proof.binding_edge) == (mode, binding_edge) and stock_ids <= proof.stock_ids:
            return proof.reference
        return ""


def _strict_pairs(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise ValueError("Duplicate keys in AFP proof JSON.")
    return values


def _label(value, field, *, required=True, limit=100):
    if (not isinstance(value, str) or (required and not value)
            or value != value.strip() or len(value) > limit or any(not char.isprintable() for char in value)):
        raise ValueError(f"Enter a valid {field}.")
    return value


def load_profile(path):
    with local_file(path).open("rb") as stream:
        raw = stream.read(MAX_PROFILE_BYTES + 1)
    if len(raw) > MAX_PROFILE_BYTES:
        raise ValueError("The AFP proof profile exceeds 256 KiB.")
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_strict_pairs)
    allowed = {"schema", "family", "controller_version", "catalog_revision", "rendering", "stocks",
               "max_pdf_bytes", "max_ticket_bytes", "qualification"}
    if (not isinstance(data, dict) or set(data) - allowed
            or type(data.get("schema")) is not int or data["schema"] != 1):
        raise ValueError("Invalid AFP proof profile schema.")
    if data.get("rendering") != RENDERING:
        raise ValueError("This converter requires jobs approved for 300 DPI lossless RGB.")
    family = data.get("family")
    if family not in ("vp6000", "i300"):
        raise ValueError("Select a varioPRINT 6000 or i300 profile.")
    controller = _label(data.get("controller_version"), "PRISMAsync controller version")
    catalog = _label(data.get("catalog_revision"), "Media Catalog revision")
    limit = data.get("max_pdf_bytes", MAX_PDF_BYTES)
    if type(limit) is not int or not 1 <= limit <= MAX_PDF_BYTES:
        raise ValueError("Invalid PDF size limit. The system maximum is 2 GB.")
    entries = data.get("stocks")
    if not isinstance(entries, list) or not 1 <= len(entries) <= 100:
        raise ValueError("Configure between one and 100 AFP stock mappings.")
    stocks, mappings, device_trays = {}, {}, {}
    media = MediaSpec(enabled=True)
    for number, entry in enumerate(entries, 1):
        allowed = {"form_def", "medium_map", "call_tray", "media_type", "tray", "catalog_name", "catalog_id",
                   "width_mm", "height_mm", "weight_gsm", "preprinted"}
        if not isinstance(entry, dict) or set(entry) - allowed:
            raise ValueError(f"Invalid stock mapping {number}.")
        key = _media_key(entry)
        if key in stocks:
            raise ValueError(f"Duplicate FormDef / Medium Map / CALL TRAY / Media Type in stock mapping {number}.")
        tray = _label(entry.get("tray"), "physical tray")
        name = _label(entry.get("catalog_name", ""), "Media Catalog name", required=False, limit=40)
        catalog_id = _label(entry.get("catalog_id", ""), "Media Catalog ID", required=False, limit=40)
        if not name and not catalog_id:
            raise ValueError(f"Stock mapping {number} needs a Media Catalog name or ID.")
        stock_id = f"stock_{number}"
        width, height, weight = (entry.get(field) for field in ("width_mm", "height_mm", "weight_gsm"))
        device_tray = (tray, width, height, weight)
        # A Catalog identifier cannot program two different physical trays.
        for kind, value in (("id", catalog_id), ("name", name)):
            if value and device_trays.setdefault((kind, value), device_tray) != device_tray:
                raise ValueError("A Media Catalog item maps to conflicting tray or paper settings.")
        stock = {"id": stock_id, "name": name or catalog_id, "width_mm": width, "height_mm": height,
                 "weight_gsm": weight, "preprinted": entry.get("preprinted", False)}
        stocks[key] = stock, tray
        media.stocks.append(stock)
        mappings[stock_id] = {"name": name, "catalog_id": catalog_id}
    device = PrinterProfile(family=family, controller_version=controller, mappings=mappings,
                            resolution_dpi=300, max_ticket_bytes=data.get("max_ticket_bytes", 1_048_576))
    media.printer_profile = vars(device)
    media.validate()
    recorded = data.pop("qualification", None)
    fingerprint = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=True, allow_nan=False,
                                            separators=(",", ":")).encode()).hexdigest()
    qualification = None
    if recorded is not None:
        fields = {"profile_sha256", "converter", "proof_reference", "mode", "binding_edge", "stock_ids"}
        if not isinstance(recorded, dict) or set(recorded) != fields:
            raise ValueError("Invalid AFP device qualification record.")
        reference = _label(recorded["proof_reference"], "device proof reference", limit=200)
        mode, edge, ids = recorded["mode"], recorded["binding_edge"], recorded["stock_ids"]
        if (mode not in MODES or edge not in ((None,) if mode == "simplex" else ("Top", "Left"))
                or not isinstance(ids, list) or not 1 <= len(ids) <= 100
                or any(not isinstance(id_, str) or not re.fullmatch(r"stock_[1-9]\d{0,2}", id_) for id_ in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError("Invalid proof mode, binding edge or stock IDs.")
        if (recorded["profile_sha256"] == fingerprint and recorded["converter"] == CONVERTER
                and set(ids) <= mappings.keys()):
            qualification = ProofQualification(mode, edge, frozenset(ids), reference)
    return ProofProfile(media, stocks, catalog, limit, fingerprint, qualification)


def _media_key(item):
    form = _label(item.get("form_def", ""), "FormDef name", required=False)
    medium = _label(item.get("medium_map"), "Medium Map name")
    media_type = _label(item.get("media_type", ""), "Media Type", required=False)
    selector = item.get("call_tray")
    if selector is None and not media_type or selector is not None and (type(selector) is not int or not 1 <= selector <= 255):
        raise ValueError("Configure the AFP CALL TRAY selector or the declared Media Type.")
    return form, medium, selector, media_type


def resolve_plan(snapshot, reference, profile, check):
    plan = json.loads(read_artifact(snapshot.directory, reference, snapshot.sha256, max_bytes=32 * 1024 * 1024))
    if not isinstance(plan, dict) or plan.get("mode") not in MODES:
        raise ProofBlocked("AFP print mode could not be verified.")
    if type(plan.get("landscape")) is not bool or type(plan.get("source_pages")) is not int or not plan["source_pages"] > 0:
        raise ProofBlocked("Invalid AFP page plan.")
    pages = plan.get("pages")
    if not isinstance(pages, list) or not plan["source_pages"] <= len(pages) <= plan["source_pages"] * 2:
        raise ProofBlocked("Invalid AFP page plan length.")
    next_source = 1
    duplex = plan["mode"] != "simplex"
    per_sheet = 2 if duplex else 1
    for index, page in enumerate(pages):
        check()
        source_page = page["source_page"]
        back = duplex and index % 2 == 1
        if (page["sheet"] != index // per_sheet + 1 or page["side"] != ("Back" if back else "Front")
                or source_page is None and (not back or page["reason"] not in ("AFP medium map eject", "AFP end of document"))
                or source_page is not None and (type(source_page) is not int or source_page != next_source)):
            raise ProofBlocked("Source page order or physical sheets could not be reconciled.")
        if source_page is not None:
            next_source += 1
        key = _media_key(page)
        mapping = profile.stocks.get(key)
        if mapping is None:
            raise ProofBlocked(f"Source page {source_page or next_source - 1}: add a Catalog mapping "
                               f"for FormDef {key[0] or '(unnamed)'}, Medium Map {key[1]}, "
                               f"CALL TRAY {key[2] if key[2] is not None else '—'}, Media Type {key[3] or '—'}.")
        stock, page["tray"] = mapping
        page["stock"] = stock["id"]
        if (any(type(page[size]) not in (float, int) or not abs(stock[size] - page[size]) <= DIMENSION_TOLERANCE_MM
                for size in ("width_mm", "height_mm")) or back and pages[index - 1]["stock"] != page["stock"]):
            raise ProofBlocked(f"Source page {source_page or next_source - 1}: paper size or sheet stock disagrees with the Catalog.")
    if next_source != plan["source_pages"] + 1 or len(pages) % per_sheet:
        raise ProofBlocked("Source pages or double-sided sheet counts did not reconcile.")
    return plan


def _verify_pdf(path, expected_count, check, *, pages=None):
    import pymupdf

    with pymupdf.open(path) as pdf:
        if pdf.is_repaired or pdf.is_encrypted or pdf.page_count != expected_count:
            raise ProofBlocked("PDF structure or page count did not reconcile.")
        for number in range(expected_count):
            check()
            surface = pdf.load_page(number)
            size_mm = surface.rect.width * 25.4 / 72, surface.rect.height * 25.4 / 72
            page = pages[number] if pages is not None else None
            expected_mm = (page["width_mm"], page["height_mm"]) if page is not None else size_mm
            images = surface.get_images()
            if page is not None and page["source_page"] is None:
                content_ok = not images and not surface.get_contents()
            else:
                target_pixels = tuple(value / 25.4 * 300 for value in expected_mm)
                content_ok = len(images) == 1 and images[0][5] == "DeviceRGB"
                if content_ok:
                    if page is not None:
                        content_ok = images[0][2:4] == tuple(map(round, target_pixels))
                    else:
                        # MuPDF presents the MediaBox in single precision.
                        content_ok = all(abs(a - b) <= .501 for a, b in zip(images[0][2:4], target_pixels, strict=True))
            if (surface.rotation != 0 or not content_ok
                    or any(abs(a - b) > .01 for a, b in zip(size_mm, expected_mm, strict=True))):
                raise ProofBlocked(f"PDF page {number + 1}: geometry, blank side or 300 DPI raster did not reconcile.")


def publish_standalone_pdf(target, snapshot, rendered, expected_count, outputs, check, commit):
    check()
    reference = rendered["artifact"]
    if rendered.get("dpi") != 300 or rendered.get("page_count") != expected_count or expected_count < 1:
        raise ProofBlocked("The PDF page count or DPI did not reconcile with the AFP source.")
    text_mapping_pages = rendered.get("text_mapping_pages", 0)
    if type(text_mapping_pages) is not int or not 0 <= text_mapping_pages <= expected_count:
        raise ProofBlocked("The PDF text-mapping notice did not reconcile with its page count.")
    if no_reparse(target).exists():
        raise FileExistsError("The PDF already exists.")
    source = pdf_artifact_path(snapshot.directory, reference, snapshot.sha256, MAX_PDF_BYTES)
    if shutil.disk_usage(target.parent).free < reference["bytes"]:
        raise OSError("Insufficient space for the PDF.")
    _verify_pdf(source, expected_count, check)
    outputs.publish(source, target, check_cancelled=check, check_sources=snapshot.check_originals,
                    expected_sha256=reference["sha256"], expected_size=reference["bytes"], publish=commit)
    return {"pdf_pages": expected_count, "text_mapping_pages": text_mapping_pages}


def _write_page_audit(target, pages, check):
    fields = ("source_page", "source_offset", "group_first_page", "sheet", "side", "form_def", "medium_map",
              "medium_offset", "imm_offset", "call_tray", "media_type", "tray", "stock", "width_mm", "height_mm", "reason")
    with target.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("pdf_page", *fields))
        for number, page in enumerate(pages, 1):
            check()
            values = (page[key] for key in fields)
            writer.writerow([number, *("'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@"))
                                      else value for value in values)])


def _verify_ticket(path, pages, media, edge, check):
    ticket = ElementTree.parse(path)
    layout = ticket.find("./{*}ResourcePool/{*}LayoutPreparationParams")
    if (layout is None or layout.get("Sides") != ("TwoSidedFlipY" if edge else "OneSidedFront")
            or layout.get("BindingEdge") != edge):
        raise ProofBlocked("JDF duplex options did not reconcile.")
    catalog = {item.get("ID"): (item.get("DescriptiveName", ""), item.get("DeviceProductID", ""))
               for item in ticket.findall("./{*}ResourcePool/{*}Media")}
    coverage = bytearray(len(pages))
    for run in ticket.findall("./{*}ResourcePool/{*}DigitalPrintingParams/{*}DigitalPrintingParams"):
        check()
        ref = run.find("{*}MediaRef")
        stock = ref.get("rRef", "") if ref is not None else ""
        mapping = media["printer_profile"]["mappings"].get(stock.removeprefix("media_"))
        if not mapping or catalog.get(stock) != (mapping["name"], mapping["catalog_id"]):
            raise ProofBlocked("JDF Catalog references did not reconcile.")
        ranges = run.get("RunIndex", "")
        if not re.fullmatch(r"\d+(?: ~ \d+)?(?: \d+(?: ~ \d+)?)*", ranges):
            raise ProofBlocked("JDF contains an invalid page range.")
        for match in re.finditer(r"(\d+)(?: ~ (\d+))?", ranges):
            first, last = int(match[1]), int(match[2] or match[1])
            if not 0 <= first <= last < len(pages):
                raise ProofBlocked("JDF page range is outside the PDF.")
            for index in range(first, last + 1):
                if coverage[index] or "media_" + pages[index]["stock"] != stock:
                    raise ProofBlocked("JDF paper selection overlaps or differs from the AFP plan.")
                coverage[index] = 1
    if not all(coverage):
        raise ProofBlocked("JDF paper selection does not cover every PDF page.")


def _hash(path, check):
    with path.open("rb") as source:
        return pdf_digest(source, check, MAX_PDF_BYTES)[1]


def publish_package(target, snapshot, plan, profile, rendered, check, commit):
    check()
    pages = plan["pages"]
    reference = rendered["artifact"]
    if rendered.get("dpi") != 300 or rendered.get("page_count") != len(pages):
        raise ProofBlocked("Worker PDF page count or DPI did not reconcile with the print plan.")
    if no_reparse(target).exists():
        raise FileExistsError("The output folder already exists.")
    if shutil.disk_usage(target.parent).free < reference["bytes"] + 16 * 1024 * 1024:
        raise OSError("Insufficient space for the PDF and JDF package.")
    with TemporaryDirectory(prefix=".afp-publish-", dir=target.parent) as folder:
        stage = Path(folder)
        pdf_name = target.name + ".pdf"
        pdf = stage / pdf_name
        copy_pdf_artifact(snapshot.directory, reference, snapshot.sha256, pdf, check, profile.max_bytes)
        _verify_pdf(pdf, len(pages), check, pages=pages)
        media = profile.media.to_dict()
        active = {p["stock"] for p in pages}
        media["stocks"] = [s for s in media["stocks"] if s["id"] in active]
        media["printer_profile"]["mappings"] = {s: entry for s, entry in media["printer_profile"]["mappings"].items() if s in active}
        media["duplex"] = plan["mode"] != "simplex"
        edge = None
        if media["duplex"]:
            edge = "Top" if plan["landscape"] == (plan["mode"] == "duplex-long-edge") else "Left"
        # Sheet identity here provides the pair key required by the shared ticket writer.
        rows = ([number, number, page["sheet"], page["source_page"] or "", "", "", 1,
                 page["side"], page["stock"], page["reason"]] for number, page in enumerate(pages, 1))

        def is_cancelled():
            check()
            return False

        summary = export_rows(stage, media, rows, len(pages), pdf_name, is_cancelled=is_cancelled, binding_edge=edge,
                              simplex_front=not media["duplex"])
        _verify_ticket(stage / "default_ticket.jdf", pages, media, edge, check)
        for name in ("media-plan.sqlite", "media-definition.json", "media-summary.json", "media-summary.csv"):
            (stage / name).unlink()
        _write_page_audit(stage / "media-plan.csv", pages, check)
        proof_reference = profile.proof_for(plan["mode"], edge, active)
        validation = "operator_qualified" if proof_reference else "pending"
        (stage / "SUBMISSION.txt").write_text(
            ("AFP OFFLINE PRINT PACKAGE · DEVICE PROFILE QUALIFIED\n" if proof_reference
             else "AFP OFFLINE PRINT PACKAGE · PROOF PRINT PENDING\n")
            + "Load the matching PDF and JDF using the device-approved PRISMAsync procedure.\n"
              "Check page programming, Catalog, loaded trays and duplex settings before printing.\n",
            encoding="utf-8",
        )
        report = {
            "schema": 1, "converter": profile.converter, "dpi": 300, "rendering": RENDERING,
            "source_sha256": snapshot.sha256,
            "form_def_sha256": [_hash(resource, check) for resource in snapshot.form_defs],
            "profile_sha256": profile.sha256, "printer": summary["printer"],
            "controller_version": summary["controller_version"], "catalog_revision": profile.catalog_revision,
            "device_validation": validation, "proof_reference": proof_reference,
            "source_pages": plan["source_pages"], "pdf_pages": len(pages), "mode": plan["mode"], "binding_edge": edge,
            "inserted_blank_backs": len(pages) - plan["source_pages"], "pdf_bytes": reference["bytes"],
            "sheets": summary["sheets"], "stock_sheets": summary["stock_sheets"], "catalog_mapping": {
                stock["id"]: {**media["printer_profile"]["mappings"][stock["id"]], "tray": tray}
                for stock, tray in profile.stocks.values() if stock["id"] in active
            },
            "artifacts": {path.name: reference["sha256"] if path == pdf else _hash(path, check)
                          for path in stage.iterdir()},
        }
        (stage / "job.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        commit(stage, target)
    return report
