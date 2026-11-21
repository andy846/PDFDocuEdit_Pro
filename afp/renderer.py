"""Host PNG display only; never imports AFP parsing or the PDF engine."""
import struct
from collections import OrderedDict

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import QGraphicsScene, QGraphicsView


class ImageCache:
    def __init__(self, limit=64 * 1024**2):
        self.limit, self.bytes = limit, 0
        self.items = OrderedDict()

    def get(self, key):
        item = self.items.pop(key, None)
        if item is None:
            return None
        self.items[key] = item
        return item[0]

    def put(self, key, pixmap):
        previous = self.items.pop(key, None)
        if previous:
            self.bytes -= previous[1]
        size = pixmap.width() * pixmap.height() * max(1, pixmap.depth() // 8)
        if size > self.limit:
            return
        self.items[key] = pixmap, size
        self.bytes += size
        while self.bytes > self.limit:
            _, (_, size) = self.items.popitem(last=False)
            self.bytes -= size

    def clear_session(self, session_id):
        for key in list(self.items):
            if key[0] == session_id:
                _, size = self.items.pop(key)
                self.bytes -= size


class Preview(QGraphicsView):
    renderNeeded = pyqtSignal()

    def __init__(self, parent=None, *, cache=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setAccessibleName("AFP page preview")
        self.has_image = False
        self.cache = cache if cache is not None else ImageCache()
        self.last_key = None
        self.fit = True
        self.message("Open an AFP document to preview its pages.")

    def message(self, text):
        self.last_key = None
        self.scene().clear()
        self.resetTransform()
        item = self.scene().addText(text)
        item.setTextWidth(360)
        self.setSceneRect(item.boundingRect())
        self.has_image = False

    def display(self, data, width, height, *, key=None):
        if (type(width) is not int or type(height) is not int or not 0 < width <= 5000 or
                not 0 < height <= 5000 or width * height > 20_000_000 or
                len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or
                struct.unpack(">II", data[16:24]) != (width, height)):
            raise ValueError("AFP preview geometry is invalid.")
        image = QImage.fromData(data, "PNG")
        if image.isNull() or image.width() != width or image.height() != height:
            raise ValueError("AFP preview could not be decoded.")
        pixmap = QPixmap.fromImage(image)
        self.last_key = key if key is not None else (id(self), 0, 96)
        self.cache.put(self.last_key, pixmap)
        self.scene().clear()
        if not self.isVisible():
            self.has_image = False
            return
        self.scene().addPixmap(pixmap)
        self.setSceneRect(0, 0, width, height)
        self.has_image = True
        self.fit_page()

    def hideEvent(self, event):
        # Hidden scenes are a cache too: release their pixmaps and retain only
        # the shared, bounded LRU. Oversize active images are never cached.
        self.scene().clear()
        self.has_image = False
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.last_key is not None and not self.has_image:
            pixmap = self.cache.get(self.last_key)
            if pixmap is not None:
                self.scene().clear()
                self.scene().addPixmap(pixmap)
                self.setSceneRect(0, 0, pixmap.width(), pixmap.height())
                self.has_image = True
                self.fit_page()
            else:
                self.renderNeeded.emit()

    def fit_page(self):
        self.fit = True
        if self.has_image:
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def zoom(self, factor):
        self.fit = False
        self.scale(factor, factor)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.fit:
            self.fit_page()
