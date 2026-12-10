"""Declarative page-aware PDF merge and portable list persistence (no Qt)."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import tempfile
import uuid
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from time import monotonic

import pymupdf as fitz

from .cancellation import TaskCancelled
from .errors import ToolError
from .io_atomic import atomic_output
from .measurement import copy_page_scales
from .pdf_io import set_safe_pdf_metadata, validate_pdf_file

_COPY_CHUNK_BYTES = 1024 * 1024


class MergeSourceChanged(ToolError):
    def __init__(self, message, item_id=None):
        super().__init__(message)
        self.item_id = item_id


@dataclass(frozen=True)
class VerifiedMergeSource:
    path: Path
    identity: dict
    sha256: str


@dataclass
class MergeItem:
    path: str
    pages: list[int] | None = None
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    identity: dict = field(default_factory=dict)
    label: str = ""
    source_sha256: str | None = None


@dataclass
class MergeSpec:
    items: list[MergeItem]
    output_path: str
    compact: bool = False
    protected_paths: list[str] = field(default_factory=list)
    strict_source_integrity: bool = False
    overwrite: bool = True


@dataclass
class MergeResult:
    output_path: Path
    page_count: int
    page_map: list[dict]
    warnings: list[str]


def natural_key(value):
    return tuple((1, int(part)) if part.isdigit() else (0, part.casefold())
                 for part in re.split(r"(\d+)", str(value)))


def strict_pages(text: str, count: int) -> list[int]:
    """Unlike the legacy parser, never truncate an invalid range silently."""
    value = text.strip().casefold()
    if value in ("all", "odd", "even"):
        pages = list(range(count)) if value == "all" else list(range(0 if value == "odd" else 1, count, 2))
    else:
        pages = set()
        for part in value.split(","):
            match = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", part)
            if not match:
                raise ToolError("Use page numbers such as 1,3,5-8, All, Odd or Even.")
            start, end = int(match[1]), int(match[2] or match[1])
            if not 1 <= start <= end <= count:
                raise ToolError(f"Page range {part.strip()} is outside 1–{count} or reversed.")
            pages.update(range(start-1, end))
        pages = sorted(pages)
    if not pages:
        raise ToolError("Select at least one page.")
    return list(pages)


def inspect_merge_source(path):
    stat = os.stat(path)
    with fitz.open(path) as pdf:
        if not pdf.is_pdf:
            raise ValueError("Select a PDF document.")
        if pdf.needs_pass:
            raise ValueError("Password required — open/unlock this PDF before adding a snapshot.")
        if not pdf.page_count:
            raise ValueError("PDF has no pages.")
        return {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "pages": pdf.page_count,
                "signed": pdf.get_sigflags() > 0}


def _valid_digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _source_stamp(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def capture_verified_merge_source(path, directory, *, expected_sha256=None, is_cancelled=None,
                                  progress=None) -> VerifiedMergeSource:
    """Copy and hash the exact bytes a strict preview or merge will read."""
    source = Path(path)
    cancel = is_cancelled or (lambda: False)
    if cancel():
        raise TaskCancelled
    if expected_sha256 is not None and not _valid_digest(expected_sha256):
        raise ValueError("Invalid approved source fingerprint.")
    handle, name = tempfile.mkstemp(prefix="verified-", suffix=".pdf", dir=directory)
    snapshot = Path(name)
    digest = hashlib.sha256()
    count = 0
    last_report = 0.0
    try:
        try:
            with os.fdopen(handle, "wb") as copied:
                path_stamp = _source_stamp(source.stat())
                with source.open("rb") as original:
                    before = os.fstat(original.fileno())
                    handle_stamp = _source_stamp(before)
                    # Windows can expose different ctime values through stat and fstat.
                    if (path_stamp[2:4] != handle_stamp[2:4]
                            or (path_stamp[1] and handle_stamp[1] and path_stamp[:2] != handle_stamp[:2])):
                        raise MergeSourceChanged("Source changed while opening it.")
                    while chunk := original.read(_COPY_CHUNK_BYTES):
                        if cancel():
                            raise TaskCancelled
                        copied.write(chunk)
                        digest.update(chunk)
                        count += len(chunk)
                        now = monotonic()
                        if progress and now - last_report >= 0.15:
                            progress(count, before.st_size)
                            last_report = now
                    if (count != before.st_size or _source_stamp(os.fstat(original.fileno())) != handle_stamp
                            or _source_stamp(source.stat()) != path_stamp):
                        raise MergeSourceChanged("Source changed while copying it.")
        except FileNotFoundError as exc:
            raise MergeSourceChanged("Source changed or is no longer available.") from exc
        if cancel():
            raise TaskCancelled
        checksum = digest.hexdigest()
        if expected_sha256 is not None and checksum != expected_sha256:
            raise MergeSourceChanged("Source changed since verification. Recheck and confirm the source.")
        try:
            identity = inspect_merge_source(snapshot)
        except Exception as exc:
            # An open-failure traceback can retain a native file handle.
            inspection_error = str(exc)
        else:
            identity.update(size=before.st_size, mtime_ns=before.st_mtime_ns)
            return VerifiedMergeSource(snapshot, identity, checksum)
        raise ToolError(inspection_error)
    except BaseException:
        snapshot.unlink(missing_ok=True)
        raise


def _protect_output(target, paths, *, overwrite):
    if target.resolve() in paths:
        raise ToolError("Output cannot replace a source or an open PDF. Choose a different filename.")
    try:
        target_stat = target.stat()
    except FileNotFoundError:
        return
    if not overwrite:
        raise ToolError(f"Output already exists: {target.name}")
    for path in paths:
        try:
            if os.path.samestat(target_stat, path.stat()):
                raise ToolError("Output cannot replace a source or an open PDF. Choose a different filename.")
        except FileNotFoundError:
            continue


def merge_pdf_items(spec: MergeSpec, progress=None, is_cancelled=None) -> MergeResult:
    def checkpoint():
        if is_cancelled and is_cancelled():
            if spec.strict_source_integrity:
                raise TaskCancelled
            raise ToolError("The merge was cancelled.")
    def report(done, total, message):
        checkpoint()
        if progress:
            progress(done, total, message)
    if not spec.items:
        raise ToolError("Add at least one PDF.")
    requested = Path(spec.output_path).expanduser()
    target = requested.parent.resolve() / requested.name
    selected_sources = [Path(item.path).expanduser().absolute() for item in spec.items]
    canonical_sources = [path.resolve() for path in selected_sources]
    protected = {*selected_sources, *canonical_sources, *(Path(p).expanduser().resolve() for p in spec.protected_paths)}
    # A selected link may be retargeted after the destination check.
    sources = selected_sources if spec.strict_source_integrity else canonical_sources
    _protect_output(target, protected, overwrite=spec.overwrite)
    total = len(sources)*2+2
    try:
        with atomic_output(target, overwrite=spec.overwrite) as temporary:
            snapshots = (tempfile.TemporaryDirectory(prefix="pdfdocuedit-merge-")
                         if spec.strict_source_integrity else nullcontext(None))
            with snapshots as directory:
                prepared = _prepare_sources(spec, sources, directory, report, total, is_cancelled)
                expected, page_map, warnings = _assemble_merge(
                    prepared, temporary, spec, report, total, checkpoint, is_cancelled,
                )
            _protect_output(target, protected, overwrite=spec.overwrite)
            checkpoint()
    except FileExistsError as exc:
        raise ToolError(f"Output already exists: {target.name}") from exc
    if progress:
        try:
            progress(total, total, "Complete")
        except TaskCancelled:
            # Publication already completed.
            pass
    return MergeResult(target, expected, page_map, warnings)


def _prepare_sources(spec, sources, directory, report, total, is_cancelled):
    prepared = []
    verified = {}
    for index, (item, path) in enumerate(zip(spec.items, sources, strict=True)):
        label = item.label or path.name
        if directory is not None:
            report(index, total, f"Verifying {label}")
        else:
            report(index, total, f"Checking {label}")
        try:
            if directory is not None:
                if not _valid_digest(item.source_sha256):
                    raise MergeSourceChanged("Source fingerprint missing. Recheck and confirm the source.")
                key = (path, item.source_sha256)
                if key not in verified:
                    verified[key] = capture_verified_merge_source(
                        path, directory, expected_sha256=item.source_sha256, is_cancelled=is_cancelled,
                        progress=lambda count, size, index=index, label=label: report(
                            index, total, f"Verifying {label} · {count * 100 // max(1, size)}%",
                        ),
                    )
                read_path = verified[key].path
                identity = verified[key].identity
            else:
                read_path = path
                stat = path.stat()
                identity = item.identity or {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "pages": None}
                if stat.st_size != identity["size"] or stat.st_mtime_ns != identity["mtime_ns"]:
                    raise ToolError("Source changed. Recheck and confirm page selection.")
            pages = item.pages
            if pages is not None and (not pages or any(type(p) is not int or p < 0 or
                    (identity["pages"] is not None and p >= identity["pages"]) for p in pages)
                    or pages != sorted(set(pages))):
                raise ToolError("Invalid selected pages. Review this source.")
            prepared.append((item, path, read_path, identity, pages))
        except TaskCancelled:
            raise
        except MergeSourceChanged as exc:
            raise MergeSourceChanged(f"Cannot verify {label}: {exc}", item.id) from exc
        except Exception as exc:
            raise ToolError(f"Cannot read {label}: {exc}") from exc
    return prepared


def _assemble_merge(prepared, temporary, spec, report, total, checkpoint, is_cancelled):
    expected = 0
    warnings = []
    page_map = []
    with fitz.open() as output:
        metadata = None
        for index, (item, path, read_path, identity, pages) in enumerate(prepared):
            label = item.label or path.name
            report(len(prepared) + index, total, f"Merging {label}")
            try:
                if not spec.strict_source_integrity:
                    stat = os.stat(path)
                    if stat.st_size != identity["size"] or stat.st_mtime_ns != identity["mtime_ns"]:
                        raise ToolError("Source changed during preparation.")
                with fitz.open(read_path) as source:
                    if source.needs_pass or (identity["pages"] is not None and source.page_count != identity["pages"]):
                        raise ToolError("Source page count or password changed. Recheck the source.")
                    pages = list(range(source.page_count)) if pages is None else pages
                    if any(p >= source.page_count for p in pages) or not pages:
                        raise ToolError("Invalid selected pages. Review this source.")
                    expected += len(pages)
                    if source.get_sigflags() > 0:
                        warnings.append(f"{label}: merging does not preserve signature validity.")
                    if metadata is None:
                        metadata = source.metadata
                    start = output.page_count
                    mapping = {page: start+i for i, page in enumerate(pages)}
                    whole = pages == list(range(source.page_count))
                    # Contiguous runs keep insertion efficient; rebuild links across runs.
                    runs = []
                    for page in pages:
                        if runs and page == runs[-1][1]+1:
                            runs[-1][1] = page
                        else:
                            runs.append([page, page])
                    if whole:
                        output.insert_pdf(source)
                    else:
                        for first, last in runs:
                            checkpoint()
                            output.insert_pdf(source, from_page=first, to_page=last, links=False)
                    copy_page_scales(source, output, pages, start)
                    excluded_links = 0
                    for page in pages:
                        checkpoint()
                        for original in ([] if whole else source[page].get_links()):
                            link = {k: v for k, v in original.items() if k not in ("xref", "id")}
                            if link["kind"] == fitz.LINK_GOTO:
                                if link.get("page") not in mapping:
                                    excluded_links += 1
                                    continue
                                link["page"] = mapping[link["page"]]
                            output[mapping[page]].insert_link(link)
                        page_map.append({"output_page": mapping[page]+1, "item_id": item.id,
                                         "source_file": item.label or str(path), "source_page": page+1})
                    if excluded_links:
                        warnings.append(f"{label}: removed {excluded_links} internal link(s) to excluded pages.")
            except TaskCancelled:
                raise
            except Exception as exc:
                raise ToolError(f"Cannot read {label}: {exc}") from exc
        if metadata:
            set_safe_pdf_metadata(output, metadata)
        report(total-2, total, "Saving merged PDF…")
        output.save(temporary, garbage=4 if spec.compact else 1, deflate=spec.compact)
    report(total-1, total, "Validating merged PDF…")
    validate_pdf_file(temporary, expected_page_count=expected,
                      is_cancelled=is_cancelled if spec.strict_source_integrity else None)
    return expected, page_map, warnings


def export_merge_map(result, path):
    with Path(path).open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.DictWriter(stream, fieldnames=["output_page", "item_id", "source_file", "source_page"])
        writer.writeheader()
        writer.writerows(result.page_map)


def _write_json(path, raw):
    with atomic_output(path) as staging:
        staging.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")


def save_merge_list(path, entries, output_path="", compact=False, *, strict_source_integrity=False):
    """Snapshot assets are content-addressed; disk sources remain references."""
    path = Path(path).resolve()
    raw_entries = []
    for entry in entries:
        raw = {key: entry[key] for key in ("id", "path", "label", "selection", "snapshot", "added", "identity")}
        if entry.get("original_path"):
            raw["original_path"] = entry["original_path"]
        raw["review_required"] = bool(entry.get("review_required", False))
        if strict_source_integrity and _valid_digest(entry.get("approved_source_sha256")):
            raw["approved_source_sha256"] = entry["approved_source_sha256"]
        source = Path(raw["path"])
        if raw["snapshot"]:
            assets = path.with_suffix(".assets")
            assets.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            asset = assets / f"{digest}.pdf"
            if asset.exists():
                with asset.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                        raise ValueError("Existing snapshot asset is corrupt. Restore the assets folder.")
            if not asset.exists():
                staging = assets / f".{uuid.uuid4().hex}.tmp"
                try:
                    shutil.copyfile(source, staging)
                    os.replace(staging, asset)
                finally:
                    staging.unlink(missing_ok=True)
            raw["path"] = os.path.relpath(asset, path.parent)
            raw["digest"] = digest
            raw["identity"] = inspect_merge_source(asset)
        else:
            try:
                raw["path"] = os.path.relpath(source, path.parent)
            except ValueError:
                raw["path"] = str(source)
        raw_entries.append(raw)
    _write_json(path, {"merge_version": 2 if strict_source_integrity else 1,
                       "items": raw_entries, "output_path": output_path, "compact": compact})
    return path


def load_merge_list(path):
    path = Path(path).resolve()
    if path.stat().st_size > 16*1024*1024:
        raise ToolError("Merge list exceeds 16 MB.")
    raw = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(raw, dict) or type(raw.get("merge_version")) is not int
            or raw["merge_version"] not in (1, 2) or not isinstance(raw.get("items"), list)
            or len(raw["items"]) > 100000 or type(raw.get("compact")) is not bool or not isinstance(raw.get("output_path"), str)):
        raise ToolError("Invalid or unsupported merge list.")
    raw["strict_source_integrity"] = raw["merge_version"] == 2
    ids = set()
    for entry in raw["items"]:
        if (not isinstance(entry, dict) or any(not isinstance(entry.get(key), str) for key in ("id", "path", "label", "selection"))
                or not isinstance(entry.get("identity"), dict) or type(entry.get("snapshot")) is not bool
                or type(entry.get("added")) is not int or entry["id"] in ids or not entry["path"].lower().endswith(".pdf")):
            raise ToolError("Invalid merge list item.")
        if (any(len(entry[key]) > 4096 for key in ("id", "path", "label", "selection"))
                or not isinstance(entry.get("original_path", ""), str)
                or type(entry.get("review_required", False)) is not bool
                or ("digest" in entry and not _valid_digest(entry["digest"]))
                or ("approved_source_sha256" in entry and
                    (not raw["strict_source_integrity"] or not _valid_digest(entry["approved_source_sha256"])))):
            raise ToolError("Invalid merge list source metadata.")
        ids.add(entry["id"])
        entry["path"] = os.path.abspath(os.path.join(path.parent, entry["path"]))
        entry["status"], entry["error"] = "Checking", ""
    return raw
