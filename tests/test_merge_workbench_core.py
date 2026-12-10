from __future__ import annotations

import csv
import errno
import hashlib
import json
import os
from pathlib import Path

import fitz
import pytest

from core import merge
from core.cancellation import TaskCancelled
from core.merge import (
    MergeItem,
    MergeSpec,
    export_merge_map,
    inspect_merge_source,
    load_merge_list,
    merge_pdf_items,
    save_merge_list,
    strict_pages,
)
from core.tools import ToolError


def source(path, count=5):
    with fitz.open() as pdf:
        for index in range(count):
            pdf.new_page().insert_text((30, 50), f"{path.stem} page {index+1}")
        pdf[0].insert_link({"kind": fitz.LINK_GOTO, "from": fitz.Rect(30, 30, 120, 55), "page": count-1})
        pdf[0].insert_link({"kind": fitz.LINK_GOTO, "from": fitz.Rect(130, 30, 220, 55), "page": 1})
        pdf[0].insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(230, 30, 320, 55), "uri": "https://example.org"})
        pdf[-1].set_rotation(90)
        pdf[0].add_text_annot((40, 80), "Keep annotation")
        pdf.save(path)
    return path


@pytest.mark.parametrize("value", ["0", "1-99", "5-2", "", "1,,2", "even"])
def test_strict_ranges_never_silently_clip(value):
    with pytest.raises(ToolError):
        strict_pages(value, 1 if value == "even" else 5)


def test_selected_merge_links_annotation_order_provenance(tmp_path):
    first, second = source(tmp_path/"first.pdf"), source(tmp_path/"second.pdf")
    result = merge_pdf_items(MergeSpec([MergeItem(str(first), [0, 4]), MergeItem(str(second), [2])], str(tmp_path/"out.pdf")))
    with fitz.open(result.output_path) as pdf:
        assert [p.get_text().strip() for p in pdf] == ["first page 1", "first page 5", "second page 3"]
        assert pdf[1].rotation == 90
        assert list(pdf[0].annots())[0].info["content"] == "Keep annotation"
        links = pdf[0].get_links()
        assert any(link.get("page") == 1 for link in links)
        assert any(link.get("uri") == "https://example.org" for link in links)
        assert len(links) == 2
    assert len(result.warnings) == 1
    assert [row["source_page"] for row in result.page_map] == [1, 5, 3]
    export_merge_map(result, tmp_path/"map.csv")
    with (tmp_path/"map.csv").open(encoding="utf-8-sig") as stream:
        assert len(list(csv.DictReader(stream))) == 3


def test_source_change_and_source_destination_rejected(tmp_path):
    path = source(tmp_path/"input.pdf")
    item = MergeItem(str(path), identity=inspect_merge_source(path))
    with pytest.raises(ToolError, match="cannot replace"):
        merge_pdf_items(MergeSpec([item], str(path)))
    item.identity["mtime_ns"] -= 1
    target = tmp_path/"out.pdf"
    target.write_bytes(b"existing output")
    with pytest.raises(ToolError, match="Source changed"):
        merge_pdf_items(MergeSpec([item], str(target)))
    assert target.read_bytes() == b"existing output"


def test_list_snapshot_portable_and_untrusted_schema(tmp_path):
    original = source(tmp_path/"temporary.pdf")
    item = {"id": "snapshot", "path": str(original), "label": "Open PDF", "selection": "all",
            "snapshot": True, "added": 0, "identity": {}}
    item["identity"] = inspect_merge_source(original)
    saved = save_merge_list(tmp_path/"list.pdmerge", [item])
    original.unlink()
    raw = load_merge_list(saved)
    assert Path(raw["items"][0]["path"]).parent == tmp_path/"list.assets"
    assert Path(raw["items"][0]["path"]).is_file()
    saved.write_text('{"merge_version":99}', encoding="utf-8")
    with pytest.raises(ToolError):
        load_merge_list(saved)


def test_twenty_sources_selected_pages_keep_originals_unchanged(tmp_path):
    paths = [source(tmp_path/f"letter-{i:02}.pdf") for i in range(20)]
    hashes = [hashlib.sha256(p.read_bytes()).digest() for p in paths]
    result = merge_pdf_items(MergeSpec([MergeItem(str(p), [0, 2, 4]) for p in paths], str(tmp_path/"delivery.pdf")))
    with fitz.open(result.output_path) as pdf:
        assert pdf.page_count == 60
        assert [page.get_text().strip() for page in pdf] == [f"letter-{i:02} page {p}" for i in range(20) for p in (1, 3, 5)]
    assert [hashlib.sha256(p.read_bytes()).digest() for p in paths] == hashes
    assert len(result.page_map) == 60


def _approved_file(path):
    with fitz.open() as doc:
        doc.new_page().insert_text((30, 50), "ALPHA")
        doc.save(path, deflate=False)
    data = path.read_bytes()
    replace = data.replace(b"414c504841", b"4f4d454741", 1)
    assert len(replace) == len(data) and replace != data
    item = MergeItem(str(path), [0], identity=inspect_merge_source(path),
                     source_sha256=hashlib.sha256(data).hexdigest())
    return item, replace


def test_strict_merge_rejects_changed_bytes_with_original_size_time_and_count(tmp_path):
    path, output = tmp_path / "source.pdf", tmp_path / "out.pdf"
    item, replacement = _approved_file(path)
    time = path.stat()
    path.write_bytes(replacement)
    os.utime(path, ns=(time.st_atime_ns, time.st_mtime_ns))
    assert inspect_merge_source(path) == item.identity
    output.write_bytes(b"previous output")
    spec = MergeSpec([item], str(output), strict_source_integrity=True)
    with pytest.raises(ToolError, match="Source changed") as error:
        merge_pdf_items(spec)
    assert error.value.item_id == item.id
    assert output.read_bytes() == b"previous output"


def test_strict_merge_uses_verified_copy_and_maps_original_source(tmp_path):
    path, output = tmp_path / "source.pdf", tmp_path / "out.pdf"
    item, replacement = _approved_file(path)
    spec = MergeSpec([item], str(output), strict_source_integrity=True)

    def changed(_done, _total, message):
        if message.startswith("Merging"):
            path.write_bytes(replacement)

    result = merge_pdf_items(spec, progress=changed)
    with fitz.open(output) as doc:
        assert doc[0].get_text().strip() == "ALPHA"
    assert result.page_map[0]["source_file"] == str(path.resolve())
    assert path.read_bytes() == replacement


def test_strict_merge_verifies_selected_path_instead_of_early_resolved_name(tmp_path, monkeypatch):
    selected, original, output = (tmp_path / name for name in ("selected.pdf", "original.pdf", "out.pdf"))
    item, replacement = _approved_file(original)
    selected.write_bytes(original.read_bytes())
    item.path = str(selected)
    old_resolve = Path.resolve

    def resolve(path, *args, **kwargs):
        # Model the canonicalisation of a selected link before it is retargeted.
        return original if path == selected else old_resolve(path, *args, **kwargs)

    def swap_path(_done, _total, message):
        if message == "Verifying selected.pdf" or message == "Verifying original.pdf":
            selected.write_bytes(replacement)

    monkeypatch.setattr(Path, "resolve", resolve)
    with pytest.raises(ToolError, match="Source changed"):
        merge_pdf_items(
            MergeSpec([item], str(output), strict_source_integrity=True), progress=swap_path,
        )
    assert not output.exists()


def test_merge_late_collision_preserves_new_destination(tmp_path):
    path, output = tmp_path / "source.pdf", tmp_path / "out.pdf"
    item, _ = _approved_file(path)
    spec = MergeSpec([item], str(output), overwrite=False)

    def other_writer(_done, _total, message):
        if message.startswith("Validating"):
            output.write_bytes(b"other writer")

    with pytest.raises(ToolError, match="already exists"):
        merge_pdf_items(spec, progress=other_writer)
    assert output.read_bytes() == b"other writer"
    assert set(tmp_path.iterdir()) == {path, output}


def test_strict_merge_list_preserves_policy_but_never_serializes_preview_temp_path(tmp_path):
    path = tmp_path / "source.pdf"
    item, _ = _approved_file(path)
    entry = {
        "id": item.id, "path": item.path, "label": "Source", "selection": "all",
        "snapshot": False, "added": 1, "identity": item.identity,
        "approved_source_sha256": item.source_sha256, "review_snapshot": str(tmp_path / "temporary.pdf"),
    }
    name = tmp_path / "list.pdmerge"
    save_merge_list(name, [entry], strict_source_integrity=True)
    serialized = json.loads(name.read_text(encoding="utf-8"))
    assert serialized["merge_version"] == 2
    assert serialized["items"][0]["approved_source_sha256"] == item.source_sha256
    assert "temporary.pdf" not in name.read_text(encoding="utf-8")
    loaded = load_merge_list(name)
    assert loaded["strict_source_integrity"] is True
    assert loaded["items"][0]["status"] == "Checking"
    serialized["items"][0]["approved_source_sha256"] = "invalid"
    name.write_text(json.dumps(serialized), encoding="utf-8")
    with pytest.raises(ToolError, match="metadata"):
        load_merge_list(name)


def test_cancelled_copy_discards_snapshot_and_preserves_previous_output(tmp_path, monkeypatch):
    path, output = tmp_path / "source.pdf", tmp_path / "out.pdf"
    item, _ = _approved_file(path)
    output.write_bytes(b"previous output")
    monkeypatch.setattr(merge, "_COPY_CHUNK_BYTES", 128)
    cancelled = False
    scratch = []
    original_capture = merge.capture_verified_merge_source

    def captured(path, directory, **kwargs):
        scratch.append(Path(directory))
        return original_capture(path, directory, **kwargs)

    def progress(_done, _total, message):
        nonlocal cancelled
        if message.startswith("Verifying") and "%" in message:
            cancelled = True

    monkeypatch.setattr(merge, "capture_verified_merge_source", captured)
    spec = MergeSpec([item], str(output), strict_source_integrity=True)
    with pytest.raises(TaskCancelled):
        merge_pdf_items(spec, progress=progress, is_cancelled=lambda: cancelled)
    assert scratch and all(not directory.exists() for directory in scratch)
    assert output.read_bytes() == b"previous output"
    assert set(tmp_path.iterdir()) == {path, output}


def test_verified_capture_rejects_source_changed_during_copy(tmp_path, monkeypatch):
    path = tmp_path / "source.pdf"
    item, replacement = _approved_file(path)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(merge, "_COPY_CHUNK_BYTES", 128)

    def change_source(_done, _total):
        path.write_bytes(replacement)

    with pytest.raises(ToolError, match="Source changed"):
        merge.capture_verified_merge_source(path, scratch, expected_sha256=item.source_sha256, progress=change_source)
    assert list(scratch.iterdir()) == []


def test_strict_merge_cleans_completed_snapshots_after_disk_full(tmp_path, monkeypatch):
    first, second, output = (tmp_path / name for name in ("first.pdf", "second.pdf", "out.pdf"))
    items = [_approved_file(path)[0] for path in (first, second)]
    output.write_bytes(b"previous output")
    captured_paths = []
    original_capture = merge.capture_verified_merge_source

    def fail_second(path, directory, **kwargs):
        if path == second:
            raise OSError(errno.ENOSPC, "disk full")
        result = original_capture(path, directory, **kwargs)
        captured_paths.append(result.path)
        return result

    monkeypatch.setattr(merge, "capture_verified_merge_source", fail_second)
    spec = MergeSpec(items, str(output), strict_source_integrity=True)
    with pytest.raises(ToolError, match="second.pdf.*disk full"):
        merge_pdf_items(spec)
    assert captured_paths and all(not path.parent.exists() for path in captured_paths)
    assert output.read_bytes() == b"previous output"
    assert set(tmp_path.iterdir()) == {first, second, output}


def test_normal_merge_does_not_capture_source(tmp_path, monkeypatch):
    path, output = tmp_path / "source.pdf", tmp_path / "out.pdf"
    item, _ = _approved_file(path)

    def unexpected_capture(*_args, **_kwargs):
        pytest.fail("Normal merge must not copy or hash the source.")

    monkeypatch.setattr(merge, "capture_verified_merge_source", unexpected_capture)
    result = merge_pdf_items(MergeSpec([item], str(output)))
    assert result.page_count == 1


def test_merge_protects_destination_alias(tmp_path):
    path = tmp_path / "source.pdf"
    item, _ = _approved_file(path)
    alias = tmp_path / "alias.pdf"
    try:
        alias.hardlink_to(path)
    except PermissionError:
        pytest.skip("Windows sandbox denies hard link creation.")
    with pytest.raises(ToolError, match="cannot replace"):
        merge_pdf_items(MergeSpec([item], str(alias)))
    assert os.path.samefile(alias, path)
