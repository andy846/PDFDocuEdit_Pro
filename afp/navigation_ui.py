"""Lazy source-page navigation over verified AFP brackets."""
from PyQt6.QtCore import QSignalBlocker, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QLabel,
    QMenu,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

_ROW = Qt.ItemDataRole.UserRole


class Navigation(QWidget):
    requested = pyqtSignal(dict)
    pageRequested = pyqtSignal(int)

    def __init__(self, pages, parent=None):
        super().__init__(parent)
        self.serial = 0
        self.page = 1
        self.following = []
        self.windows = {}
        self.expanded = set()
        self.setMaximumWidth(310)
        self.mode = QComboBox()
        self.mode.setAccessibleName("AFP navigation")
        self.mode.addItems(("Pages", "Document Groups"))
        self.stack = QStackedWidget()
        self.stack.addWidget(pages)
        grouped = QWidget()
        groups = QVBoxLayout(grouped)
        groups.setContentsMargins(0, 0, 0, 0)
        self.tree = QTreeWidget()
        self.tree.setAccessibleName("AFP document groups")
        self.tree.setColumnCount(2)
        self.tree.setColumnHidden(1, True)
        self.tree.setHeaderHidden(True)
        groups.addWidget(self.tree, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        groups.addWidget(self.status)
        self.stack.addWidget(grouped)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.mode)
        layout.addWidget(self.stack, 1)
        self.mode.currentIndexChanged.connect(self._mode)
        self.tree.itemExpanded.connect(self._expand)
        self.tree.itemCollapsed.connect(self._collapse)
        self.tree.itemActivated.connect(self._activate)
        self.tree.itemClicked.connect(self._activate)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._group_menu)

    def _mode(self, index):
        self.stack.setCurrentIndex(index)
        if index:
            self.follow(self.page)

    def _find(self, offset):
        if offset is None:
            return self.tree.invisibleRootItem()
        matches = self.tree.findItems(str(offset), Qt.MatchFlag.MatchExactly | Qt.MatchFlag.MatchRecursive, 1)
        return matches[0] if matches else None

    def _request(self, **payload):
        self.requested.emit({**payload, "sequence": self.serial})

    def _expand(self, item):
        row = item.data(0, _ROW)
        if row and row.get("has_children"):
            self.expanded.add(row["offset"])
            if row["offset"] not in self.windows:
                self._request(parent=row["offset"], cursor=0)

    def _collapse(self, item):
        row = item.data(0, _ROW)
        if row and "offset" in row:
            self.expanded.discard(row["offset"])

    def _activate(self, item):
        row = item.data(0, _ROW)
        if not row:
            return
        if "window" in row:
            self.following.clear()
            self._request(**row["window"])
        elif row["page"] is not None and row["page"] != self.page:
            self.pageRequested.emit(row["page"])

    def _group_menu(self, point):
        item = self.tree.itemAt(point)
        row = item.data(0, _ROW) if item is not None else None
        if not row or row.get("kind") not in {"group", "document"} or row["page"] is None:
            return
        menu = QMenu(self.tree)
        first = menu.addAction("Go to first page")
        last = menu.addAction("Go to last page")
        choice = menu.exec(self.tree.viewport().mapToGlobal(point))
        if choice is first:
            self.pageRequested.emit(row["page"])
        elif choice is last:
            self.pageRequested.emit(row["last_page"])
        menu.deleteLater()

    def follow(self, page):
        self.page = page
        if not self.mode.currentIndex():
            return
        self.serial += 1
        self.following.clear()
        self.tree.setCurrentItem(None)
        self.status.setText("Locating source page…")
        self._request(page=page)

    def interrupted(self, message):
        self.serial += 1
        self.following.clear()
        if self.mode.currentIndex():
            self.status.setText(message)

    def receive(self, data, request):
        if request.get("sequence") != self.serial:
            return
        if data["page"] is not None:
            self.following = list(zip(data["path"], data["windows"], strict=True))
            if not self.following and None not in self.windows:
                self._request(parent=None, cursor=0)
        else:
            parent = data["parent"]
            container = self._find(parent)
            if container is None:
                return
            if self.windows.get(parent) != data['cursor']:
                self._replace(container, parent, data)
        label = "Partial group coverage" if not data["complete"] or data["limited"] else ""
        if data["page"] is not None and not self.following:
            label = "No verified group path for this page" + (" · " + label if label else "")
        self.status.setText(label)
        self._continue()

    def _replace(self, container, parent, data):
        with QSignalBlocker(self.tree):
            old = container.takeChildren()
            for node in old:
                self._forget(node)
            cursor = data["cursor"]
            self.windows[parent] = cursor
            if cursor:
                self._window_item(container, parent, max(0, cursor - 100), "Previous items")
            for row in data["items"]:
                first, last = row["page"], row["last_page"]
                kind = row["kind"]
                if kind == "page":
                    label = f"Page {first:,}"
                else:
                    name = row["label"] or (f"Document {row['document_id']}" if kind == "document" else "Unnamed group")
                    span = f"{first:,}–{last:,} · {last - first + 1:,} pages" if first is not None else "No pages"
                    label = f"{name} · {span}"
                item = QTreeWidgetItem(container, [label, str(row["offset"])])
                item.setData(0, _ROW, row)
                item.setToolTip(0, label)
                if row["has_children"]:
                    item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            if data["next_cursor"] is not None:
                self._window_item(container, parent, data["next_cursor"], "Next items")
        for child_index in range(container.childCount()):
            child = container.child(child_index)
            row = child.data(0, _ROW)
            if row.get("offset") in self.expanded and row.get("has_children"):
                child.setExpanded(True)

    def _forget(self, node):
        row = node.data(0, _ROW)
        if row and "offset" in row:
            self.windows.pop(row["offset"], None)
        for index in range(node.childCount()):
            self._forget(node.child(index))

    @staticmethod
    def _window_item(container, parent, cursor, label):
        item = QTreeWidgetItem(container, [label])
        item.setData(0, _ROW, {"window": {"parent": parent, "cursor": cursor}})

    def _continue(self):
        while self.following:
            offset, window = self.following[0]
            if self.windows.get(window["parent"]) != window["cursor"]:
                self._request(**window)
                return
            item = self._find(offset)
            if item is None:
                self.following.clear()
                return
            self.following.pop(0)
            if self.following:
                with QSignalBlocker(self.tree):
                    item.setExpanded(True)
                    self.expanded.add(offset)
            else:
                self.tree.setCurrentItem(item)
                self.tree.scrollToItem(item)
