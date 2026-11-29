"""Coordinate conversion and raster cropping for read-only AFP QC."""
import math

from PyQt6.QtCore import QPointF, QRectF


def region_fraction(page, start, end):
    selection = QRectF(start, end).normalized().intersected(page)
    if selection.isEmpty():
        return None
    return ((selection.left() - page.left()) / page.width(), (selection.top() - page.top()) / page.height(),
            (selection.right() - page.left()) / page.width(), (selection.bottom() - page.top()) / page.height())


def region_rect(region, page):
    left, top, right, bottom = region
    return QRectF(QPointF(page.left() + left * page.width(), page.top() + top * page.height()),
                  QPointF(page.left() + right * page.width(), page.top() + bottom * page.height()))


def region_mm(region, dimensions):
    rect = region_rect(region, QRectF(0, 0, *dimensions))
    return rect.x(), rect.y(), rect.width(), rect.height()


def crop_preview(image, region):
    left, top, right, bottom = region
    width, height = image.width(), image.height()
    x, y = math.floor(left * width), math.floor(top * height)
    crop = image.copy(x, y, math.ceil(right * width) - x, math.ceil(bottom * height) - y)
    dots_per_metre = round(300 / .0254)
    crop.setDotsPerMeterX(dots_per_metre)
    crop.setDotsPerMeterY(dots_per_metre)
    return crop
