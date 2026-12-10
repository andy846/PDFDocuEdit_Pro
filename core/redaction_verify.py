"""Content verification for the supported batch-redaction page structures."""
import math
import re
from collections import Counter
from dataclasses import dataclass

import pymupdf as fitz

_PROPERTY_OPERATORS = re.compile(rb'(?:^|[\x00\x09\x0a\x0c\x0d ()<>\[\]{}/%])(?:BDC|DP)(?=$|[\x00\x09\x0a\x0c\x0d ()<>\[\]{}/%])')


@dataclass(frozen=True)
class ImageEvidence:
    info: dict
    digest: bytes


@dataclass(frozen=True)
class Evidence:
    rects: tuple
    effects: tuple
    images: tuple[ImageEvidence, ...]


def _overlaps(rect, rects):
    return any(rect.intersects(area) for area in rects)


def _stroked_bounds(path):
    bounds = fitz.Rect(path['rect'])
    padding = 5 * (path.get('width') or 0) if 's' in path['type'] else 0
    return bounds + (-padding, -padding, padding, padding)


def affected_content(page, rects):
    effects = []
    for path in page.get_drawings():
        bounds = _stroked_bounds(path)
        if _overlaps(bounds, rects):
            effects.append(bounds)
    # Text is removed as a whole character even at a partially covered edge.
    for span in page.get_texttrace():
        for char in span['chars']:
            bounds = fitz.Rect(char[3])
            if _overlaps(bounds, rects):
                effects.append(bounds)
    return effects


def _check_marked_content(page):
    doc = page.parent
    if (doc.xref_get_key(doc.pdf_catalog(), 'StructTreeRoot')[0] != 'null'
            or _PROPERTY_OPERATORS.search(page.read_contents())):
        raise ValueError(f'Page {page.number + 1}: tagged or marked content requires separate redaction verification.')


def _image_evidence(page, rects):
    doc = page.parent
    placements = page.get_image_info(hashes=True, xrefs=True)
    affected = [row for row in placements if _overlaps(fitz.Rect(row['bbox']), rects)]
    if not affected:
        return ()
    local_uses = Counter(row['xref'] for row in placements)
    page_resources = page.get_images(full=True)
    result = []
    for row in affected:
        xref = row['xref']
        matrix = fitz.Matrix(*row['transform'])
        direct = [item for item in page_resources if item[0] == xref]
        if (not xref or local_uses[xref] != 1 or len(direct) != 1 or direct[0][1] or direct[0][-1]
                or matrix.b or matrix.c or matrix.a <= 0 or matrix.d <= 0
                or any(doc.xref_get_key(xref, key)[0] != 'null' for key in ('Mask', 'SMask', 'ImageMask'))
                or row['bpc'] != 8 or row['colorspace'] not in {1, 3}):
            raise ValueError(f'Page {page.number + 1}: image is shared, transformed or cannot be verified at native resolution.')
        for index in range(doc.page_count):
            if index != page.number and any(item[0] == xref for item in doc[index].get_images(full=True)):
                raise ValueError(f'Page {page.number + 1}: an affected image is shared with another page.')
        pix = fitz.Pixmap(doc, xref)
        result.append(ImageEvidence(row, pix.digest))
    return tuple(result)


def inspect_page(page, rects):
    """Check the same structures before review and before mutation."""
    index = page.number
    bounds = page.rect * page.derotation_matrix
    if any(not rect.is_valid or rect.is_empty or rect.is_infinite or not bounds.contains(rect) for rect in rects):
        raise ValueError(f'Page {index + 1}: a reviewed rectangle lies outside the page.')
    _check_marked_content(page)
    if (any(_overlaps(widget.rect, rects) for widget in page.widgets() or ())
            or any(_overlaps(annot.rect, rects) for annot in page.annots() or ())):
        raise ValueError(f'Page {index + 1}: a reviewed region overlaps an annotation or form field.')
    if page.get_xobjects():
        raise ValueError(f'Page {index + 1}: nested PDF forms require separate content verification.')
    if any(item[0] == 'fill-shade' and _overlaps(fitz.Rect(item[1]), rects) for item in page.get_bboxlog()):
        raise ValueError(f'Page {index + 1}: an affected shading cannot be verified.')
    image_data = _image_evidence(page, rects)
    return Evidence(rects, tuple(affected_content(page, rects)), image_data)


def clear_page(doc, index, rects, apply_marks):
    page = doc[index]
    evidence = inspect_page(page, rects)
    for rect in rects:
        page.add_redact_annot(rect, fill=False, cross_out=False)
    apply_marks(doc, (index,), graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED)
    page = doc[index]
    rotation = page.rotation
    try:
        # PyMuPDF Shape on rotated pages uses a transform which ignores the
        # CropBox offset. Draw in the unrotated CropBox coordinate space.
        if rotation:
            page.set_rotation(0)
        shape = page.new_shape()
        for rect in rects:
            shape.draw_rect(rect)
            shape.finish(color=None, fill=(0, 0, 0), width=0)
        shape.commit()
    finally:
        if rotation:
            page.set_rotation(rotation)
    if evidence.images:
        page.clean_contents(sanitize=True)
    return evidence


def _verify_vectors(page, rects):
    expected = Counter(tuple(round(value, 3) for value in rect) for rect in rects)
    for path in page.get_drawings():
        if not _overlaps(_stroked_bounds(path), rects):
            continue
        items = path['items']
        key = tuple(round(value, 3) for value in path['rect'])
        if path['type'] == 'f' and path.get('fill') == (0.0, 0.0, 0.0) and len(items) == 1 and items[0][0] == 're' and expected[key]:
            expected[key] -= 1
        else:
            raise ValueError(f'Page {page.number + 1}: vector content remains inside a reviewed region.')
    if any(expected.values()):
        raise ValueError(f'Page {page.number + 1}: the redaction appearance did not reconcile.')


def _mask_boxes(rects, transform, width, height):
    for rect in rects:
        r = rect * transform
        left = max(0, math.floor(r.x0 + 1e-5))
        top = max(0, math.floor(r.y0 + 1e-5))
        right = min(width, math.ceil(r.x1 - 1e-5))
        bottom = min(height, math.ceil(r.y1 - 1e-5))
        if left < right and top < bottom:
            yield left, top, right, bottom


def _check_samples(before, after, mask, *, blank=None):
    if (before.width, before.height, before.n, before.stride) != (after.width, after.height, after.n, after.stride):
        return False
    a, b = before.samples_mv, after.samples_mv
    for y in range(before.height):
        segments = sorted((left, right) for left, top, right, bottom in mask if top <= y < bottom)
        row, cursor = y * before.stride, 0
        for left, right in segments:
            if left > cursor and a[row + cursor * before.n:row + left * before.n] != b[row + cursor * before.n:row + left * before.n]:
                return False
            if blank is not None and b[row + left * before.n:row + right * before.n] != bytes([blank]) * ((right - left) * before.n):
                return False
            cursor = max(cursor, right)
        if a[row + cursor * before.n:row + before.stride] != b[row + cursor * before.n:row + before.stride]:
            return False
    return True


def _verify_images(before, after, evidence):
    if not evidence.images:
        return
    remaining = after.get_image_info(hashes=True, xrefs=True)
    for item in evidence.images:
        original = item.info
        matches = [row for row in remaining if row['transform'] == original['transform']]
        area = fitz.Rect(original['bbox'])
        if not matches and any(rect.contains(area) for rect in evidence.rects):
            continue
        if len(matches) != 1 or not matches[0]['xref']:
            raise ValueError(f'Page {after.number + 1}: a replacement image could not be identified.')
        a = fitz.Pixmap(before.parent, original['xref'])
        b = fitz.Pixmap(after.parent, matches[0]['xref'])
        transform = ~fitz.Matrix(*original['transform']) * fitz.Matrix(a.width, a.height)
        mask = tuple(_mask_boxes(evidence.rects, transform, a.width, a.height))
        if not mask or not _check_samples(a, b, mask, blank=255):
            raise ValueError(f'Page {after.number + 1}: native image pixels did not pass verification.')


def verify_page(before, after, evidence):
    if evidence.rects:
        _check_marked_content(after)
        if any(_overlaps(fitz.Rect(char[3]), evidence.rects)
               for span in after.get_texttrace() for char in span['chars']):
            raise ValueError(f'Page {after.number + 1}: extractable text remains inside a reviewed region.')
        _verify_vectors(after, evidence.rects)
        _verify_images(before, after, evidence)
    factor = min(1., 1400 / max(before.rect.width, before.rect.height))
    scaling = fitz.Matrix(factor, factor)
    a = before.get_pixmap(matrix=scaling, colorspace=fitz.csRGB, alpha=False)
    b = after.get_pixmap(matrix=scaling, colorspace=fitz.csRGB, alpha=False)
    pad = 1 / factor
    allowed = [rect + (-pad, -pad, pad, pad) for rect in (*evidence.rects, *evidence.effects)]
    mask = tuple(_mask_boxes(allowed, before.rotation_matrix * scaling, a.width, a.height))
    if not _check_samples(a, b, mask):
        raise ValueError(f'Page {after.number + 1}: the appearance changed outside the reviewed area.')


def verify_resources(doc, inventory, check):
    original_digests = {item.digest for evidence in inventory for item in evidence.images}
    if not original_digests:
        return
    for xref in range(1, doc.xref_length()):
        check()
        if doc.xref_is_image(xref) and fitz.Pixmap(doc, xref).digest in original_digests:
            raise ValueError('The original affected image can still be extracted from the output PDF.')
