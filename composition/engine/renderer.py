"""Shared fixed-page rendering for preview and production."""

from __future__ import annotations

import math
import re
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

import pymupdf as fitz
import segno
from barcode import ITF, Code128
from PIL import Image

from composition.engine.barcodes import validate_payload
from composition.template.model import (
    MM_TO_PT,
    CompositionError,
    Element,
    Template,
    validate_template,
)

from .fonts import load_font, permits_subsetting
from .glyphs import GlyphFonts
from .rules import ElementPlan


def rgb(value: str):
    return tuple(int(value[index:index + 2], 16) / 255 for index in (1, 3, 5))


class TextBoxOverflow(CompositionError):
    """A layout constraint that can be retried at a smaller point size."""


@dataclass(frozen=True, slots=True)
class TextLayout:
    lines: list[str]
    size: float
    baseline: float
    step: float
    ascender: float
    clipped: bool


def wrap_text(text: str, font: fitz.Font, size: float, width: float, *, allow_narrow=False) -> list[str]:
    """Wrap at words, splitting long tokens/CJK sequences at glyph boundaries."""
    result = []
    for paragraph in text.replace("\r\n", "\n").replace("\r", "\n").expandtabs(4).split("\n"):
        line = ""
        for word in re.findall(r"\s+|\S+", paragraph):
            if font.text_length(line + word, fontsize=size) <= width + 0.001:
                line += word
                continue
            if line:
                result.append(line.rstrip())
                line = ""
                word = word.lstrip()
            for character in word:
                if not allow_narrow and font.text_length(character, fontsize=size) > width + 0.001:
                    raise TextBoxOverflow("Text box is narrower than a character.")
                if line and font.text_length(line + character, fontsize=size) > width + 0.001:
                    result.append(line)
                    line = ""
                line += character
        result.append(line.rstrip())
    return result


class Renderer:
    """Owns its font/background resources inside one process; no GUI state."""

    def __init__(self, template: Template, *, page_index=None, design=False, auto_repair=False,
                 fallback_directory=None, is_cancelled=None, text_fits=None, print_plan=None):
        validate_template(template)
        if page_index is not None and (type(page_index) is not int or not 0 <= page_index < len(template.pages)):
            raise CompositionError("Template page number is out of range.")
        self.resource_pages = template.pages if page_index is None else [template.pages[page_index]]
        self.preview_page_index = page_index
        self.template = template
        self.print_plan = print_plan
        self._render_pattern = None
        self.barcode_marks = []
        self.design = design
        self.layout_issues = []
        self.text_fits = text_fits
        self.plans = {element.id: ElementPlan(element) for spec in self.resource_pages for element in spec.elements}
        self.tokens = {key: plan.tokens for key, plan in self.plans.items() if plan.tokens}
        self.rule_summary = {"configured_objects": sum(plan.has_rules for plan in self.plans.values()),
                             "records_checked": 0, "hidden_occurrences": 0,
                             "alternate_occurrences": 0, "complete": False}
        self.stack = ExitStack()
        self.auto_repair = auto_repair
        self.automatic = None
        self.selectors = {}
        if auto_repair:
            from tempfile import TemporaryDirectory

            from .fallback import AutoFallback
            directory = fallback_directory or self.stack.enter_context(TemporaryDirectory(prefix="composition-fallback-"))
            self.automatic = AutoFallback(directory, is_cancelled)
        self.backgrounds = {}
        self.fonts = {}
        self.repair_fonts = {}
        self.repair_summary = {"occurrences": 0, "records": 0}
        self.resource_document = None
        self.font_xrefs = {}
        self.output_fonts = {}
        self.images = {}
        try:
            for spec in self.resource_pages:
                if spec.background:
                    background = self.stack.enter_context(fitz.open(spec.background))
                    if background.needs_pass or background.page_count != 1:
                        raise CompositionError("The static background must be an unencrypted single-page PDF.")
                    self.backgrounds[spec.id] = background
            for element in (item for spec in self.resource_pages for item in spec.elements):
                if element.type == "text" or element.show_barcode_text:
                    self.fonts[element.id] = load_font(element.font)
                    self.repair_fonts[element.id] = {key: load_font(spec)
                                                     for key, spec in element.glyph_repairs.items()}
                if element.type == "image":
                    paths = [element.image]
                    if element.rules.alternative:
                        paths.append(element.rules.alternative.image)
                    for raw in paths:
                        if raw in self.images:
                            continue
                        image_path = Path(raw)
                        if image_path.stat().st_size > 50 * 1024 * 1024:
                            raise CompositionError("Static images must be smaller than 50 MB.")
                        with Image.open(image_path) as image:
                            if image.width * image.height > 50_000_000:
                                raise CompositionError("Static images must have at most 50 million pixels.")
                            image.verify()
                        self.images[raw] = image_path.read_bytes()
            self.selectors = {
                e.id: GlyphFonts(self.fonts[e.id], self.repair_fonts.get(e.id),
                                 family=e.font.family, automatic=self.automatic)
                for spec in self.resource_pages for e in spec.elements if e.id in self.fonts
            }
        except Exception:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()

    def close(self):
        self.stack.close()
        self.resource_document = None
        self.font_xrefs.clear()

    def prepare_fonts(self, records, directory, progress=None, is_cancelled=None, audit_path=None):
        from .subsets import prepare_subsets
        self.output_fonts = prepare_subsets(
            self.template, self.tokens, self.fonts, records, directory, progress, is_cancelled,
            repair_fonts=self.repair_fonts, audit_path=audit_path, summary=self.repair_summary,
            plans=self.plans, rule_summary=self.rule_summary, selectors=self.selectors,
        )

    def describe_preview(self, selections, repair_details, rule_details):
        for element, selected in selections:
            if rule_details is not None and not self.design and self.plans[element.id].has_rules:
                rule_details.append({"object": element.id, "visible": selected.visible,
                                     "alternative": selected.alternative})
            selector = self.selectors.get(element.id)
            if repair_details is not None and selector is not None and selected.visible:
                for key, count in selector.repaired_counts(selected.value).items():
                    repair_details.append({"object": element.id, "codepoint": key, "occurrences": count,
                                           "primary_font": element.font.family,
                                           "repair_font": selector.select(chr(int(key[2:], 16)))[0].name})

    def finalize(self, document):
        paths = list(self.fonts.values()) + [pair for mapping in self.repair_fonts.values() for pair in mapping.values()]
        if all(permits_subsetting(path) for _font, path in paths):
            document.subset_fonts()

    def _page_pattern(self, is_cancelled):
        if self._render_pattern is None:
            from composition.media.planner import build_print_plan

            plan = self.print_plan
            if plan is None:
                if not (self.template.media.get("enabled") or self.template.media.get("duplex")):
                    self._render_pattern = tuple((index, False) for index in range(len(self.template.pages)))
                    return self._render_pattern
                plan = build_print_plan(self.template, 1, is_cancelled=is_cancelled)
            # A template uses the same physical arrangement for every record.
            pages = (plan.page(1, i + 1) for i in range(plan.settings_for(1).output_pages_per_envelope))
            self._render_pattern = tuple((page.role, page.source_page is None) for page in pages)
        return self._render_pattern

    def render(self, document: fitz.Document, record: dict[str, str], ordinal: int = 1,
               *, page_index: int | None = None, is_cancelled=None, preview_selections=None) -> None:
        from composition.data.sequences import sequence_record

        if page_index is not None and (type(page_index) is not int or not 0 <= page_index < len(self.template.pages)):
            raise CompositionError("Template page number is out of range.")
        if self.preview_page_index is not None:
            if page_index is not None and page_index != self.preview_page_index:
                raise CompositionError("Preview renderer owns only the requested template page.")
            page_index = self.preview_page_index
        if self.resource_document is not document:
            self.resource_document = document
            self.font_xrefs.clear()
        self.barcode_marks = []
        pattern = self._page_pattern(is_cancelled) if page_index is None else ((page_index, False),)
        for index, blank in pattern:
            if is_cancelled and is_cancelled():
                raise CompositionError("Production cancelled between template pages.")
            spec = self.template.pages[index]
            if not blank:
                values = sequence_record(self.template, record, ordinal, index, design=self.design)
            page = document.new_page(width=spec.width_mm * MM_TO_PT, height=spec.height_mm * MM_TO_PT)
            if blank:
                continue
            background = self.backgrounds.get(spec.id)
            if background is not None:
                page.show_pdf_page(page.rect, background, 0, overlay=False)
            self.paint_elements(page, spec.elements, values, ordinal, context=f"template page {index+1}",
                                preview_selections=preview_selections)

    def paint_elements(self, page, elements, values, ordinal=1, *, context="overlay page", selections=None,
                       preview_selections=None):
        """Paint onto a dedicated layer; never rewrite source PDF font resources."""
        if self.resource_document is not page.parent:
            self.resource_document = page.parent
            self.font_xrefs.clear()
        for element in elements:
            try:
                plan = self.plans[element.id]
                selected = plan.resolve(values, design=self.design) if selections is None else selections[element.id]
                if preview_selections is not None:
                    preview_selections.append((element, selected))
                if not selected.visible:
                    continue
                self._render_element(page, element, selected)
                if plan.profile and plan.profile.preset == "inserter_i25_18":
                    from .barcode_profiles import profile_values
                    from .inserter_production import mark_for
                    self.barcode_marks.append(mark_for(element, plan.profile, profile_values(values)))
                elif plan.profile and plan.profile.layout_mode == "fixed" and not self.design:
                    from .generic_production import mark_for
                    self.barcode_marks.append(mark_for(element, plan.profile, values, selected.value))
            except Exception as exc:
                fields = sorted(self.plans[element.id].fields)
                raise CompositionError(
                    f"Record {ordinal}, {context}, object {element.id}"
                    + (f", field {', '.join(fields)}" if fields else "")
                    + f": {exc}"
                ) from exc

    def _render_element(self, page, element: Element, selected) -> None:
        if element.rotation_deg % 360:
            page.wrap_contents()
            previous = page.get_contents()
            self._paint_element(page, element, selected)
            contents = page.get_contents()
            appended = [xref for xref in contents if xref not in previous]
            if appended:
                angle = math.radians(element.rotation_deg)
                c, s = math.cos(angle), math.sin(angle)
                cx = (element.x_mm+element.width_mm/2)*MM_TO_PT
                cy = page.rect.height-(element.y_mm+element.height_mm/2)*MM_TO_PT
                # PDF Y points up; a positive designer angle turns clockwise.
                e, f = cx-c*cx-s*cy, cy+s*cx-c*cy
                document = page.parent
                begin, end = document.get_new_xref(), document.get_new_xref()
                for xref, stream in ((begin, f"q {c:.12f} {-s:.12f} {s:.12f} {c:.12f} {e:.12f} {f:.12f} cm\n".encode()),
                                     (end, b"Q\n")):
                    document.update_object(xref, "<<>>")
                    document.update_stream(xref, stream)
                order = previous + [begin] + appended + [end]
                document.xref_set_key(page.xref, "Contents", "["+" ".join(f"{xref} 0 R" for xref in order)+"]")
            return
        self._paint_element(page, element, selected)

    @staticmethod
    def _object_rect(element):
        return fitz.Rect(
            element.x_mm * MM_TO_PT, element.y_mm * MM_TO_PT,
            (element.x_mm + element.width_mm) * MM_TO_PT,
            (element.y_mm + element.height_mm) * MM_TO_PT,
        )

    def _paint_element(self, page, element, selected):
        rect = self._object_rect(element)
        if element.type == "text":
            self._text(page, rect, element, selected.value)
        elif element.type == "image":
            page.insert_image(rect, stream=self.images[selected.image], keep_proportion=True)
        elif element.type == "line":
            page.draw_line(rect.tl, rect.br, color=rgb(element.colour), width=element.stroke_pt)
        elif element.type == "rectangle":
            page.draw_rect(
                rect, color=rgb(element.colour), width=element.stroke_pt,
                fill=rgb(element.fill) if element.fill else None,
            )
        else:
            value = selected.value
            self._barcode(page, rect, element, value)

    def _text_layout(self, rect, element, text):
        if element.min_text_size_pt is not None and not text.strip():
            return TextLayout([], element.font.size_pt, rect.y0, 0, 0, False)
        font, _ = self.fonts[element.id]
        selector = self.selectors[element.id]
        used = [font] + [face for _value, face, _path in selector.runs(text)]
        top = max(face.ascender for face in used)
        bottom = min(face.descender for face in used)
        ascender = top if self.auto_repair else font.ascender
        descender = bottom if self.auto_repair else font.descender

        def measure(size):
            lines = wrap_text(text, selector, size, rect.width, allow_narrow=self.design)
            step = size * element.line_spacing
            height = (ascender - descender) * size + max(0, len(lines) - 1) * step
            too_high = height > rect.height + 0.01
            if too_high and not self.design:
                raise TextBoxOverflow(f"Text overflows its box ({height / MM_TO_PT:.2f} mm required).")
            offset = 0 if element.vertical_align == "top" or (self.design and too_high) else (
                (rect.height - height) / 2 if element.vertical_align == "center" else rect.height - height
            )
            baseline = rect.y0 + offset + ascender * size
            above = baseline - top * size < rect.y0 - 0.01
            below = baseline + max(0, len(lines) - 1) * step - bottom * size > rect.y1 + 0.01
            if above and not self.design:
                raise TextBoxOverflow("Repair font extends above the original baseline box. Choose compatible metrics or adjust the box alignment.")
            if below and not self.design:
                raise TextBoxOverflow("Repair font extends below the original text box. Adjust the box or choose compatible metrics.")
            too_narrow = self.design and any(selector.text_length(line, fontsize=size) > rect.width + 0.001 for line in lines)
            return TextLayout(lines, size, baseline, step, top, too_high or too_narrow or above or below)

        try:
            return measure(element.font.size_pt)
        except TextBoxOverflow:
            minimum = element.min_text_size_pt
            if minimum is None or self.design:
                raise
        try:
            best = measure(minimum)
        except TextBoxOverflow as exc:
            raise CompositionError(f"Text cannot fit at the minimum {minimum:g} pt. {exc}") from exc

        # Search in tenths of a point, keeping only layouts that passed every
        # geometric check. The exact minimum is also valid between tenths.
        low = math.ceil(minimum * 10)
        high = math.floor(element.font.size_pt * 10)
        while low <= high:
            midpoint = (low + high) // 2
            try:
                best = measure(midpoint / 10)
            except TextBoxOverflow:
                high = midpoint - 1
            else:
                low = midpoint + 1
        return best

    @staticmethod
    def _fit_detail(element, layout):
        if layout.size < element.font.size_pt:
            return {"object": element.id, "size_pt": layout.size, "original_size_pt": element.font.size_pt}
        return None

    def check_text_fit(self, element, selected):
        if selected.visible and element.min_text_size_pt is not None:
            layout = self._text_layout(self._object_rect(element), element, selected.value)
            return self._fit_detail(element, layout)
        return None

    def _text(self, page, rect, element, text):
        layout = self._text_layout(rect, element, text)
        if self.text_fits is not None and (detail := self._fit_detail(element, layout)):
            self.text_fits.append(detail)
        if layout.clipped:
            self.layout_issues.append({"object":element.id,"fields":sorted(self.plans[element.id].fields),
                "reason":"Design text is clipped to this box. Enlarge it to see the full placeholder; check actual data in Record Preview."})
        # A design-only clip preserves the page/background and all other objects.
        # Production and record preview keep the strict checks above.
        if self.design:
            page.wrap_contents()
            previous = page.get_contents()
        selector = self.selectors[element.id]
        for index, line in enumerate(layout.lines):
            y = layout.baseline + index * layout.step
            if self.design and y - layout.ascender * layout.size >= rect.y1:
                break
            length = selector.text_length(line, fontsize=layout.size)
            x = rect.x0
            if element.align == "center":
                x += (rect.width - length) / 2
            elif element.align == "right":
                x += rect.width - length
            for value, face, source in selector.runs(line):
                fontname = self._embed_font(page, source)
                page.insert_text(
                    (x, y), value,
                    fontname=fontname, fontsize=layout.size, color=rgb(element.colour),
                )
                x += face.text_length(value, fontsize=layout.size)
        if self.design:
            document = page.parent
            appended = [xref for xref in page.get_contents() if xref not in previous]
            if appended:
                begin, end = document.get_new_xref(), document.get_new_xref()
                document.update_object(begin,"<<>>")
                document.update_stream(begin,f"q {rect.x0:.8f} {page.rect.height-rect.y1:.8f} {rect.width:.8f} {rect.height:.8f} re W n\n".encode())
                document.update_object(end,"<<>>")
                document.update_stream(end,b"Q\n")
                document.xref_set_key(page.xref,"Contents","["+" ".join(f"{xref} 0 R" for xref in previous+[begin]+appended+[end])+"]")

    def _embed_font(self, page, font_path):
        # A non-reserved font name embeds the exact selected TTF/OTF.
        font_path = self.output_fonts.get(str(font_path), font_path)
        fontname = "font_" + str(abs(hash(str(font_path))))
        document = page.parent
        if str(font_path) not in self.font_xrefs:
            self.font_xrefs[str(font_path)] = page.insert_font(
                fontname=fontname, fontfile=str(font_path), set_simple=False,
            )
        else:
            # Reuse the chunk's exact embedded font; reparsing a CJK face per page is costly.
            font_xref = self.font_xrefs[str(font_path)]
            resource_type, resources = document.xref_get_key(page.xref, "Resources")
            if resource_type != "xref":
                raise CompositionError("The generated page has invalid PDF resources.")
            resource_xref = int(resources.split()[0])
            kind, fonts = document.xref_get_key(resource_xref, "Font")
            if kind == "xref":
                document.xref_set_key(int(fonts.split()[0]), fontname, f"{font_xref} 0 R")
            else:
                document.xref_set_key(resource_xref, f"Font/{fontname}", f"{font_xref} 0 R")
        return fontname

    def _barcode(self, page, rect, element, value):
        validate_payload(element.type, value)
        rectangles = []
        # A white quiet-zone backing prevents PDF background art from obscuring codes.
        page.draw_rect(rect, color=None, fill=(1, 1, 1))
        module_min = element.barcode_module_mm * MM_TO_PT
        if element.type in {"code128", "i25"}:
            if element.type == "i25":
                # One bit is one narrow module; use a fixed 3:1 wide/narrow ratio.
                # Validate first: python-barcode otherwise silently pads odd payloads.
                pattern = ITF(value, narrow=1, wide=3).build()[0]
                label = "I25"
            else:
                pattern = Code128(value).build()[0]
                label = "Code 128"
            count = len(pattern) + 20
            module = rect.width / count
            if module + 0.001 < module_min:
                raise CompositionError(f"{label} box is too narrow for its minimum module size.")
            height = rect.height
            if element.show_barcode_text:
                height -= element.font.size_pt * 1.6
                if height < 5 * MM_TO_PT:
                    raise CompositionError(f"{label} is too short for the bars and readable text.")
            start = 0
            while start < len(pattern):
                if pattern[start] == "0":
                    start += 1
                    continue
                end = start + 1
                while end < len(pattern) and pattern[end] == "1":
                    end += 1
                rectangles.append(fitz.Rect(
                    rect.x0 + (10 + start) * module, rect.y0,
                    rect.x0 + (10 + end) * module, rect.y0 + height,
                ))
                start = end
        else:
            qr = segno.make_qr(value, error=element.qr_error, boost_error=False, encoding="utf-8", eci=not value.isascii())
            matrix = list(qr.matrix)
            count = len(matrix) + 8
            module = min(rect.width, rect.height) / count
            if module + 0.001 < module_min:
                raise CompositionError("QR box is too small for its minimum module size.")
            origin_x = rect.x0 + (rect.width - count * module) / 2
            origin_y = rect.y0 + (rect.height - count * module) / 2
            for y, row in enumerate(matrix):
                x = 0
                while x < len(row):
                    if not row[x]:
                        x += 1
                        continue
                    end = x + 1
                    while end < len(row) and row[end]:
                        end += 1
                    rectangles.append(fitz.Rect(
                        origin_x + (x + 4) * module, origin_y + (y + 4) * module,
                        origin_x + (end + 4) * module, origin_y + (y + 5) * module,
                    ))
                    x = end
        # One vector path avoids thousands of Python/native shape calls.
        operators = ["q", "0 g"]
        for box in rectangles:
            operators.append(f"{box.x0:.6f} {page.rect.height-box.y1:.6f} "
                             f"{box.width:.6f} {box.height:.6f} re")
        operators.extend(["f", "Q"])
        document = page.parent
        stream = document.get_new_xref()
        document.update_object(stream, "<<>>")
        document.update_stream(stream, ("\n".join(operators)+"\n").encode("ascii"))
        contents = page.get_contents() + [stream]
        document.xref_set_key(page.xref, "Contents", "["+" ".join(f"{xref} 0 R" for xref in contents)+"]")
        if element.type in {"code128", "i25"} and element.show_barcode_text:
            label = fitz.Rect(rect.x0, rect.y0 + height, rect.x1, rect.y1)
            self._text(page, label, element, value)


def render_preview(template: Template, record: dict[str, str], ordinal: int = 1,
                   repair_details: list | None = None, *, page_index: int | None = None,
                   design=False, rule_details: list | None = None, auto_repair=False,
                   layout_details: list | None = None, text_fits: list | None = None) -> bytes:
    with Renderer(template, page_index=page_index, design=design, auto_repair=auto_repair,
                  text_fits=text_fits) as renderer, fitz.open() as document:
        selections = [] if repair_details is not None or rule_details is not None else None
        renderer.render(document, record, ordinal, page_index=page_index, preview_selections=selections)
        if selections is not None:
            renderer.describe_preview(selections, repair_details, rule_details)
        if layout_details is not None:
            layout_details.extend(renderer.layout_issues)
        renderer.finalize(document)
        return document.tobytes(deflate=True, garbage=1)


def import_background(path: str | Path, page_number: int, target: str | Path) -> tuple[float, float]:
    """Copy and flatten a selected PDF page, keeping the source unchanged."""
    if Path(path).expanduser().resolve() == Path(target).expanduser().resolve():
        raise CompositionError("The background snapshot must not overwrite its source PDF.")
    from core.io_atomic import atomic_output

    with fitz.open(path) as source, fitz.open() as background:
        if source.needs_pass:
            raise CompositionError("Unlock the background PDF with the existing editor before importing it.")
        if not 0 <= page_number < source.page_count:
            raise CompositionError("Background page number is out of range.")
        background.insert_pdf(source, from_page=page_number, to_page=page_number)
        background.bake(annots=True, widgets=True)
        rect = background[0].rect
        with atomic_output(target, overwrite=False) as staged:
            rotation = background[0].rotation
            if rotation:
                # show_pdf_page does not apply the source page's /Rotate, and
                # remove_rotation also changes cropped-page geometry. Bake the
                # visible orientation into a vector form on its exact page size.
                background[0].set_rotation(0)
                with fitz.open() as oriented:
                    page = oriented.new_page(width=rect.width, height=rect.height)
                    if background[0].get_contents():
                        page.show_pdf_page(page.rect, background, 0, rotate=-rotation)
                    oriented.save(staged, deflate=True)
            else:
                background.save(staged, deflate=True)
    return rect.width / MM_TO_PT, rect.height / MM_TO_PT
