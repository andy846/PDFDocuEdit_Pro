"""Keep reused render inputs local to the specific review or rendering pass."""

from dataclasses import asdict

import pymupdf as fitz

from composition.data import sequences
from composition.engine.renderer import render_preview
from composition.media import planner
from composition.overlay.model import EnvelopeSpec, OverlayObject
from composition.overlay.renderer import ScopedPlan
from composition.overlay.renderer import render_preview as overlay_preview
from composition.pdf_source.model import EnvelopeSettings
from composition.pdf_source.source import inspect_source
from composition.production.generator import generate
from composition.production.model import ProductionJob
from composition.review.headless import approve_checked_contexts
from composition.template.model import ConditionGroup, Element, ElementRules, RuleCondition, Template
from tests.composition.test_media import template as media_template


def test_record_preview_resolves_page_once_for_artwork_and_diagnostics(monkeypatch):
    calls = []
    original = sequences.sequence_record

    def capture(template, record, ordinal, index=0, **kwargs):
        calls.append((ordinal, index))
        return original(template, record, ordinal, index, **kwargs)

    monkeypatch.setattr(sequences, "sequence_record", capture)
    rules = ElementRules(visible_when=ConditionGroup("all", [RuleCondition("Code", value="A")]))
    template = Template(elements=[Element(value="{{Code}}", rules=rules),
                                  Element(value="visible", rules=rules, y_mm=42)])
    details = []
    repairs = []
    raw = render_preview(template, {"Code": "A"}, repair_details=repairs, rule_details=details, page_index=0)
    assert calls == [(1, 0)]
    assert len(details) == 2 and all(row["visible"] for row in details)
    assert repairs == []
    with fitz.open(stream=raw, filetype="pdf") as output:
        assert output[0].get_text().splitlines() == ["A", "visible"]


def test_overlay_reuses_verified_selection_for_layer(tmp_path, monkeypatch):
    source = tmp_path / "source.pdf"
    with fitz.open() as document:
        document.new_page()
        document.save(source)
    settings = EnvelopeSettings(pages_per_envelope=1)
    spec = EnvelopeSpec(inspect_source(source, settings), settings, [OverlayObject(Element(value="added"))])
    calls = []
    original = ScopedPlan.resolve

    def capture(self, *args, **kwargs):
        calls.append(self.element.id)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(ScopedPlan, "resolve", capture)
    raw, _ = overlay_preview(spec, 1, 1)
    assert calls == [spec.objects[0].element.id]
    with fitz.open(stream=raw, filetype="pdf") as output:
        assert "added" in output[0].get_text()


def test_generation_shares_its_full_print_plan_without_changing_duplex(tmp_path, monkeypatch):
    template = media_template(count=3, duplex=True, policy="insert")
    job = ProductionJob(template.to_dict(), "", str(tmp_path / "output"))
    auth = approve_checked_contexts([{"kind": "template", "job": asdict(job)}], tmp_path / "review",
                                    confirm=lambda _: True, warnings_acknowledged=True)
    counts = []
    original = planner.build_print_plan

    def capture(template, count, **kwargs):
        counts.append(count)
        return original(template, count, **kwargs)

    monkeypatch.setattr(planner, "build_print_plan", capture)
    result = generate(job, authorization=auth)
    assert result.status == "completed", result.error
    assert counts.count(3) == 1
    assert (result.generated_pages, result.inserted_blanks, result.sheets) == (18, 9, 9)
