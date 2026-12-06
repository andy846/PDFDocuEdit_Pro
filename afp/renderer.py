"""Host PNG display only; never imports AFP parsing or the PDF engine."""
import struct
from collections import OrderedDict

from PyQt6.QtCore import QEvent, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QContextMenuEvent, QImage, QPainter, QPen, QPixmap, QTransform
from PyQt6.QtWidgets import QGraphicsScene, QGraphicsView

from .region import region_fraction, region_rect
from .renderer_quality import PREVIEW_DPI

ZOOM_STEP = 1.25


class ImageCache:
    def __init__(self, limit=64 * 1024**2):
        self.limit, self.bytes = limit, 0
        self.items = OrderedDict()

    def get(self, key):
        item = self.entry(key)
        return item[0] if item else None

    def entry(self, key):
        item = self.items.pop(key, None)
        if item is None:
            return None
        self.items[key] = item
        pixmap, _, details = item
        return pixmap, details

    def put(self, key, pixmap, details=None):
        previous = self.items.pop(key, None)
        if previous:
            self.bytes -= previous[1]
        size = pixmap.width() * pixmap.height() * max(1, pixmap.depth() // 8)
        if size > self.limit:
            return
        self.items[key] = pixmap, size, details
        self.bytes += size
        while self.bytes > self.limit:
            _, (_, size, _) = self.items.popitem(last=False)
            self.bytes -= size

    def clear_session(self, session_id):
        for key in list(self.items):
            if key[0] == session_id:
                _, size, _ = self.items.pop(key)
                self.bytes -= size


class Preview(QGraphicsView):
    renderNeeded = pyqtSignal()
    zoomChanged = pyqtSignal(int)
    qualityChanged = pyqtSignal()
    menuRequested = pyqtSignal(object)
    regionChanged = pyqtSignal()

    def __init__(self, parent=None, *, cache=None):
        super().__init__(parent)
        self.setObjectName("afpPreview")
        # Let AFP Studio open dropped files. The read-only graphics scene
        # otherwise accepts the drag before it can reach the workspace.
        self.setAcceptDrops(False)
        self.viewport().setAcceptDrops(False)
        self.setScene(QGraphicsScene(self))
        self.setAccessibleName("AFP page preview")
        self.has_image = False
        self.cache = cache if cache is not None else ImageCache()
        self.last_key = None
        self._window_handle = None
        self.region = None
        self._region_active = False
        self._region_start = None
        self._region_item = None
        self._page_item = None
        self._zoom_mode = "page"
        self._manual_scale = 1.0
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.message("Open an AFP document to preview its pages.")

    def message(self, text):
        self.clear_region()
        self._page_item = None
        self.last_key = None
        self.scene().clear()
        self.resetTransform()
        item = self.scene().addText(text)
        item.setTextWidth(360)
        self.setSceneRect(item.boundingRect())
        self.has_image = False

    def display(self, data, width, height, *, key=None, details=None):
        if (type(width) is not int or type(height) is not int or not 0 < width <= 5000 or
                not 0 < height <= 5000 or width * height > 20_000_000 or
                len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n" or
                struct.unpack(">II", data[16:24]) != (width, height)):
            raise ValueError("AFP preview geometry is invalid.")
        image = QImage.fromData(data, "PNG")
        if image.isNull() or image.width() != width or image.height() != height:
            raise ValueError("AFP preview could not be decoded.")
        pixmap = QPixmap.fromImage(image)
        key = key if key is not None else (id(self), 0, PREVIEW_DPI[0])
        self.cache.put(key, pixmap, details)
        self._show_pixmap(key, pixmap)

    def restore(self, key):
        pixmap = self.cache.get(key)
        if pixmap is None:
            return False
        self._show_pixmap(key, pixmap)
        return True

    def _show_pixmap(self, key, pixmap):
        same_page = self.last_key is not None and self.last_key[:2] == key[:2]
        self.last_key = key
        if not same_page:
            scale = PREVIEW_DPI[0] / key[2]
            self.setSceneRect(0, 0, max(1, round(pixmap.width() * scale)), max(1, round(pixmap.height() * scale)))
        if not self.isVisible():
            return
        if same_page and self.has_image:
            item = self._page_item
            item.setPixmap(pixmap)
            self._size_pixmap(item)
            return
        self.scene().clear()
        self._region_item = None
        item = self._page_item = self.scene().addPixmap(pixmap)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._size_pixmap(item)
        self.has_image = True
        self._refresh_zoom()
        if not same_page:
            self.verticalScrollBar().setValue(self.verticalScrollBar().minimum())

    def _size_pixmap(self, item):
        rect, bounds = self.sceneRect(), item.boundingRect()
        item.setTransform(QTransform.fromScale(rect.width() / bounds.width(), rect.height() / bounds.height()))

    def hideEvent(self, event):
        # Hidden scenes are a cache too: release their pixmaps and retain only
        # the shared, bounded LRU. Oversize active images are never cached.
        self.clear_region()
        if self.has_image:
            self.scene().clear()
            self._page_item = None
            self.has_image = False
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self._window_handle is None and (window := self.window().windowHandle()) is not None:
            self._window_handle = window
            window.screenChanged.connect(self._screen_changed)
            window.installEventFilter(self)
        if self.last_key is not None and not self.has_image and not self.restore(self.last_key):
            self.renderNeeded.emit()
        self.qualityChanged.emit()

    def _screen_changed(self, _screen):
        self.qualityChanged.emit()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            self.qualityChanged.emit()
        return super().eventFilter(watched, event)

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.Type.DevicePixelRatioChange:
            self.qualityChanged.emit()
        return result

    def contextMenuEvent(self, event):
        position = (self.viewport().mapToGlobal(self.viewport().rect().center())
                    if event.reason() == QContextMenuEvent.Reason.Keyboard else event.globalPos())
        self.menuRequested.emit(position)
        event.accept()

    def begin_region(self):
        self.clear_region()
        if self.has_image:
            self._region_active = True
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)
            self.setFocus()
            return True
        return False

    def clear_region(self):
        active = self._region_active or self.region is not None
        if self._region_item is not None:
            self.scene().removeItem(self._region_item)
            self._region_item = None
        self.viewport().unsetCursor()
        self._region_active = False
        self._region_start = self.region = None
        if active:
            self.regionChanged.emit()

    def _track_region(self, point):
        rect = self.sceneRect()
        fraction = region_fraction(rect, self._region_start, self.mapToScene(point))
        if fraction is None:
            if self._region_item is not None:
                self._region_item.hide()
            return None
        outline = region_rect(fraction, rect)
        if self._region_item is None:
            pen = QPen(QColor("#1989db"), 2, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            self._region_item = self.scene().addRect(outline, pen)
            self._region_item.setZValue(1)
        else:
            self._region_item.setRect(outline)
            self._region_item.show()
        return fraction

    def mousePressEvent(self, event):
        if self._region_active and event.button() == Qt.MouseButton.LeftButton:
            point = self.mapToScene(event.position().toPoint())
            if self.sceneRect().contains(point):
                self._region_start = point
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._region_start is not None:
            self._track_region(event.position().toPoint())
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._region_start is not None and event.button() == Qt.MouseButton.LeftButton:
            self.region = self._track_region(event.position().toPoint())
            self._region_start = None
            self._region_active = False
            self.viewport().unsetCursor()
            self.regionChanged.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event):
        if self.has_image and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y() or event.pixelDelta().y()
            if delta:
                point = event.position().toPoint()
                anchor = self.mapToScene(point)
                self.zoom(ZOOM_STEP if delta > 0 else 1 / ZOOM_STEP)
                shift = self.mapFromScene(anchor) - point
                horizontal = self.horizontalScrollBar()
                vertical = self.verticalScrollBar()
                horizontal.setValue(horizontal.value() + shift.x())
                vertical.setValue(vertical.value() + shift.y())
                event.accept()
                return
        super().wheelEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and (self._region_active or self.region is not None):
            self.clear_region()
            event.accept()
            return
        if (event.key() == Qt.Key.Key_Menu or
                (event.key() == Qt.Key.Key_F10 and event.modifiers() == Qt.KeyboardModifier.ShiftModifier)):
            self.menuRequested.emit(self.viewport().mapToGlobal(self.viewport().rect().center()))
            event.accept()
            return
        super().keyPressEvent(event)

    def fit_page(self):
        self._zoom_mode = "page"
        self._refresh_zoom()

    def fit_width(self):
        self._zoom_mode = "width"
        self._refresh_zoom()

    def zoom(self, factor):
        self.set_zoom(self.transform().m11() * factor)

    def set_zoom(self, scale):
        self._zoom_mode = "manual"
        self._manual_scale = max(0.25, min(4.0, scale))
        self._refresh_zoom()

    @property
    def zoom_percent(self):
        return round(100 * self.transform().m11())

    def _refresh_zoom(self):
        if not self.has_image:
            return
        policy = Qt.ScrollBarPolicy
        mode = self._zoom_mode
        self.setHorizontalScrollBarPolicy(policy.ScrollBarAsNeeded if mode == "manual" else policy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy({"manual": policy.ScrollBarAsNeeded,
                                         "width": policy.ScrollBarAlwaysOn,
                                         "page": policy.ScrollBarAlwaysOff}[mode])
        if mode == "page":
            self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)
        else:
            scale = self._manual_scale if mode == "manual" else max(1, self.viewport().width() - 8) / self.sceneRect().width()
            self.setTransform(QTransform.fromScale(scale, scale))
        self.zoomChanged.emit(self.zoom_percent)
        self.qualityChanged.emit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._zoom_mode != "manual":
            self._refresh_zoom()
        else:
            self.qualityChanged.emit()
