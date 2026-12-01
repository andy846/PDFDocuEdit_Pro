"""Document outline (table of contents) navigation panel."""

from __future__ import annotations

from PyQt6.QtCore import Qt, QThreadPool, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from core.tasks import FunctionTask
from styles.tokens import S

from .icons import icon


def toc_to_zero_based(toc: list[tuple[int, str, int]]) -> list[tuple[int, str, int | None]]:
    """Convert a fitz TOC (one-based pages) into zero-based page indexes."""
    converted: list[tuple[int, str, int | None]] = []
    for level, title, page in toc:
        converted.append((max(1, int(level)), str(title), int(page) - 1 if int(page) > 0 else None))
    return converted


class _OutlineTree(QTreeWidget):
    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if (item := self.currentItem()) is not None:
                self.itemClicked.emit(item, self.currentColumn())
            event.accept()
        else:
            super().keyPressEvent(event)


class OutlinePanel(QFrame):
    """Tree view of the document outline; clicking a node jumps to its page."""

    jumpRequested = pyqtSignal(int)
    labelJumpRequested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("navSubPanel")
        self._engine = None
        self._identity = None
        self._task = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(S.SM, S.SM, S.SM, S.SM)
        layout.setSpacing(S.SM)
        jump = QPushButton("Go to Page Label…")
        jump.clicked.connect(self.labelJumpRequested.emit)
        layout.addWidget(jump)

        self._tree = _OutlineTree()
        self._tree.setObjectName("outlineTree")
        self._tree.setHeaderLabels(["Outline", "Page"])
        self._tree.setUniformRowHeights(True)
        self._tree.itemClicked.connect(self._on_item_clicked)
        layout.addWidget(self._tree, 1)

        self._empty = QLabel("This document has no outline")
        self._empty.setObjectName("navEmpty")
        self._empty.setWordWrap(True)
        self._empty.hide()
        layout.addWidget(self._empty)

    def load_toc(self, toc: list[tuple[int, str, int | None, str]]) -> None:
        self._tree.clear()
        if not toc:
            self._empty.show()
            self._tree.hide()
            return
        self._empty.hide()
        self._tree.show()
        parents: dict[int, QTreeWidgetItem] = {}
        for level, title, page, label in toc:
            level = max(1, level)
            page_text = str(page + 1) if page is not None else "—"
            if label:
                page_text = f"{page_text} · {label}"
            item = QTreeWidgetItem([title, page_text])
            item.setData(0, Qt.ItemDataRole.UserRole, page)
            item.setIcon(0, icon("file-text", 14))
            if page is None:
                item.setToolTip(0, "No valid destination in this PDF")
            if level <= 1 or not parents:
                self._tree.addTopLevelItem(item)
            else:
                parent = parents.get(level - 1)
                if parent is None:
                    self._tree.addTopLevelItem(item)
                else:
                    parent.addChild(item)
            parents[level] = item

    def clear(self) -> None:
        self._identity = self._engine = None
        self._tree.clear()
        self._empty.show()
        self._tree.hide()

    def follow(self, engine) -> None:
        identity = (engine.document_id, engine.revision)
        if self._engine is engine and self._identity == identity:
            return
        self.clear()
        self._engine, self._identity = engine, identity
        self._empty.setText("Reading outline…")
        if self._task is None:
            self._start()

    def _start(self):
        engine, identity = self._engine, self._identity
        if engine is None or not engine.is_loaded():
            return
        self._running = (engine, identity)
        self._task = FunctionTask(engine.outline_entries)
        self._task.signals.result.connect(self._loaded)
        self._task.signals.error.connect(self._error)
        self._task.signals.finished.connect(self._finished)
        QThreadPool.globalInstance().start(self._task)

    def _loaded(self, entries):
        if self._running == (self._engine, self._identity):
            engine = self._engine
            if (engine.document_id, engine.revision) == self._identity:
                self._empty.setText("This document has no outline")
                self.load_toc(entries)
            else:
                self.follow(engine)

    def _error(self, _message):
        if self._running == (self._engine, self._identity):
            self._empty.setText("This PDF outline could not be read")

    def _finished(self):
        self._task = None
        if self._running != (self._engine, self._identity):
            self._start()

    def _on_item_clicked(self, item: QTreeWidgetItem | None, _column=0) -> None:
        page = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if page is not None:
            self.jumpRequested.emit(int(page))
