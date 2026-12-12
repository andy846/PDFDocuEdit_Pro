"""Fitted text uses the same layout in preview, review and generated PDF."""

import copy
from pathlib import Path

import pymupdf as fitz
import pytest

from composition.engine.renderer import render_preview
from composition.overlay.model import EnvelopeSpec, OverlayJob, OverlayObject
from composition.overlay.renderer import render_preview as render_overlay
from composition.pdf_source.model import EnvelopeSettings
from composition.pdf_source.source import inspect_source
from composition.production.model import ProductionJob
from composition.review.service import create_review, review_rows, validate_snapshot
from composition.template.model import CompositionError, Element, FontSpec, Template
from tests.composition.test_production_review import context
from tests.production_approval import generate, overlay_generate


def _template(minimum=None):
    element = Element(id="fit", value="Long name\nSecond line", height_mm=8, font=FontSpec(size_pt=14))
    if minimum is not None:
        element.min_text_size_pt = minimum
    return Template(elements=[element], record_mode="generated", generated_count=1)


def test_opt_in_uses_full_text_at_a_readable_size_and_persists():
    with pytest.raises(CompositionError, match="overflows"):
        render_preview(_template(), {})
    template = _template(8.0)
    assert "min_text_size_pt" not in _template().to_dict()["pages"][0]["elements"][0]
    template = Template.from_dict(template.to_dict())
    assert template.elements[0].min_text_size_pt == 8.0
    details = []
    raw = render_preview(template, {}, text_fits=details)
    assert len(details) == 1 and details[0]["object"] == "fit"
    size = details[0]["size_pt"]
    assert 8.0 <= size < 14.0
    with fitz.open(stream=raw, filetype="pdf") as doc:
        assert doc[0].get_text().splitlines() == ["Long name", "Second line"]
        spans = [span for block in doc[0].get_text("dict")["blocks"] for line in block["lines"] for span in line["spans"]]
        assert all(span["size"] == pytest.approx(size) for span in spans)


def test_mixed_text_preserves_repair_face_and_alignment_when_fitted():
    element = _template(8.0).elements[0]
    element.value = "Name 田\nSecond line"
    element.vertical_align = "bottom"
    element.align = "center"
    element.glyph_repairs = {"U+7530": FontSpec(family="Noto Sans CJK HK")}
    template = Template(elements=[element])
    details = []
    raw = render_preview(template, {}, text_fits=details)
    with fitz.open(stream=raw, filetype="pdf") as doc:
        assert doc[0].get_text().splitlines() == ["Name 田", "Second line"]
        lines = [line for block in doc[0].get_text("dict")["blocks"] for line in block["lines"]]
        spans = [span for line in lines for span in line["spans"]]
        assert all(span["size"] == pytest.approx(details[0]["size_pt"]) for span in spans)
        assert "CJK" in next(span["font"] for span in spans if "田" in span["text"])
        assert all("CJK" not in span["font"] for span in spans if "田" not in span["text"])


@pytest.mark.parametrize("minimum", [True, 5.9, 14.1, float("nan")])
def test_minimum_point_size_is_checked(minimum):
    raw = _template().to_dict()
    raw["pages"][0]["elements"][0]["min_text_size_pt"] = minimum
    with pytest.raises(CompositionError, match="Minimum fitted text size"):
        Template.from_dict(raw)


def test_review_audits_shrink_and_blocks_at_minimum(tmp_path):
    directory = tmp_path / "review"
    review = create_review(directory, context(tmp_path, _template(8.0)))
    assert review["status"] == "checked", review["issues"]
    assert review["summary"]["text_fit_occurrences"] == 1
    page = review_rows(directory, review["snapshot_id"], envelope=1)["pages"][0]
    size = page["text_fits"][0]["size_pt"]
    changed = copy.deepcopy(review["context"])
    changed["job"]["template"]["pages"][0]["elements"][0]["min_text_size_pt"] = 9.0
    with pytest.raises(CompositionError, match="Settings changed"):
        validate_snapshot(directory, review["snapshot_id"], changed, warnings_acknowledged=True)

    produced = generate(ProductionJob(**review["context"]["job"]))
    assert produced.status == "completed", produced.error
    with fitz.open(Path(produced.output_pdf)) as doc:
        assert doc[0].get_text("dict")["blocks"][0]["lines"][0]["spans"][0]["size"] == pytest.approx(size)

    blocked = create_review(directory, context(tmp_path, _template(13.0)))
    assert blocked["status"] == "blocked"
    issue = blocked["issues"][0]
    assert "13 pt" in issue["reason"] and issue["object_id"] == "fit"
    assert issue["envelope"] == issue["output_page"] == 1


def test_review_and_generation_accept_empty_fitted_text_in_short_box(tmp_path):
    template = _template(8.0)
    element = template.elements[0]
    element.value = "{{OptionalField}}"
    element.height_mm = 2
    template.elements.append(Element(id="always", value="Keep this text", y_mm=40))
    details = []
    raw = render_preview(template, {"OptionalField": "  \n"}, text_fits=details)
    assert not details
    with fitz.open(stream=raw, filetype="pdf") as doc:
        assert doc[0].get_text().strip() == "Keep this text"
    element.value = "  \n"
    review = create_review(tmp_path / "review", context(tmp_path, template))
    assert review["status"] == "checked", review["issues"]
    assert not review["summary"].get("text_fit_occurrences")
    job = generate(ProductionJob(**review["context"]["job"]))
    assert job.status == "completed", job.error
    with fitz.open(job.output_pdf) as doc:
        assert doc[0].get_text().strip() == "Keep this text"


def test_overlay_serializes_only_explicit_text_fitting(tmp_path):
    source = tmp_path / "sample.pdf"
    with fitz.open() as pdf:
        pdf.new_page()
        pdf.save(source)
    settings = EnvelopeSettings(pages_per_envelope=1)
    spec = EnvelopeSpec(inspect_source(source, settings), settings, [OverlayObject(_template().elements[0])])
    assert "min_text_size_pt" not in spec.to_dict()["objects"][0]["element"]
    spec.objects[0].element.min_text_size_pt = 8.0
    assert EnvelopeSpec.from_dict(spec.to_dict()).objects[0].element.min_text_size_pt == 8.0
    details = []
    raw, _ = render_overlay(spec, 1, 1, text_fits=details)
    assert details[0]["size_pt"] < 14
    with fitz.open(stream=raw, filetype="pdf") as preview:
        assert "Second line" in preview[0].get_text()
    result = overlay_generate(OverlayJob(spec.to_dict(), str(tmp_path / "output")))
    assert result.status == "completed", result.error
    with fitz.open(Path(result.output_pdf)) as output:
        size = output[0].get_text("dict")["blocks"][0]["lines"][0]["spans"][0]["size"]
        assert size == pytest.approx(details[0]["size_pt"])
