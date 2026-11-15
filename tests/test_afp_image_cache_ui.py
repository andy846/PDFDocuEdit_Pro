"""Inactive AFP previews share one bounded decoded cache."""
from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, Qt
from PyQt6.QtGui import QImage

from afp.renderer import ImageCache, Preview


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
