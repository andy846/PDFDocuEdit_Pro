"""Side-by-side views of verified source sides."""
from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .renderer import Preview


class SheetCanvas(QWidget):
    modeChanged = pyqtSignal()

    def __init__(self, cache):
        super().__init__()
        self.sequence = 0
        self.companion_page = None
        self.primary = Preview(cache=cache)
        self.companion = Preview(cache=cache)
        self.primary_column, self.primary_label = self._column(self.primary)
        self.companion_column, self.companion_label = self._column(self.companion)
        self.mode = QComboBox()
        self.mode.setAccessibleName("AFP page view")
        self.mode.addItems(("Logical Pages", "Sheet Preview"))
        self.mode.setEnabled(False)
        self.mode.currentIndexChanged.connect(self.modeChanged)
        self.notice = QLabel()
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        self.notice.hide()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        controls = QHBoxLayout()
        controls.addWidget(self.mode)
        controls.addWidget(self.notice, 1)
        layout.addLayout(controls)
        self.sides = QHBoxLayout()
        self.sides.addWidget(self.primary_column, 1)
        self.sides.addWidget(self.companion_column, 1)
        layout.addLayout(self.sides, 1)
        self.reset()

    @staticmethod
    def _column(view):
        column = QWidget()
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label)
        layout.addWidget(view, 1)
        return column, label

    @property
    def active(self):
        return bool(self.mode.currentIndex())

    def _notice(self, text):
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def reset(self, text=""):
        self.sequence += 1
        self.companion_page = None
        self.companion_label.setToolTip("")
        self.companion.message("")
        self.companion_column.hide()
        self.primary_label.hide()
        self._notice(text)

    def unavailable(self, reason):
        with QSignalBlocker(self.mode):
            self.mode.setCurrentIndex(0)
        self.reset(reason)

    @staticmethod
    def _label(side, page, media):
        values = [f"{side} · Source page {page:,}"]
        for title, key in (("Paper", "paper"), ("Stock", "stock"), ("Medium Map", "medium_map"),
                           ("CALL TRAY", "call_tray"), ("Profile Tray", "tray")):
            values.append(f"{title} {media.get(key) or 'Undetermined'}")
        return " · ".join(values)

    def show_pair(self, pair):
        front, page = pair["front"], pair["page"]
        is_front = page == front
        left, right = ((self.primary_column, self.companion_column) if is_front else
                       (self.companion_column, self.primary_column))
        self.sides.insertWidget(0, left, 1)
        self.sides.insertWidget(1, right, 1)
        current = "front" if is_front else "back"
        other = "back" if is_front else "front"
        self.primary_label.setText(self._label(current.title(), page, pair[current + "_media"]))
        self.primary_label.show()
        self.companion_page = pair[other]
        if pair["mode"] != "simplex":
            self.companion_label.setText(self._label(other.title(), self.companion_page, pair[other + "_media"])
                                         if self.companion_page else "Back · No source page")
            self.companion.message("Rendering AFP preview…" if self.companion_page else "No source page")
            self.companion_column.show()
        self._notice(f"Sheet {pair['sheet']:,} · {pair['mode'].replace('-', ' ')}")
