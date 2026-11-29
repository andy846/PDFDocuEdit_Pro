"""User-initiated QC exports from the current AFP preview."""
from math import isfinite

from PyQt6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QObject, pyqtSignal
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication, QMessageBox

from .artifacts import discard_render_artifact, read_artifact
from .region import crop_preview, region_mm


class RegionCapture(QObject):
    changed = pyqtSignal()
    status = pyqtSignal(str)
    requested = pyqtSignal(dict)

    def __init__(self, pane):
        super().__init__(pane)
        self.pane = pane
        self.view = None
        self.sequence = 0
        self.pending = False

    def begin(self, view):
        self.clear()
        self.view = view
        if view.begin_region():
            self.status.emit("Drag within this source page. Esc clears the selection.")
        else:
            self.view = None

    def clear(self):
        self.sequence += 1
        self.pending = False
        view, self.view = self.view, None
        if view is not None:
            view.clear_region()
        self.changed.emit()

    def selection_changed(self):
        if self.view is not None and self.view.region is None:
            self.clear()
        else:
            self.changed.emit()

    def ready(self):
        pane, view = self.pane, self.view
        return (view is not None and view.isVisible() and view.has_image and view.region is not None
                and view.last_key is not None and not pane.close_requested and pane.session.supervisor.access_allowed
                and pane.session.state in {"ready", "queued", "busy"})

    def _entry(self, dpi=None):
        view = self.view
        key = view.last_key if dpi is None else (*view.last_key[:2], dpi)
        return view.cache.entry(key)

    def copy(self, coordinates=False):
        if not self.ready() or self.pending:
            return
        entry = self._entry() if coordinates else self._entry(300)
        if entry is not None:
            pixmap, details = entry
            if not coordinates or (details and len(details) > 3 and self._valid_size(details[3])):
                self._publish(coordinates, pixmap.toImage() if not coordinates else None, details, self.sequence)
                return
        self.pending = True
        self.changed.emit()
        self.status.emit("Preparing 300 DPI source preview…")
        self.requested.emit({"sequence": self.sequence, "page_index0": self.view.last_key[1], "dpi": 300,
                             "coordinates": coordinates})

    @staticmethod
    def _valid_size(size):
        return (isinstance(size, (list, tuple)) and len(size) == 2
                and all(type(item) in (int, float) and isfinite(item) and item > 0 for item in size))

    def receive(self, operation, data):
        request = data.get("preview_request", {})
        ref = data.get("artifact")
        snapshot = self.pane.session.snapshot
        try:
            sequence = request.get("sequence")
            if sequence != self.sequence or not self.ready() or request.get("page_index0") != self.view.last_key[1]:
                return
            self.pending = False
            self.changed.emit()
            if operation == "error":
                self.status.emit(data.get("message", "300 DPI capture is unavailable for this page."))
                return
            raw = read_artifact(snapshot.directory, ref, snapshot.sha256)
            image = QImage.fromData(raw, "PNG")
            if data["dpi"] != 300 or image.isNull() or image.size().width() != data["width"] or image.height() != data["height"]:
                raise ValueError("Invalid QC image")
            self._publish(request["coordinates"], image, self.pane._render_details(data, request), sequence)
        except (KeyError, OSError, ValueError):
            self.status.emit("The requested 300 DPI region could not be copied.")
        finally:
            if ref is not None:
                discard_render_artifact(snapshot.directory, ref, snapshot.sha256)

    def _publish(self, coordinates, image, details, sequence):
        if coordinates:
            dimensions = details[3] if details and len(details) > 3 else None
            if not self._valid_size(dimensions):
                self.status.emit("The source page has no verified millimetre dimensions.")
                return
            x, y, width, height = region_mm(self.view.region, dimensions)
            page = self.view.last_key[1] + 1
            QApplication.clipboard().setText(f"Source page {page} | X {x:.2f} mm | Y {y:.2f} mm | "
                                              f"Width {width:.2f} mm | Height {height:.2f} mm")
            self.status.emit("Source page and region coordinates copied.")
            return
        issues, status = details[:2] if details else ([], "")
        if any(issue.get("impact") == "omission" for issue in issues) or status == "Incomplete":
            answer = QMessageBox.question(self.pane, "Incomplete AFP preview",
                                          "This preview has omitted content. Copy the visible region?",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                          QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes or sequence != self.sequence or not self.ready():
                return
        cropped = crop_preview(image, self.view.region)
        encoded = QByteArray()
        buffer = QBuffer(encoded)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if cropped.isNull() or not cropped.save(buffer, "PNG"):
            self.status.emit("The region could not be encoded as PNG.")
            return
        data = QMimeData()
        data.setImageData(cropped)
        data.setData("image/png", encoded)
        QApplication.clipboard().setMimeData(data)
        self.status.emit("300 DPI preview region copied.")
