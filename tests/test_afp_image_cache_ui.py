"""Inactive AFP previews share one bounded decoded cache."""
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QPointF, Qt
from PyQt6.QtGui import QImage, QWheelEvent
from PyQt6.QtTest import QTest

from afp.renderer import ImageCache, Preview
from afp.renderer_quality import preview_dpi


def png(size):
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.white)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(data)


def test_hidden_scene_releases_pixels_and_uses_shared_budget(qt_application):
    cache = ImageCache(3 * 1024**2)
    first, second = Preview(cache=cache), Preview(cache=cache)
    first.show()
    qt_application.processEvents()
    first.display(png(700), 700, 700, key=("one", 0, 96))
    assert first.has_image
    first.hide()
    qt_application.processEvents()
    assert not first.scene().items()
    second.show()
    qt_application.processEvents()
    second.display(png(700), 700, 700, key=("two", 0, 96))
    assert cache.bytes <= cache.limit
    assert cache.get(("one", 0, 96)) is None
    second.hide()
    qt_application.processEvents()
    assert not second.scene().items()
    second.show()
    qt_application.processEvents()
    assert second.has_image
    second.display(png(1000), 1000, 1000, key=("large", 0, 96))
    assert cache.get(("large", 0, 96)) is None
    second.hide()
    qt_application.processEvents()
    assert not second.scene().items()
    first.close()
    second.close()
    first.deleteLater()
    second.deleteLater()


def test_preview_preserves_diagnostics_after_hide_and_show(qt_application):
    preview = Preview()
    preview.show()
    preview.message("Only structure inspection is available.")
    preview.hide()
    qt_application.processEvents()
    preview.show()
    qt_application.processEvents()
    assert [item.toPlainText() for item in preview.scene().items()] == ["Only structure inspection is available."]
    preview.close()


def test_preview_density_and_keyboard_menu(qt_application):
    assert [preview_dpi(scale, dpr) for scale, dpr in ((0.6, 1), (1, 1.5), (1, 2), (1.2, 2), (4, 2))] == [
        96, 144, 192, 240, 300,
    ]
    preview = Preview()
    positions = []
    preview.menuRequested.connect(positions.append)
    preview.show()
    qt_application.processEvents()
    QTest.keyClick(preview, Qt.Key.Key_F10, Qt.KeyboardModifier.ShiftModifier)
    assert positions == [preview.viewport().mapToGlobal(preview.viewport().rect().center())]
    preview.close()


def test_refining_page_keeps_zoom_geometry_and_scroll_position(qt_application):
    preview = Preview()
    preview.resize(320, 300)
    preview.show()
    qt_application.processEvents()
    preview.display(png(960), 960, 960, key=("source", 0, 96))
    preview.set_zoom(1.5)
    preview.horizontalScrollBar().setValue(280)
    preview.verticalScrollBar().setValue(320)
    preview.display(png(1920), 1920, 1920, key=("source", 0, 192))
    assert preview.sceneRect().width() == 960
    assert preview.zoom_percent == 150
    assert preview.horizontalScrollBar().value() == 280
    assert preview.verticalScrollBar().value() == 320
    assert preview.scene().items()[0].transformationMode() == Qt.TransformationMode.SmoothTransformation
    assert preview.restore(("source", 0, 96))
    assert preview.sceneRect().width() == 960
    preview.close()


def test_control_wheel_zooms_around_pointer_and_plain_wheel_scrolls(qt_application):
    preview = Preview()
    preview.resize(320, 300)
    preview.show()
    qt_application.processEvents()
    try:
        preview.display(png(960), 960, 960)
        preview.set_zoom(1.0)
        preview.horizontalScrollBar().setValue(280)
        preview.verticalScrollBar().setValue(320)
        qt_application.processEvents()
        point = QPoint(115, 140)
        zooms, refinements = [], []
        preview.zoomChanged.connect(zooms.append)
        preview.qualityChanged.connect(lambda: refinements.append(preview.zoom_percent))

        def wheel(delta, modifiers=Qt.KeyboardModifier.ControlModifier, *, horizontal=False):
            angles = QPoint(delta, 0) if horizontal else QPoint(0, delta)
            event = QWheelEvent(QPointF(point), QPointF(preview.viewport().mapToGlobal(point)),
                                QPoint(), angles, Qt.MouseButton.NoButton, modifiers,
                                Qt.ScrollPhase.NoScrollPhase, False)
            qt_application.sendEvent(preview.viewport(), event)

        anchor = preview.mapToScene(point)
        wheel(120)
        assert preview.zoom_percent == 125
        assert refinements[-1] == 125
        assert (preview.mapFromScene(anchor) - point).manhattanLength() <= 2
        wheel(-120)
        assert preview.zoom_percent == 100
        assert refinements[-1] == 100
        assert (preview.mapFromScene(anchor) - point).manhattanLength() <= 2
        wheel(120, horizontal=True)
        assert zooms == [125, 100]

        previous = preview.verticalScrollBar().value()
        wheel(-120, Qt.KeyboardModifier.NoModifier)
        assert preview.verticalScrollBar().value() > previous
        assert preview.zoom_percent == 100
    finally:
        preview.close()
