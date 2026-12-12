"""Native AFP engineering through the same private worker used by the viewer."""
import hashlib
import json
import os
import subprocess

import pytest
from openpyxl import load_workbook

from afp.contracts import FrameDecoder, envelope
from afp.snapshot import Snapshot
from tests.test_afp_worker import ENGINE, PYTHON, launch

pytestmark = pytest.mark.skipif(not PYTHON.exists(), reason="Independent AFP development runtime not provisioned")


def make_grouped_afp(path, group_lengths=(2, 2, 2), *, mode=2, page_triplet=False):
    script = """
from pathlib import Path
from sys import argv
from afpstudio.testing import synthetic as sf
mode = int(argv[2])
data = sf.bdt() + sf.bfm() + sf.bmm('STOCK') + sf.mdd(210, 297)
subgroups = [(1, 1, 1)] if mode == 1 else [(1, 1, 1), (1, 1, 2)]
data += sf.mcc(subgroups) + sf.mmc(1, mode, source_selector=3)
if mode != 1:
    data += sf.mmc(2, mode, source_selector=3)
data += sf.structured_field(0xD3ACAF, b'\\0' * 6) + sf.emm('STOCK') + sf.efm() + sf.imm('STOCK')
first_page = sf.bpg()
if argv[3] == 'True':
    first_page = sf.structured_field(0xD3A8AF, sf.encode_name('PAGE0001') + sf.triplet(0x56, b'\\0\\0\\1'))
for number, count in enumerate(map(int, argv[4:]), 1):
    name = f'GROUP{number:03d}'
    page = first_page + sf.pgd(210, 297) + sf.ptx_text([(name, 120)]) + sf.epg()
    data += sf.bng(name) + page * count + sf.eng(name)
Path(argv[1]).write_bytes(data + sf.edt())
"""
    subprocess.run([str(PYTHON), "-c", script, str(path), str(mode), str(page_triplet), *map(str, group_lengths)],
                   cwd=ENGINE, env={**os.environ, "PYTHONPATH": str(ENGINE / "backend")},
                   check=True, timeout=20)


def run_requests(snapshot, operations):
    packets = [envelope(snapshot.session_id, 0, snapshot.sha256, op, payload)
               for op, payload in [("open", {}), *operations, ("close", {})]]
    result = launch(snapshot, packets)
    assert result.returncode == 0, result.stderr[-1400:]
    return {response["operation"]: (response["kind"], response["payload"])
            for response in FrameDecoder().feed(result.stdout) if response["kind"] in {"result", "error"}}


def mixed_groups(path, tray=3, *, split=False, suffix="A"):
    script = """
from pathlib import Path
from sys import argv
from afpstudio.testing import synthetic as sf
data = sf.bdt() + sf.bfm()
for name, mode, selector in [('WHITE', 1, 1), ('BLUE', 2, int(argv[2]))]:
    data += sf.bmm(name) + sf.mdd(210, 297)
    data += sf.mcc([(1,1,1)] if mode == 1 else [(1,1,1), (1,1,2)])
    data += sf.mmc(1, mode, source_selector=selector)
    if mode != 1:
        data += sf.mmc(2, mode, source_selector=selector)
    data += sf.structured_field(0xD3ACAF, bytes(6)) + sf.emm(name)
data += sf.efm()
for i, (name, pages) in enumerate([('WHITE', 1), ('BLUE', 1 if argv[3]=='True' else 2), (None, 2)]):
    label = argv[4] + str(i)
    if name:
        data += sf.imm(name)
    page = sf.bpg() + sf.pgd(210,297) + sf.ptx_text([(label,120)]) + sf.epg()
    data += sf.bng(label) + page * pages + sf.eng(label)
Path(argv[1]).write_bytes(data + sf.edt())
"""
    subprocess.run([str(PYTHON), "-c", script, str(path), str(tray), str(split), suffix],
                   cwd=ENGINE, env={**os.environ, "PYTHONPATH": str(ENGINE / "backend")}, check=True, timeout=20)


def approved_output(snapshot, options):
    status, plan = run_requests(snapshot, [("engineering_plan", options)])["engineering_plan"]
    assert status == "result", plan
    status, result = run_requests(snapshot, [
        ("engineering_export", {**options, "plan_sha256": plan["plan_sha256"]})
    ])["engineering_export"]
    assert status == "result", result
    evidence = json.loads((snapshot.directory / result["verification"]["path"]).read_bytes())
    raw = (snapshot.directory / result["afp"]["path"]).read_bytes()
    assert hashlib.sha256(raw).hexdigest() == evidence["sha256"]
    return plan, raw, evidence, snapshot.directory / result["report"]["path"]


def test_mixed_group_reorder_replays_inherited_media_and_preserves_sides(tmp_path):
    source = tmp_path / "switch.afp"
    mixed_groups(source)
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    try:
        plan, raw, evidence, _ = approved_output(snapshot, {"groups": [3, 1, 2]})
        assert plan["pages"] == 5
        assert [row["medium_map"] for row in plan["preview"]] == ["BLUE", "WHITE", "BLUE"]
        assert raw.count(bytes.fromhex("D3ABCC") + bytes(3) + "BLUE    ".encode("cp500")) == 2
        assert evidence["visual_sample_pages"] == [1, 2, 3, 4, 5]
    finally:
        snapshot.cleanup()


def test_mixed_group_rejects_start_on_duplex_back(tmp_path):
    source = tmp_path / "split.afp"
    mixed_groups(source, split=True)
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    try:
        status, error = run_requests(snapshot, [("engineering_plan", {"groups": [3]})])["engineering_plan"]
        assert status == "error" and "duplex sheet" in error["message"]
    finally:
        snapshot.cleanup()


@pytest.mark.parametrize("kind", ["merge", "replace"])
def test_cross_file_review_binds_both_inputs_and_preserves_content(tmp_path, kind):
    first, other = tmp_path / "first.afp", tmp_path / "other.afp"
    mixed_groups(first)
    mixed_groups(other, 2 if kind == "replace" else 3, suffix="B")
    primary, second = (Snapshot.create(path, tmp_path / "sessions") for path in (first, other))
    try:
        options = {"kind": kind, "groups": [], "peer": second.engineering_reference()}
        if kind == "replace":
            options["medium_map"] = "BLUE"
        plan, raw, evidence, path = approved_output(primary, options)
        assert evidence["peer_sha256"] == second.sha256
        assert evidence["pages"] == (10 if kind == "merge" else 5)
        if kind == "replace":
            assert raw == first.read_bytes().replace(b"\xe1\x03", b"\xe1\x02")
            assert "0x03" in plan["detail"] and "0x02" in plan["detail"]
        else:
            assert raw.index("A2      ".encode("cp500")) < raw.index("B0      ".encode("cp500"))
            book = load_workbook(path, read_only=True)
            try:
                rows = list(book["Group Mapping"].values)
                assert [row[rows[0].index("Source SHA-256")] for row in rows[1:]] == [
                    primary.sha256] * 3 + [second.sha256] * 3
            finally:
                book.close()
        second.path.write_bytes(first.read_bytes())
        status, _ = run_requests(primary, [
            ("engineering_export", {**options, "plan_sha256": plan["plan_sha256"]})
        ])["engineering_export"]
        assert status == "error"
    finally:
        primary.cleanup()
        second.cleanup()


@pytest.mark.parametrize(("kind", "tray"), [("merge", 2), ("replace", 7)])
def test_pair_review_blocks_resource_conflict_and_reserved_tray(tmp_path, kind, tray):
    first, other = tmp_path / "first.afp", tmp_path / "other.afp"
    mixed_groups(first)
    mixed_groups(other, tray, suffix="B")
    primary, second = (Snapshot.create(path, tmp_path / "sessions") for path in (first, other))
    try:
        options = {"kind": kind, "groups": [], "peer": second.engineering_reference(), "medium_map": "BLUE"}
        status, error = run_requests(primary, [("engineering_plan", options)])["engineering_plan"]
        assert status == "error" and "conflict" in error["message"]
        options["peer"]["directory"] = "../" + second.directory.name
        status, error = run_requests(primary, [("engineering_plan", options)])["engineering_plan"]
        assert status == "error" and "Reopen" in error["message"]
    finally:
        primary.cleanup()
        second.cleanup()


@pytest.mark.parametrize(("kind", "reason"), [
    ("merge", "incomplete duplex sheet"), ("replace", "Only a CALL TRAY change"),
])
def test_pair_review_preserves_sheet_boundaries_and_non_tray_controls(tmp_path, kind, reason):
    source, other = tmp_path / "source.afp", tmp_path / "peer.afp"
    make_grouped_afp(source, (2, 1))
    make_grouped_afp(other, (2, 2), mode=1 if kind == "replace" else 2)
    primary, second = (Snapshot.create(path, tmp_path / "sessions") for path in (source, other))
    try:
        options = {"kind": kind, "groups": [], "peer": second.engineering_reference(), "medium_map": "STOCK"}
        status, error = run_requests(primary, [("engineering_plan", options)])["engineering_plan"]
        assert status == "error" and reason in error["message"], error
        assert list(primary.directory.glob("*.afp")) == [primary.path]
    finally:
        primary.cleanup()
        second.cleanup()


def test_organizer_publishes_exact_group_bytes_and_checks_media_and_preview(tmp_path):
    source = tmp_path / "grouped.afp"
    make_grouped_afp(source)
    original = source.read_bytes()
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    try:
        requests = run_requests(snapshot, [("engineering_groups", {}), ("resource_inventory", {}),
                                           ("engineering_plan", {"groups": [3, 1]})])
        kind, plan = requests["engineering_plan"]
        assert kind == "result", plan
        rows = requests["engineering_groups"][1]["items"]
        assert [(row["first"], row["last"]) for row in rows] == [(1, 2), (3, 4), (5, 6)]
        assert plan["pages"] == 4 and plan["groups"] == 2
        assert requests["resource_inventory"][0] == "result"
        kind, bundle = run_requests(snapshot, [
            ("engineering_export", {"groups": [3, 1], "plan_sha256": plan["plan_sha256"]})
        ])["engineering_export"]
        assert kind == "result", bundle
        output = snapshot.directory / bundle["afp"]["path"]
        one, two, three = [row["offset"] for row in rows]
        trailer = original.rfind(bytes.fromhex("D3A9A8")) - 3
        assert output.read_bytes() == original[:one] + original[three:trailer] + original[one:two] + original[trailer:]
        assert source.read_bytes() == original
        evidence = json.loads((snapshot.directory / bundle["verification"]["path"]).read_bytes())
        assert evidence["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
        assert evidence["visual_sample_pages"] == [1, 2, 3, 4]
        with (snapshot.directory / bundle["report"]["path"]).open("rb") as stream:
            report = load_workbook(stream, read_only=True)
            try:
                assert [row[1] for row in report["Group Mapping"].values][1:] == [3, 1]
            finally:
                report.close()
    finally:
        snapshot.cleanup()


def test_organizer_rejects_split_duplex_and_unreviewed_exports(tmp_path):
    source = tmp_path / "split.afp"
    make_grouped_afp(source, (1, 3, 2))
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    try:
        replies = run_requests(snapshot, [
            ("engineering_plan", {"groups": [2]}),
            ("engineering_export", {"groups": [3], "plan_sha256": "0" * 64}),
        ])
        kind, payload = replies["engineering_plan"]
        assert kind == "error" and "split a duplex sheet" in payload["message"]
        kind, payload = replies["engineering_export"]
        assert kind == "error" and "Review the plan again" in payload["message"]
        assert [path.name for path in snapshot.directory.glob("*.afp")] == ["source.afp"]
    finally:
        snapshot.cleanup()


def test_review_blocks_group_reorder_with_explicit_medium_map_page_number(tmp_path):
    source = tmp_path / "explicit-page-context.afp"
    make_grouped_afp(source, mode=1, page_triplet=True)
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    try:
        kind, payload = run_requests(
            snapshot, [("engineering_plan", {"groups": [3, 1]})],
        )["engineering_plan"]
        assert kind == "error" and "page placement" in payload["message"].lower(), payload
    finally:
        snapshot.cleanup()


@pytest.mark.parametrize("variant", ["resource", "explicit_tle"])
def test_review_blocks_document_extraction_with_unverified_dependencies(tmp_path, variant):
    source = tmp_path / "dependent.afp"
    script = """
from pathlib import Path
from sys import argv
from afpstudio.testing import synthetic as sf
data = sf.DocumentSpec(medium_maps=[sf.MediumMapSpec(name='STOCK')], page_invokes=['STOCK']).build()
if argv[2] == 'resource':
    field = sf.structured_field(0xD3AFD8, sf.encode_name('OVERLAY') + bytes(6))
else:
    field = sf.structured_field(0xD3A090, sf.fqn_triplet(0x87, 'OTHER'))
Path(argv[1]).write_bytes(data.replace(sf.epg(), field + sf.epg()))
"""
    subprocess.run([str(PYTHON), "-c", script, str(source), variant], cwd=ENGINE,
                   env={**os.environ, "PYTHONPATH": str(ENGINE / "backend")}, check=True, timeout=20)
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    try:
        kind, payload = run_requests(
            snapshot, [("engineering_plan", {"kind": "documents", "groups": [1]})],
        )["engineering_plan"]
        if variant == "explicit_tle" and kind == "result":
            approved = {"kind": "documents", "groups": [1], "plan_sha256": payload["plan_sha256"]}
            exported, _ = run_requests(snapshot, [("engineering_export", approved)])["engineering_export"]
            assert exported == "error", "Export preserved a TLE pointing to an unverified target"
        assert kind == "error", payload
        expected = "0xD3AFD8" if variant == "resource" else "TLE"
        assert expected in payload["message"]
    finally:
        snapshot.cleanup()


def test_engineering_copy_and_complete_document_extraction(tmp_path):
    source = tmp_path / "two-documents.afp"
    second = tmp_path / "second.afp"
    script = """
from pathlib import Path
from sys import argv
from afpstudio.testing import synthetic as sf
def job(name):
    return sf.DocumentSpec(medium_maps=[sf.MediumMapSpec(name=name)], page_invokes=[name]*2).build()
other = job('PAPER2')
# A NOP contains the same bytes as the map name and must survive aliasing.
other = other[:9] + sf.structured_field(0xD3EEEE, sf.encode_name("PAPER2")) + other[9:]
Path(argv[1]).write_bytes(job('Z0000001') + other)
Path(argv[2]).write_bytes(other)
"""
    subprocess.run([str(PYTHON), "-c", script, str(source), str(second)],
                   cwd=ENGINE, env={**os.environ, "PYTHONPATH": str(ENGINE / "backend")},
                   check=True, timeout=20)
    snapshot = Snapshot.create(source, tmp_path / "sessions")
    first = tmp_path / "first.afp"
    first.write_bytes(source.read_bytes()[:-second.stat().st_size])
    left = Snapshot.create(first, tmp_path / "sessions")
    right = Snapshot.create(second, tmp_path / "sessions")
    try:
        options = {"kind": "merge_documents", "groups": [], "peer": right.engineering_reference()}
        _, raw, evidence, report_path = approved_output(left, options)
        assert raw == source.read_bytes() and evidence["documents"] == 2
        book = load_workbook(report_path, read_only=True)
        try:
            rows = list(book["Document Mapping"].values)
            assert [row[7] for row in rows[1:]] == [left.sha256, right.sha256]
        finally:
            book.close()
        status, error = run_requests(snapshot, [("engineering_plan", options)])["engineering_plan"]
        assert status == "error" and "conflict" in error["message"]
        plan, renamed, proof, _ = approved_output(snapshot, {**options, "kind": "merge_rename"})
        assert "PAPER2" in plan["detail"] and proof["renamed_fields"] == 4
        assert proof["medium_map_aliases"] == ["PAPER2 → Z0000002"]
        donor = second.read_bytes()
        assert donor[18:26] == "PAPER2  ".encode("cp500")
        assert renamed == source.read_bytes() + donor[:26] + donor[26:].replace(
            "PAPER2  ".encode("cp500"), "Z0000002".encode("cp500"))
        for selection, expected in (
            ({"kind": "copy", "groups": []}, source),
            ({"kind": "documents", "groups": [2]}, second),
        ):
            kind, plan = run_requests(snapshot, [("engineering_plan", selection)])["engineering_plan"]
            assert kind == "result", plan
            kind, bundle = run_requests(snapshot, [
                ("engineering_export", {**selection, "plan_sha256": plan["plan_sha256"]}),
            ])["engineering_export"]
            assert kind == "result", bundle
            assert (snapshot.directory / bundle["afp"]["path"]).read_bytes() == expected.read_bytes()
    finally:
        snapshot.cleanup()
        left.cleanup()
        right.cleanup()


def test_native_export_detects_same_size_snapshot_replacement(tmp_path):
    source = tmp_path / "grouped.afp"
    make_grouped_afp(source)
    script = """
import os
from pathlib import Path
from sys import argv
from afpstudio.document_model.model import DocumentStore
from afpstudio.engineering.organizer import Organizer, OrganizerError
from afpstudio.services.contracts import ServiceContext
path = Path(argv[1])
store = DocumentStore()
doc = store.open(path)
context = ServiceContext()
organizer = Organizer(doc, context)
plan = organizer.plan([1], context)
raw = path.read_bytes()
before = path.stat()
changed = raw.replace('GROUP001'.encode('cp500'), 'GROUP888'.encode('cp500'))
assert changed != raw and len(changed) == len(raw)
path.write_bytes(changed)
os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
doc.check_sources()
destination = path.with_name('blocked.afp')
try:
    organizer.write(plan, destination, context)
except OrganizerError as exc:
    assert 'snapshot changed' in str(exc)
else:
    raise AssertionError('Accepted different bytes under the original plan')
assert not destination.exists()
"""
    result = subprocess.run([str(PYTHON), "-c", script, str(source)], cwd=ENGINE,
                            env={**os.environ, "PYTHONPATH": os.pathsep.join([
                                str(ENGINE / "backend"), str(ENGINE / "backend/vendor/readafp/src"),
                            ])},
                            capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr


def test_document_plan_rejects_external_formdef_dependency(tmp_path):
    source, form = tmp_path / "external.afp", tmp_path / "stock.afp"
    script = """
from pathlib import Path
from sys import argv
from afpstudio.testing import synthetic as sf
def output(at, data):
    Path(argv[at]).write_bytes(data)
output(1, sf.bdt()+sf.imm('STOCK')+sf.bpg()+sf.pgd(210,297)+sf.epg()+sf.edt())
output(2, sf.bfm()+sf.bmm('STOCK')+sf.mdd(210,297)+sf.mcc([(1,1,1)])
       +sf.mmc(1,1,source_selector=2)+sf.emm('STOCK')+sf.efm())
"""
    subprocess.run([str(PYTHON), "-c", script, str(source), str(form)], cwd=ENGINE,
                   env={**os.environ, "PYTHONPATH": str(ENGINE / "backend")}, check=True, timeout=20)
    snapshot = Snapshot.create(source, tmp_path / "sessions", form_defs=(form,))
    try:
        packets = [
            envelope(snapshot.session_id, 0, snapshot.sha256, "open", {"form_defs": ["form-000.afp"]}),
            envelope(snapshot.session_id, 0, snapshot.sha256, "resource_inventory", {}),
            envelope(snapshot.session_id, 0, snapshot.sha256, "engineering_plan", {"kind": "documents", "groups": [1]}),
        ]
        result = launch(snapshot, packets)
        frames = FrameDecoder().feed(result.stdout)
        inventory = next(packet["payload"] for packet in frames
                         if packet["kind"] == "result" and packet["operation"] == "resource_inventory")
        external = [row for row in inventory["items"] if row.get("source") == 1]
        assert {row["kind"] for row in external} == {"FormDef", "medium map"}
        response = frames[-1]
        assert response["operation"] == "engineering_plan" and response["kind"] == "error"
        assert "without external FormDefs" in response["payload"]["message"]
    finally:
        snapshot.cleanup()


def engineering_fixture(path, kind, variant="source"):
    script = """
from pathlib import Path
from sys import argv
from afpstudio.testing import synthetic as sf
kind, variant = argv[2:]
data = sf.bdt()
if kind in ("replace_overlay", "replace_segment"):
    name = sf.encode_name("STAMP")
    begin, include = ((0xD3A8DF, 0xD3AFD8) if kind == "replace_overlay" else (0xD3A85F, 0xD3AF5F))
    resource = (sf.structured_field(begin, name) + sf.ptx_text([(variant, 600)])
                + sf.structured_field(begin + 256))
    data += resource * (2 if variant == "duplicate" else 1)
    ref = sf.structured_field(include, name + bytes(6))
else:
    ref = b""
data += sf.bfm() + sf.bmm("STOCK") + sf.mdd(210,297)
if kind == "copies":
    start = 4 if variant == "gap" else 3
    groups = [(1,2,1), (1,2,1), (start,4,2), (start,4,2)]
    if variant == "mismatch":
        groups[-1] = (start,5,2)
    if variant == "overlap":
        groups[2:] = [(2,4,2), (2,4,2)]
    data += sf.mcc(groups) + sf.mmc(1,2,source_selector=1) + sf.mmc(2,2,source_selector=3)
else:
    data += sf.mcc([(1,1,1)]) + sf.mmc(1,1,source_selector=1)
data += sf.structured_field(0xD3ACAF, bytes(6)) + sf.emm("STOCK") + sf.efm() + sf.imm("STOCK")
for i in range(3):
    label = f"G{i}"
    page = sf.bpg() + sf.pgd(210,297) + sf.ptx_text([(label,120)]) + (ref if i != 1 else b"") + sf.epg()
    data += sf.bng(label) + page * 2 + sf.eng(label)
Path(argv[1]).write_bytes(data + sf.edt())
"""
    subprocess.run([str(PYTHON), "-c", script, str(path), kind, variant], cwd=ENGINE,
                   env={**os.environ, "PYTHONPATH": str(ENGINE / "backend")}, check=True, timeout=20)


@pytest.mark.parametrize("kind", ["replace_overlay", "replace_segment"])
def test_direct_resource_swap_is_byte_exact_and_tracks_includes(tmp_path, kind):
    first, second = tmp_path / "left.afp", tmp_path / "right.afp"
    engineering_fixture(first, kind)
    engineering_fixture(second, kind, "replacement")
    left, right = (Snapshot.create(p, tmp_path / "sessions") for p in (first, second))
    try:
        options = {"kind": kind, "groups": [], "resource_name": "STAMP", "peer": right.engineering_reference()}
        plan, raw, evidence, _ = approved_output(left, options)
        assert "STAMP" in plan["detail"] and evidence["affected_pages"] == 4
        assert raw == second.read_bytes() and evidence["changed_sample_pages"] == [1, 2, 5, 6]
        assert evidence["original_resource_sha256"] != evidence["replacement_resource_sha256"]
        engineering_fixture(second, kind, "duplicate")
        duplicate = Snapshot.create(second, tmp_path / "sessions")
        try:
            options["peer"] = duplicate.engineering_reference()
            status, error = run_requests(left, [("engineering_plan", options)])["engineering_plan"]
            assert status == "error" and "duplicate" in error["message"].lower()
        finally:
            duplicate.cleanup()
    finally:
        left.cleanup()
        right.cleanup()


@pytest.mark.parametrize("variant", ["valid", "gap", "overlap", "mismatch"])
def test_group_reorder_copy_ranges(tmp_path, variant):
    path = tmp_path / "copies.afp"
    engineering_fixture(path, "copies", variant)
    snapshot = Snapshot.create(path, tmp_path / "sessions")
    try:
        options = {"kind": "groups", "groups": [3, 1, 2]}
        if variant != "valid":
            status, _ = run_requests(snapshot, [("engineering_plan", options)])["engineering_plan"]
            assert status == "error"
        else:
            plan, raw, _, report = approved_output(snapshot, options)
            assert plan["preview"][0]["copies"] == 4
            assert plan["preview"][0]["copy_trays"] == "1–2 → 1, 3–4 → 3"
            assert raw[:raw.index(b"\xd3\xa8\xad")] == path.read_bytes()[:path.read_bytes().index(b"\xd3\xa8\xad")]
            book = load_workbook(report, read_only=True)
            try:
                assert list(book["Group Mapping"].values)[1][-1] == 4
            finally:
                book.close()
    finally:
        snapshot.cleanup()


def make_font_source(path, variant):
    script = """
import io
from pathlib import Path
from sys import argv
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from afpstudio.testing import synthetic as sf
variant = argv[2]
font = FontBuilder(1000, isTTF=True)
font.setupGlyphOrder([".notdef", "mark"])
font.setupCharacterMap({0x4e2e if variant == 'missing' else 0x4e2d: "mark"})
pen = TTGlyphPen(None)
pen.moveTo((0, 0))
pen.lineTo((400, 0))
pen.lineTo((400, 200 if variant == 'source' else 600))
pen.closePath()
font.setupGlyf({".notdef": TTGlyphPen(None).glyph(), "mark": pen.glyph()})
font.setupHorizontalMetrics({".notdef": (500, 0), "mark": (700 if variant == "wide" else 600, 0)})
font.setupHorizontalHeader(ascent=800, descent=-200)
face = "Test Regular"
font.setupNameTable({"familyName": "Test", "styleName": "Regular", "fullName": face, "psName": "Test-Regular"})
font.setupOS2()
font.setupPost()
buffer = io.BytesIO()
font.save(buffer)
token = sf.encode_name("FONT0001")
header = sf.triplet(0x10, bytes.fromhex("00410000a80006072b12000401013300000000000000"))
def fqn(tag):
    return sf.triplet(2, bytes([tag,0])+face.encode("utf-16-be"))
def field(tag, content):
    return sf.structured_field(tag,content)
object_data = field(0xd3a892, token+header+fqn(1)) + field(0xd3ee92,buffer.getvalue()) + field(0xd3a992,token)
mapping = sf.triplet(0x8b,bytes.fromhex("002000a000c80000000300010000"))+fqn(0xde)+sf.triplet(2,bytes([190,0,1]))
page = sf.bpg()+sf.pgd(25.4,38.1,units_per_base=14400)
page += field(0xd3abc3,(len(mapping)+2).to_bytes(2,'big')+mapping)
page += field(0xd3a69b,bytes.fromhex("00003840384005a008700000"))+field(0xd3a89b,sf.encode_name("TEXT"))
page += field(0xd3ee9b, bytes.fromhex("2bd304c700c804d3032003f10106da4e2d4e2d"))
page += field(0xd3a99b,sf.encode_name("TEXT"))+sf.epg()
Path(argv[1]).write_bytes(sf.bdt()+object_data+page*2+sf.edt())
"""
    subprocess.run([str(PYTHON), "-c", script, str(path), variant], cwd=ENGINE,
                   env={**os.environ, "PYTHONPATH": str(ENGINE / "backend")}, check=True, timeout=20)


@pytest.mark.parametrize("variant", ["replacement", "missing", "wide"])
def test_font_replacement_checks_used_glyphs_and_metrics(tmp_path, variant):
    first, second = tmp_path / "left.afp", tmp_path / "right.afp"
    make_font_source(first, "source")
    make_font_source(second, variant)
    left, right = (Snapshot.create(p, tmp_path / "sessions") for p in (first, second))
    try:
        options = {"kind": "replace_font", "groups": [], "resource_name": "FONT0001",
                   "peer": right.engineering_reference()}
        if variant != "replacement":
            status, error = run_requests(left, [("engineering_plan", options)])["engineering_plan"]
            assert status == "error" and "glyph" in error["message"].lower()
        else:
            plan, raw, proof, _ = approved_output(left, options)
            assert raw == second.read_bytes() and "FONT0001" in plan["detail"]
            assert proof["changed_sample_pages"] == [1, 2] and proof["verified_characters"] == 1
    finally:
        left.cleanup()
        right.cleanup()
