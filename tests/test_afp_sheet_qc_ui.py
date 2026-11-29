"""UI checks for sheet ordering and viewport-independent QC crops."""
from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QColor, QImage

from afp.renderer import ImageCache


def test_sheet_columns_keep_front_on_left_when_source_is_back(qt_application):
    from afp.sheet_ui import SheetCanvas

    sheet = SheetCanvas(ImageCache())
    sheet.mode.setCurrentIndex(1)
    sheet.show_pair({"mode": "duplex-long-edge", "front": 3, "back": 4, "page": 4,
                     "sheet": 2, "front_media": {"stock": "White"}, "back_media": {}})
    assert sheet.sides.indexOf(sheet.companion_column) == 0
    assert sheet.sides.indexOf(sheet.primary_column) == 1
    assert "Front" in sheet.companion_label.text()
    assert "Source page 4" in sheet.primary_label.text()
    sheet.deleteLater()


def test_qc_crop_uses_source_geometry_and_retains_300_dpi(qt_application):
    from afp.region import crop_preview, region_fraction, region_mm

    page = QRectF(10, 20, 100, 200)
    region = region_fraction(page, QPointF(35, 70), QPointF(85, 170))
    assert region == (0.25, 0.25, 0.75, 0.75)
    assert region_mm(region, (200, 300)) == (50, 75, 100, 150)
    image = QImage(100, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("red"))
    cropped = crop_preview(image, region)
    assert (cropped.width(), cropped.height()) == (50, 100)
    assert cropped.pixelColor(0, 0) == QColor("red")
    assert cropped.dotsPerMeterX() == 11811
