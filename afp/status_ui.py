"""Compact AFP preview metadata and per-document activity."""
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QLabel, QSizePolicy

from ui.task_bar import TaskBar

from .contracts import ENGINEERING_OPERATIONS, RENDER_OPERATIONS, SEARCH_OPERATIONS


class PageContext(QLabel):
    """Keep the full media evidence available without growing the preview header."""

    def __init__(self):
        super().__init__()
        self.setObjectName("secondary")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._summary = ""

    def describe(self, summary, details=""):
        self._summary = summary
        self.setToolTip(details or summary)
        self.setAccessibleName(details or summary)
        self._elide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(self._summary, Qt.TextElideMode.ElideRight, self.width()))


class Fidelity(QLabel):
    def __init__(self):
        super().__init__()
        self.setObjectName("afpFidelity")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.describe("Opening…")

    def describe(self, text, level="neutral", detail=""):
        symbol = {"warning": "⚠", "error": "⊗", "neutral": "ⓘ"}[level]
        self.setText(f"{symbol}  {text}")
        message = "\n".join(filter(None, (text, detail, "Read-only AFP preview · not production validated.")))
        self.setToolTip(message)
        self.setAccessibleName(message)
        if self.property("level") != level:
            self.setProperty("level", level)
            self.style().unpolish(self)
            self.style().polish(self)


_LABELS = {
    "preparing": "Opening", "open": "Opening", "profile": "Applying profile",
    "preflight": "Checking", "recheck": "Checking", "report": "Exporting",
    "publish": "Publishing", "print": "Printing",
    **dict.fromkeys(SEARCH_OPERATIONS, "Searching"),
    **dict.fromkeys(RENDER_OPERATIONS, "Rendering"),
    **dict.fromkeys(ENGINEERING_OPERATIONS, "Processing AFP"),
}


class DocumentActivity(TaskBar):
    """Delay progress UI for short worker calls. Printing always owns its cancel action."""

    changed = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self._detail.setTextFormat(Qt.TextFormat.PlainText)
        self._detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._delay = QTimer(self)
        self._delay.setSingleShot(True)
        self._delay.setInterval(500)
        self._delay.timeout.connect(self._reveal)
        self.key = None
        self.caption = self.detail = ""
        self.fraction = None
        self.cancelling = False

    def follow(self, key, operation=""):
        if self.key == key:
            return
        self._delay.stop()
        self.clear()
        self.key = key
        self.cancelling = False
        self.detail = ""
        self.fraction = None
        if key is not None:
            self.caption = _LABELS.get(operation, "Loading") + "…"
            if operation == "print":
                self._reveal()
            else:
                self._delay.start()
        else:
            self.caption = ""
        self.changed.emit()

    def _reveal(self):
        if self.key is None:
            return
        self.start(self.caption, owner=self.key)
        self._display()

    def progress(self, fraction, message):
        if self.key is None or self.cancelling:
            return
        self.fraction = fraction
        self.detail = message
        if self.active:
            self._display()
        self.changed.emit()

    def _display(self):
        total = 100 if self.fraction is not None else 0
        self.update_progress(round((self.fraction or 0) * 100), total, self.detail)
        self._detail.setToolTip(self.detail)
        if self.cancelling:
            self.set_cancelling()

    def cancelling_now(self):
        if self.key is not None:
            self.cancelling = True
            if self.active:
                self.set_cancelling()
            self.changed.emit()

    def summary(self):
        if self.cancelling:
            return "Cancelling…"
        if self.fraction is not None:
            return f"{self.caption.rstrip('…')} {self.fraction:.0%}"
        return self.caption
