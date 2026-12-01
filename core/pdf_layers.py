"""Optional-content inspection and rendering on isolated PDF readers."""
from dataclasses import dataclass

import pymupdf as fitz
from PyQt6.QtGui import QImage

from .pdf_engine import DOCUMENT_LOCK


@dataclass(frozen=True)
class LayerGroup:
    xref: int
    name: str
    on: bool


@dataclass(frozen=True)
class LayerControl:
    number: int
    xref: int | None
    on: bool
    locked: bool


def _controls(doc):
    return {row['number']: row for row in doc.layer_ui_configs() if row['type'] in {'checkbox', 'radiobox'}}


def _identify_controls(doc, groups):
    originals = _controls(doc)
    known = {f'PDFDocuEdit layer {layer.xref}': layer.xref for layer in groups}
    # PyMuPDF's control records expose no xref. Tag names in a private copy and
    # read the same numbered controls again. OC visibility is never keyed by name.
    for name, xref in known.items():
        doc.xref_set_key(xref, 'Name', fitz.get_pdf_str(name))
    tagged = doc.tobytes()
    with fitz.open(stream=tagged, filetype='pdf') as probe:
        indexed = _controls(probe)
    controls = []
    for number, row in originals.items():
        found = indexed.get(number, {})
        xref = (known.get(found.get('text')) if all(found.get(key) == row[key]
                for key in ('depth', 'type', 'locked', 'on')) else None)
        controls.append(LayerControl(number, xref, bool(row['on']), bool(row['locked'])))
    return tuple(controls), tagged


def prepare_layers(data):
    with DOCUMENT_LOCK, fitz.open(stream=data, filetype='pdf') as doc:
        groups = tuple(LayerGroup(xref, str(row['name']), bool(row['on'])) for xref, row in doc.get_ocgs().items())
        controls, tagged = _identify_controls(doc, groups) if groups else ((), data)
    return groups, controls, tagged


def capture_layers(engine, identity):
    with DOCUMENT_LOCK:
        if not engine.is_loaded() or identity != (engine.document_id, engine.revision):
            return None
        doc = engine.document
        if not doc.get_ocgs():
            return (), (), b''
        return prepare_layers(doc.tobytes(encryption=fitz.PDF_ENCRYPT_NONE))


def render_layer_snapshot(data, page, actions, *, max_edge=1400):
    with DOCUMENT_LOCK, fitz.open(stream=data, filetype='pdf') as doc:
        for number, on in actions:
            row = _controls(doc).get(number)
            if row is not None and not row['locked'] and bool(row['on']) != on:
                doc.set_layer_ui_config(number, fitz.PDF_OC_ON if on else fitz.PDF_OC_OFF)
        state = tuple(LayerControl(number, None, bool(row['on']), bool(row['locked']))
                      for number, row in _controls(doc).items())
        surface = doc[page]
        zoom = min(1., max_edge / max(surface.rect.width, surface.rect.height))
        pixmap = surface.get_pixmap(matrix=fitz.Matrix(zoom, zoom), colorspace=fitz.csRGB, alpha=False)
        image = QImage(pixmap.samples, pixmap.width, pixmap.height, pixmap.stride, QImage.Format.Format_RGB888)
        return image.copy(), state
