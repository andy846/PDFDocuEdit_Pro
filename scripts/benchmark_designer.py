"""Reproducible offline Document Designer review, generation and parity benchmarks."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import random
import subprocess
import sys
from collections import Counter
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from functools import wraps
from inspect import getattr_static
from pathlib import Path
from statistics import median
from threading import Event, Thread
from time import perf_counter
from unittest.mock import patch
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
CASES = ("simplex", "duplex", "overlay", "sequences")
SEED = 335
MARKERS = ("generated_pages", "inserted_blanks", "sheets", "generated_files", "expected_barcodes",
           "rendered_barcodes", "decoded_barcodes", "copied_source_pages", "successful_envelopes",
           "successful_records", "excluded_source_pages")


def output_format_for(name, count, duplex_format):
    if name != "duplex":
        return "pdf"
    return duplex_format or ("ps" if count <= 1_000 else "jdf")


def digest_value(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def digest_file(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class Timing:
    def __init__(self):
        self.seconds = Counter()
        self.calls = Counter()
        self.phase = "setup"
        self.stack = []

    @contextmanager
    def span(self, name):
        key = f"{self.phase}.{name}"
        start = perf_counter()
        self.stack.append(0.0)
        try:
            yield
        finally:
            elapsed = perf_counter() - start
            self.seconds[key] += max(0.0, elapsed - self.stack.pop())
            self.calls[key] += 1
            if self.stack:
                self.stack[-1] += elapsed

    def measure(self, stack, owner, attribute, name):
        original = getattr(owner, attribute)
        descriptor = getattr_static(owner, attribute)

        @wraps(original)
        def observed(*args, **kwargs):
            with self.span(name):
                return original(*args, **kwargs)

        replacement = staticmethod(observed) if isinstance(descriptor, staticmethod) else observed
        stack.enter_context(patch.object(owner, attribute, replacement))

    def hooks(self, stack):
        import pymupdf as fitz

        from composition.engine import generic_production, inserter_production, renderer, rules
        from composition.media import planner, postscript, ticket
        from composition.overlay import generator as overlay_gen
        from composition.overlay import renderer as overlay_render
        from composition.production import generator, packages
        from composition.review import service

        for owner, attribute, name in (
            (planner, "build_print_plan", "print_plan"), (planner, "overlay_plan", "print_plan"),
            (service, "build_print_plan", "print_plan"), (service, "overlay_plan", "print_plan"),
            (overlay_gen, "overlay_plan", "print_plan"),
            (inserter_production, "preflight", "barcode_preflight"),
            (generic_production, "preflight", "barcode_preflight"),
            (renderer.Renderer, "prepare_fonts", "font_preparation"),
            (renderer.Renderer, "render", "rendering"),
            (overlay_render.OverlayRenderer, "build_layer", "rendering"),
            (overlay_render.OverlayRenderer, "stamp", "overlay_stamp"),
            (generator, "_assemble", "assembly"), (packages, "build_packages", "package_preparation"),
            (postscript, "export_postscript", "postscript"), (ticket, "export_rows", "media_reports_and_jdf"),
            (inserter_production, "audit_pdf", "barcode_qc"), (overlay_gen, "check_mark", "barcode_qc"),
            (generator, "publish_package", "publication"), (overlay_gen, "publish_package", "publication"),
        ):
            self.measure(stack, owner, attribute, name)

        # The rule-resolution timer is reserved for a separate profiling run.
        if os.environ.get("PDFDOCUEDIT_BENCH_DETAIL") == "1":
            self.measure(stack, rules.ElementPlan, "resolve", "rule_resolution")

        save = fitz.Document.save

        @wraps(save)
        def timed_save(document, filename, *args, **kwargs):
            if isinstance(filename, (str, Path)) and Path(filename).name.startswith("chunk-"):
                with self.span("chunk_save"):
                    return save(document, filename, *args, **kwargs)
            return save(document, filename, *args, **kwargs)

        stack.enter_context(patch.object(fitz.Document, "save", timed_save))


class Resources:
    def __init__(self, case_root):
        self.case_root = case_root
        self.peaks = Counter()
        self.stop = Event()
        self.sampler = Thread(target=self.sample, name="bench-disk-sampler", daemon=True)

    def __enter__(self):
        self.sampler.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.sampler.join()

    def sample(self):
        while not self.stop.is_set():
            roots = [self.case_root / "tmp", self.case_root / "review"]
            roots.extend((self.case_root / "out").glob(".*"))
            total = 0
            for root in roots:
                for parent, _, names in os.walk(root):
                    for name in names:
                        try:
                            total += (Path(parent) / name).stat().st_size
                        except FileNotFoundError:
                            pass  # The producer may publish or delete between enumerate and stat.
            self.peaks["temporary_disk_bytes_sampled"] = max(self.peaks["temporary_disk_bytes_sampled"], total)
            self.stop.wait(1.0)

    def patch_children(self, stack):
        from composition.production.resources import peak_memory

        peaks = self.peaks

        class MeasuredProcess(subprocess.Popen):
            def __init__(self, command, *args, **kwargs):
                self._tool = Path(command[0]).stem if isinstance(command, (list, tuple)) else ""
                super().__init__(command, *args, **kwargs)

            def wait(self, *args, **kwargs):
                code = super().wait(*args, **kwargs)
                if self._tool in ("qpdf", "gswin64c", "gswin32c", "gs"):
                    key = f"{self._tool}_peak_memory_bytes"
                    peaks[key] = max(peaks[key], peak_memory(self))
                return code

        stack.enter_context(patch.object(subprocess, "Popen", MeasuredProcess))


def template_fixture(directory, name, count, output_format):
    import pymupdf as fitz

    from composition.data.source import import_records
    from composition.engine.barcode_profiles import BarcodeProfile
    from composition.engine.generic_layout import BarcodeSegment
    from composition.media.model import PrinterProfile, default_media
    from composition.production.model import ProductionJob
    from composition.production.output_policy import OutputPolicy
    from composition.template.model import (
        ConditionGroup,
        DataConfig,
        Element,
        ElementRules,
        PageSpec,
        RuleCondition,
        SequenceSpec,
        Template,
    )
    from core.variables import VariableContext

    seed = random.Random(SEED)
    source = directory / "source.csv"
    names = ("North Slope", "Café Central", "Macao 澳門", "Hong Kong 香港") if name == "duplex" else ("North", "South")
    with source.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("Account", "Name", "Priority"))
        for ordinal in range(1, count + 1):
            writer.writerow((f"{ordinal:010}", seed.choice(names), "high" if ordinal % 3 == 1 else "normal"))

    model = Template(elements=[Element(id="letter", value="{{Account}} / {{Name}} / {{Sequence}}", height_mm=18)],
                     sequences=[SequenceSpec(name="Sequence", padding=8, scope="page")])
    context = VariableContext.for_job(frozen_at="2026-01-01T00:00:00+00:00", job_id="designer-bench").to_dict()
    if name == "sequences":
        model.record_mode, model.generated_count = "generated", count
        model.elements[0].value = "{{Sequence}}"
        record_path = ""
    else:
        model.data = DataConfig(path=str(source))
        record_path = str(import_records(model.data, directory / "records.db").path)

    policy = OutputPolicy()
    if name == "duplex":
        media = default_media()
        media.update(duplex=True, blank_policy="insert", assignments={"1": "LH_A", "2": "LH_A", "3": "LH_B"})
        if output_format == "ps":
            media["printer_profile"] = asdict(PrinterProfile(profile_version=2, backend="postscript", family="generic",
                profile_name="Synthetic benchmark", mappings={s["id"]: {"media_type": s["id"]} for s in media["stocks"]}))
        model.media = media
        user_barcode = BarcodeProfile.fixed_layout(10, [BarcodeSegment(name="Account", length=10, source="data", value="Account")])
        i25 = BarcodeProfile.inserter().to_dict()
        background = directory / "background.pdf"
        with fitz.open() as doc:
            page = doc.new_page(width=210 * 72/25.4, height=297 * 72/25.4)
            page.draw_rect(fitz.Rect(25, 20, 575, 775), color=(0.17, 0.31, 0.52), width=0.5)
            doc.save(background, no_new_id=True)
        image = directory / "banner.png"
        pixels = bytes([28, 72, 118] * (120 * 28))
        fitz.Pixmap(fitz.csRGB, 120, 28, pixels, False).save(image)
        model.pages = [PageSpec(id=f"page_{index + 1}", background=str(background), elements=[
            Element(id=f"letter_{index}", value=model.elements[0].value, height_mm=18, width_mm=135),
            Element(id=f"image_{index}", type="image", x_mm=155, y_mm=22, width_mm=33, height_mm=20, image=str(image)),
        ]) for index in range(3)]
        model.pages[0].elements.extend([
            Element(id="i25_first", type="i25", y_mm=50, width_mm=100, height_mm=15, barcode_profile=i25),
            Element(id="priority", value="Priority: {{Account}}", y_mm=75, rules=ElementRules(
                visible_when=ConditionGroup(conditions=[RuleCondition(field="Priority", value="high")]))),
        ])
        model.pages[1].elements.extend([
            Element(id="qr", type="qr", y_mm=75, width_mm=32, height_mm=32, barcode_profile=user_barcode.to_dict()),
            Element(id="code128", type="code128", y_mm=125, width_mm=100, height_mm=16, barcode_profile=user_barcode.to_dict()),
        ])
        model.pages[2].elements.append(Element(id="i25_last", type="i25", y_mm=50, width_mm=100, height_mm=15, barcode_profile=i25))
        policy = OutputPolicy(envelopes=500)
    return ProductionJob(model.to_dict(), record_path, str(directory / "out"), job_id="designer-bench",
                         auto_repair=name == "duplex", variable_context=context, output_policy=policy.to_dict())


def overlay_fixture(directory, count):
    import pymupdf as fitz

    from composition.engine.barcode_profiles import BarcodeProfile
    from composition.overlay.model import EnvelopeSpec, OverlayJob, OverlayObject
    from composition.pdf_source.detection import DetectionConfig
    from composition.pdf_source.model import EnvelopeSettings
    from composition.pdf_source.source import inspect_source
    from composition.template.model import Element
    from core.variables import VariableContext

    source = directory / "source.pdf"
    groups = []
    page_number = 1
    with fitz.open() as doc:
        for ordinal in range(count):
            length = (1, 2, 4)[ordinal % 3]
            groups.append([page_number, page_number + length - 1])
            for logical in range(1, length + 1):
                page = doc.new_page(width=842, height=595)
                page.insert_text((235, 277), f"SOURCE {ordinal+1:07d} / {logical} OF {length}", rotate=90)
                page.set_cropbox(fitz.Rect(10, 10, 832, 585))
                page.set_rotation(90)
            page_number += length
        doc.save(source, deflate=True, no_new_id=True)
    settings = EnvelopeSettings(pages_per_envelope=1, duplex=True, groups=groups)
    inspected = inspect_source(source, settings)
    reviewed = {"required": True, "accepted": True, "source_sha256": inspected.sha256,
                "groups": groups, "excluded_pages": [], "pages": inspected.pages,
                "config": asdict(DetectionConfig()), "findings": [], "evidence": [], "edits": []}
    objects = [
        OverlayObject(Element(id="letter", value="{{EnvelopeSeq}} / {{LetterPage}}")),
        OverlayObject(Element(id="first", value="First source page", y_mm=70), scope="first"),
        OverlayObject(Element(id="barcode", type="code128", y_mm=35, width_mm=90, height_mm=14), scope="front",
                      profile=BarcodeProfile(), control=True),
    ]
    spec = EnvelopeSpec(inspected, settings, objects, required_scope="front", detection_review=reviewed)
    context = VariableContext.for_job(frozen_at="2026-01-01T00:00:00+00:00", job_id="designer-bench").to_dict()
    return OverlayJob(spec.to_dict(), str(directory / "out"), job_id="designer-bench", variable_context=context)


def output_evidence(result):
    import pymupdf as fitz

    text_geometry = hashlib.sha256()
    samples, tickets, parts = {}, {}, []
    samples_at = {0, 1, 2, result.generated_pages // 4, result.generated_pages // 2,
                  3 * result.generated_pages // 4, result.generated_pages - 2, result.generated_pages - 1}
    index = 0
    report = Path(result.report_dir)
    for part in result.output_files:
        source = Path(part["output_pdf"])
        parts.append({k: part[k] for k in ("records", "sheets", "pages", "printing")})
        with fitz.open(source) as document:
            for page in document:
                values = [page.rotation, list(page.mediabox), list(page.cropbox), []]
                for block in page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)["blocks"]:
                    for line in block.get("lines", []):
                        for span in line["spans"]:
                            values[3].append([span["text"], [round(n, 4) for n in span["bbox"]], round(span["size"], 4)])
                text_geometry.update(json.dumps(values, ensure_ascii=False).encode() + b"\n")
                if index in samples_at:
                    samples[str(index + 1)] = hashlib.sha256(page.get_pixmap(dpi=144).samples).hexdigest()
                index += 1
        for jdf in sorted(source.parent.glob("*.jdf")):
            root = ElementTree.parse(jdf).getroot()
            semantic = [(node.tag, sorted(node.attrib.items()), (node.text or "").strip()) for node in root.iter()]
            tickets[str(jdf.relative_to(report))] = digest_value(semantic)
    assert index == result.generated_pages
    file_names = ("pages.csv", "envelopes.csv", "barcodes.csv", "barcodes.jsonl", "media-pages.csv",
                  "media-sheets.csv", "postscript-media.csv", "outputs.csv", "part-pages.csv", "glyph-repairs.csv")
    return {"page_geometry_and_text_sha256": text_geometry.hexdigest(), "render_144dpi_samples_sha256": samples,
            "jdf_semantics": tickets, "parts": parts, "counts": {k: getattr(result, k) for k in MARKERS if hasattr(result, k)},
            "audit_reports": {str(path.relative_to(report)): digest_file(path) for path in report.rglob("*.csv")
                              if path.name in file_names}}


def check_fixture_result(name, count, output_format, result):
    if name == "overlay":
        triples, rest = divmod(count, 3)
        source = triples * 7 + sum((1, 2, 4)[:rest])
        sheets = triples * 4 + sum((1, 1, 2)[:rest])
        pages, blanks, barcodes = sheets * 2, sheets * 2 - source, sheets
        if result.copied_source_pages != source or result.successful_envelopes != count:
            raise RuntimeError("Synthetic overlay source page or envelope counts differ.")
    elif name == "duplex":
        pages, blanks, sheets, barcodes = count * 4, count, count * 2, count * 4
    else:
        pages, blanks, sheets, barcodes = count, 0, count, 0
    expected = (pages, blanks, sheets, barcodes, barcodes, barcodes)
    actual = (result.generated_pages, result.inserted_blanks, result.sheets, result.expected_barcodes,
              result.rendered_barcodes, result.decoded_barcodes)
    if actual != expected:
        raise RuntimeError(f"Synthetic reconciliation differs: expected {expected}, got {actual}.")
    for part in result.output_files:
        folder = Path(part["output_pdf"]).parent
        if output_format == "jdf" and not (folder / "default_ticket.jdf").is_file():
            raise RuntimeError("Synthetic JDF benchmark did not publish a paired ticket.")
        if output_format == "ps" and (not part["output_ps"] or not Path(part["output_ps"]).is_file()):
            raise RuntimeError("Synthetic PostScript benchmark did not publish a paired PostScript file.")


def worker(args):
    source, output = args.source.resolve(), args.output.resolve()
    sys.path.insert(0, str(source))
    output.mkdir(parents=True, exist_ok=False)
    temporary = output / "tmp"
    temporary.mkdir()
    for env in ("TMP", "TEMP", "TMPDIR"):
        os.environ[env] = str(temporary)
    os.environ["PDFDOCUEDIT_UPDATE_ROOT"] = str(output / "app")
    import tempfile

    import pymupdf as fitz

    from composition.overlay.generator import generate as overlay_generate
    from composition.production.generator import generate
    from composition.production.resources import peak_memory
    from composition.review.headless import approve_checked_contexts

    tempfile.tempdir = None
    name, count = args.worker
    count = int(count)
    print(f"{name} / {count:,}: synthetic fixture", flush=True)
    output_format = output_format_for(name, count, args.duplex_format)
    timer, resources = Timing(), Resources(output)
    with resources, ExitStack() as stack:
        timer.hooks(stack)
        resources.patch_children(stack)
        start = perf_counter()
        job = overlay_fixture(output, count) if name == "overlay" else template_fixture(output, name, count, output_format)
        if args.chunk_size is not None:
            job.chunk_size = args.chunk_size
        prepared = perf_counter()
        timer.phase = "review"
        print(f"{name} / {count:,}: production review", flush=True)
        auth = approve_checked_contexts([{"kind": "overlay" if name == "overlay" else "template", "job": asdict(job)}],
                                        output / "review", confirm=lambda _: True, warnings_acknowledged=True)
        reviewed = perf_counter()
        timer.phase = "generation"
        print(f"{name} / {count:,}: generation and QC", flush=True)
        result = (overlay_generate if name == "overlay" else generate)(job, authorization=auth)
        generated = perf_counter()
        measured_peak = peak_memory()
    if result.status != "completed":
        raise RuntimeError(f"{name} / {count}: {result.error}")
    check_fixture_result(name, count, output_format, result)
    print(f"{name} / {count:,}: collecting equivalence evidence", flush=True)
    evidence = output_evidence(result)
    seconds = {key: round(value, 6) for key, value in sorted(timer.seconds.items())}
    native_manifest = source / "build_assets/composition/BUNDLE_INFO.json"
    report = {"case": name, "count": count, "format": output_format, "seed": SEED, "source_commit": args.commit,
              "chunk_size": job.chunk_size,
              "platform": platform.platform(), "python": sys.version.split()[0], "mupdf": fitz.VersionBind,
              "native_manifest_sha256": digest_file(native_manifest), "fixture_sha256": digest_file(output / (
                  "source.pdf" if name == "overlay" else "source.csv")),
              "elapsed_seconds": {"fixture": prepared-start, "review": reviewed-prepared, "generation": generated-reviewed,
                                  "proof": perf_counter()-generated},
              "exclusive_observed_seconds": seconds, "observed_calls": dict(sorted(timer.calls.items())),
              "resources": {**resources.peaks, "composer_peak_memory_bytes": measured_peak,
                            "assembler_peak_memory_bytes": result.assembler_peak_memory_bytes,
                            "output_bytes": sum(file.stat().st_size for file in Path(result.report_dir).rglob("*") if file.is_file())},
              "evidence": evidence}
    (output / "result.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


def matrix(args):
    source, output = args.source.resolve(), args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    rows, failures = [], []
    for size in args.records:
        for name in args.cases:
            if name == "sequences" and size != min(args.records):
                continue
            repeats = args.repeat if size < 50_000 else 1
            for index in range(repeats):
                target = output / f"{name}-{size}-{index + 1}"
                receipt = target / "result.json"
                if args.resume and receipt.is_file():
                    current = json.loads(receipt.read_text(encoding="utf-8"))
                    if (current["source_commit"] != args.commit
                            or current["format"] != output_format_for(name, size, args.duplex_format)
                            or current.get("chunk_size", 500) != (args.chunk_size or 500)):
                        raise ValueError(f"Resume evidence uses a different source, format or chunk size: {target}")
                    rows.append(current)
                    continue
                target = target if not target.exists() else output / f"{target.name}-retry-{int(perf_counter())}"
                command = [sys.executable, str(Path(__file__).resolve()), "--worker", name, str(size),
                           "--source", str(source), "--commit", args.commit, "--output", str(target)]
                if args.duplex_format:
                    command.extend(("--duplex-format", args.duplex_format))
                if args.chunk_size is not None:
                    command.extend(("--chunk-size", str(args.chunk_size)))
                subprocess_result = subprocess.run(command, cwd=source, check=False)
                receipt = target / "result.json"
                if subprocess_result.returncode == 0 and receipt.is_file():
                    rows.append(json.loads(receipt.read_text(encoding="utf-8")))
                else:
                    failures.append({"case": name, "count": size, "folder": target.name, "exit": subprocess_result.returncode})
                (output / "matrix.json").write_text(json.dumps({"results": rows, "failures": failures}, indent=2), encoding="utf-8")
    (output / "matrix.json").write_text(json.dumps({"results": rows, "failures": failures}, indent=2), encoding="utf-8")
    return int(bool(failures))


def physical_evidence(case_directory):
    report = case_directory / "out" / "designer-bench"
    result = {}
    audit_names = ("source-map.csv", "media-plan.csv", "postscript-pages.csv", "barcode-cycles.csv")
    for path in sorted(report.rglob("*.csv")):
        if path.name in audit_names:
            result[str(path.relative_to(report))] = digest_file(path)
    for path in sorted(report.rglob("postscript-report.json")):
        details = json.loads(path.read_text(encoding="utf-8"))
        result[str(path.relative_to(report))] = {key: details[key] for key in (
            "postscript_pages", "postscript_validation", "selection_method", "resolution_dpi", "device_validation")}
    return result


def collect_completed(directory):
    groups = {}
    for receipt in sorted(directory.glob("*/result.json")):
        row = json.loads(receipt.read_text(encoding="utf-8"))
        key = (row["case"], row["count"], row["format"])
        row["evidence"]["physical_plan_and_ps"] = physical_evidence(receipt.parent)
        groups.setdefault(key, []).append(row)
    return groups


def ranges(values):
    return {name: round(stat(values), 6) for name, stat in (("min", min), ("median", median), ("max", max))}


def compare(args):
    before, after = [collect_completed(Path(folder).resolve()) for folder in args.compare]
    entries = []
    fingerprints = ("fixture_sha256", "native_manifest_sha256", "platform", "python", "mupdf", "seed")
    for key in sorted(before.keys() | after.keys()):
        if args.compare_records and key[1] not in args.compare_records:
            continue
        left, right = before.get(key, []), after.get(key, [])
        row = {"case": key[0], "count": key[1], "format": key[2], "before_runs": len(left), "after_runs": len(right)}
        if left and right:
            comparison = left + right
            same_environment = all(all(item[name] == left[0][name] for name in fingerprints) for item in comparison)
            differs = sorted(name for name, value in left[0]["evidence"].items()
                             if any(item["evidence"].get(name) != value for item in comparison))
            row.update(same_environment=same_environment, output_differences=differs,
                       equivalent=same_environment and not differs, variables={})
            for group in ("elapsed_seconds", "exclusive_observed_seconds", "observed_calls", "resources"):
                variables = {}
                common = left[0][group].keys() & right[0][group].keys()
                for name in sorted(common):
                    before_values = [item[group][name] for item in left if name in item[group]]
                    after_values = [item[group][name] for item in right if name in item[group]]
                    ref, new = ranges(before_values), ranges(after_values)
                    variables[name] = {"before": ref, "after": new, "change_pct": round(
                        (new["median"] / ref["median"] - 1) * 100, 2) if ref["median"] else None}
                row["variables"][group] = variables
        else:
            row.update(equivalent=None)
        entries.append(row)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "comparison.json").write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")
    return int(not entries or any(row["equivalent"] is not True for row in entries))


def preview_probe(args):
    """Time the native raster worker entry point on existing synthetic review inputs."""
    sys.path.insert(0, str(args.source.resolve()))
    from composition.worker import dispatch

    directory = args.preview_from.resolve()
    receipt = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    if receipt["source_commit"] != args.commit:
        raise ValueError("Preview source and existing fixture evidence must match.")
    snapshot, = (directory / "review" / "production-review").glob("*/snapshot.json")
    job = json.loads(snapshot.read_text(encoding="utf-8"))["context"]["job"]
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    uses_overlay = receipt["case"] == "overlay"
    requests = []
    for ordinal in sorted({1, max(1, receipt["count"] // 2), receipt["count"]}):
        common = {"target": str(output / f"preview-{ordinal}.pdf"), "raster_scale": 2, "auto_repair": job["auto_repair"]}
        if uses_overlay:
            request = {**common, "task": "overlay_preview", "project": job["project"], "envelope": ordinal, "print_page": 1}
        else:
            request = {**common, "task": "preview", "template": job["template"], "store": job["record_store"],
                       "record": ordinal, "page": 0, "design": False}
        requests.append(request)
    results = []
    for request in requests:
        start = perf_counter()
        result = dispatch(request)
        results.append({"ordinal": request.get("record", request.get("envelope")), "elapsed_seconds": perf_counter() - start,
                        "raster_sha256": digest_file(result["image"])})
    (output / "preview.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument("--commit", help="Source commit or explicitly named dirty candidate")
    parser.add_argument("--worker", nargs=2, metavar=("CASE", "COUNT"))
    parser.add_argument("--records", type=int, nargs="+", default=[1000, 10000, 50000])
    parser.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--duplex-format", choices=("ps", "jdf"), help="Override the default format for duplex cases")
    parser.add_argument("--chunk-size", type=int, metavar="PAGES", help="Override default production chunk size for a controlled probe")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--compare", nargs=2, metavar=("BASELINE_OUTPUT", "CANDIDATE_OUTPUT"))
    parser.add_argument("--compare-records", nargs="+", type=int, help="Limit a comparison to completed sizes of interest")
    parser.add_argument("--preview-from", type=Path, help="Measure the raster worker for a completed synthetic case")
    args = parser.parse_args()
    if args.compare:
        return compare(args)
    if not args.commit:
        parser.error("--commit is required for measurement")
    if args.chunk_size is not None and not 1 <= args.chunk_size <= 1000:
        parser.error("--chunk-size must be between 1 and 1,000 pages")
    if args.preview_from:
        return preview_probe(args)
    return worker(args) if args.worker else matrix(args)


if __name__ == "__main__":
    raise SystemExit(main())
