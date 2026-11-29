"""Per-document AFP search results and source tag inspection."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .contracts import TEXT_SEARCH_RESULT_LIMIT
from .models import Rows

TEXT_COLUMNS = [("Page", "page"), ("Preview text", "text"), ("Group", "group"), ("Group pages", "span")]
INDEX_COLUMNS = [("Group", "group"), ("Pages", "span"), ("Tag", "tag"), ("Value", "value"),
                 ("Status", "status_text"), ("Document", "document_id"), ("Source byte", "offset")]


class SearchPanel(QWidget):
    requested = pyqtSignal(str, dict)
    invalidated = pyqtSignal()
    pageRequested = pyqtSignal(int)

    def __init__(self, table_factory, source_codec, parent=None):
        super().__init__(parent)
        self.mode = "text"
        self.query = ""
        self.sequence = 0
        self.loading = False
        self.detail_dialog = None
        self.cursor = 0
        self._requested_cursor = 0
        self._scan_cursor = 0
        self._text_first_page = None
        self._text_skipped = 0
        self._text_items = []
        self.cursor_history = []
        self.next_cursor = None
        self._request = {}
        self._text_model = Rows(TEXT_COLUMNS, self)
        self._index_model = Rows(INDEX_COLUMNS, self)
        self.model = self._text_model
        self.view = table_factory(self.model)
        self.view.setAccessibleName("AFP search results")
        self.view.horizontalHeader().setMaximumSectionSize(320)
        self.view.clicked.connect(self._open_hit)
        self.view.activated.connect(self._open_hit)
        self.view.selectionModel().currentChanged.connect(self._sync_actions)
        layout = QVBoxLayout(self)
        toolbar = QHBoxLayout()
        self.status = QLabel("Search decoded page text.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        toolbar.addWidget(self.status, 1)
        self.kind = QComboBox()
        self.kind.setAccessibleName("AFP index content")
        for label, value in (("Groups and tags", "all"), ("Groups", "groups"), ("Tags", "tags")):
            self.kind.addItem(label, value)
        self.codec = QComboBox()
        self.codec.setAccessibleName("Fallback code page for AFP tags")
        self.codec.addItem(f"Open setting ({source_codec.upper()})" if source_codec in ("cp037", "cp500") else "Open setting", None)
        for name in ("cp037", "cp500"):
            self.codec.addItem(name.upper(), name)
        for widget in (self.kind, self.codec):
            widget.hide()
            widget.currentIndexChanged.connect(self._reset)
            toolbar.addWidget(widget)
        layout.addLayout(toolbar)
        self.tag_filters = QWidget()
        tag_row = QHBoxLayout(self.tag_filters)
        tag_row.setContentsMargins(0, 0, 0, 0)
        self.tag_name = QLineEdit(placeholderText="Exact TLE name", maxLength=256)
        self.tag_value = QLineEdit(placeholderText="Exact TLE value", maxLength=256)
        self.apply_tags = QPushButton("Filter TLE")
        clear_tags = QPushButton("Clear")
        for widget in (self.tag_name, self.tag_value, self.apply_tags, clear_tags):
            tag_row.addWidget(widget)
        for field in (self.tag_name, self.tag_value):
            field.returnPressed.connect(lambda: self.start(""))
        self.apply_tags.clicked.connect(lambda: self.start(""))
        clear_tags.clicked.connect(self._clear_tags)
        self.tag_filters.hide()
        layout.addWidget(self.tag_filters)
        layout.addWidget(self.view, 1)
        buttons = QHBoxLayout()
        self.first = QPushButton("Group first page")
        self.last = QPushButton("Group last page")
        self.details = QPushButton("Tag details…")
        self.previous = QPushButton("Previous results")
        self.next = QPushButton("Next results")
        for button in (self.first, self.last, self.details):
            buttons.addWidget(button)
        buttons.addStretch()
        buttons.addWidget(self.previous)
        buttons.addWidget(self.next)
        layout.addLayout(buttons)
        self.first.clicked.connect(lambda: self._go_to("first_page"))
        self.last.clicked.connect(lambda: self._go_to("last_page"))
        self.details.clicked.connect(self._show_details)
        self.previous.clicked.connect(self._previous)
        self.next.clicked.connect(self._next)
        self._sync_actions()

    def set_mode(self, mode):
        if self.mode == mode:
            return
        self.mode = mode
        index_mode = mode == "index"
        self.model = self._index_model if index_mode else self._text_model
        self.view.setModel(self.model)
        self.view.selectionModel().currentChanged.connect(self._sync_actions)
        self.kind.setVisible(index_mode)
        self.codec.setVisible(index_mode)
        self.tag_filters.setVisible(index_mode)
        self._reset()

    def _reset(self):
        self.sequence += 1
        self.invalidated.emit()
        if self.detail_dialog:
            self.detail_dialog.reject()
        self.loading = False
        self.cursor = 0
        self.cursor_history.clear()
        self.next_cursor = None
        self.model.replace([])
        self.status.setText("Enter a query, or leave it blank to browse." if self.mode == "index"
                            else "Search decoded page text.")
        self._sync_actions()

    def _clear_tags(self):
        self.tag_name.clear()
        self.tag_value.clear()
        self.start(self.query)

    def start(self, query):
        self.query = query
        self._reset()
        self._request = {"query": query.strip()}
        if self.mode == "index":
            self._request.update(kind=self.kind.currentData(), codec=self.codec.currentData(),
                                 tag_name=self.tag_name.text(), tag_value=self.tag_value.text())
        self._load(0)

    def _load(self, cursor, *, continuing=False):
        if not continuing:
            self._requested_cursor = cursor
            self._text_first_page = None
            self._text_skipped = 0
            self._text_items = []
        self._scan_cursor = cursor
        self.sequence += 1
        self.loading = True
        self.status.setText("Searching AFP index…" if self.mode == "index" else "Searching page text…")
        self._sync_actions()
        operation = "search_index" if self.mode == "index" else "search"
        payload = {**self._request, "cursor": cursor, "sequence": self.sequence}
        if operation == "search":
            payload["limit"] = TEXT_SEARCH_RESULT_LIMIT - len(self._text_items)
        self.requested.emit(operation, payload)

    def _next(self):
        if self.next_cursor is not None and not self.loading:
            self._load(self.next_cursor)

    def _previous(self):
        if self.cursor_history and not self.loading:
            self._load(self.cursor_history[-1])

    def receive(self, operation, data):
        if data.get("search_sequence") != self.sequence:
            return False
        if operation == "index_tag_details":
            if self.detail_dialog:
                self.detail_dialog.receive(data)
            return True
        if operation == "search":
            if self._text_first_page is None:
                self._text_first_page = data.get("first_page")
            self._text_skipped += data.get("incomplete_pages", 0)
            next_cursor = data.get("next_cursor")
            if next_cursor is not None and (type(next_cursor) is not int or next_cursor <= self._scan_cursor):
                raise ValueError("AFP text search cursor did not advance.")
            self._text_items.extend(data["items"])
            if len(self._text_items) > TEXT_SEARCH_RESULT_LIMIT:
                raise ValueError("AFP text search returned too many results.")
            if data.get("work_limited") and next_cursor is not None and len(self._text_items) < TEXT_SEARCH_RESULT_LIMIT:
                self._load(next_cursor, continuing=True)
                return True
            data = {**data, "items": self._text_items}
        self.loading = False
        if self._requested_cursor > self.cursor:
            self.cursor_history.append(self.cursor)
        elif self._requested_cursor < self.cursor:
            self.cursor_history.pop()
        self.cursor = self._requested_cursor
        rows = []
        for item in data["items"]:
            first, last = item.get("first_page"), item.get("last_page")
            span = f"{first:,}–{last:,}" if first is not None and last is not None else None
            status = item.get("status", "").replace("_", " ").capitalize()
            tag = item.get("label") if item.get("kind") == "tag" else ""
            rows.append({**item, "span": span, "tag": tag, "status_text": status})
        self.model.replace(rows)
        self.next_cursor = data.get("next_cursor")
        if operation == "search_index":
            self._index_status(data)
        else:
            self._text_status(data)
        self._sync_actions()
        return True

    def _index_status(self, data):
        total = data["total"]
        if data.get("has_index") is False:
            message = "No searchable AFP index"
            if total:
                message += f" · {total:,} inspection entries"
        elif not total:
            message = "No index matches"
        else:
            message = f"{self.cursor + 1:,}–{self.cursor + len(data['items']):,} of {total:,} index results"
        notes = [message, "Index scan complete" if data["complete"] else "Partial index coverage"]
        if data.get("limited"):
            notes.append("Index limit reached")
        if data.get("unsupported_tags"):
            notes.append(f"{data['unsupported_tags']:,} tags require raw inspection")
        if data.get("unverified_tags"):
            notes.append(f"{data['unverified_tags']:,} tags use unverified decoding")
        self.status.setText(" · ".join(notes))

    def _text_status(self, data):
        through = data.get("through_page")
        first = self._text_first_page
        span = (f"Pages checked {first:,}–{through:,} / {data['total_pages']:,}"
                if first is not None and through is not None and through >= first
                else f"Scanned {data['scanned_pages']:,} / {data['total_pages']:,} pages")
        notes = [
            f"{len(data['items']):,} preview text matches" if data["items"] else "No preview text matches",
            span,
        ]
        if self.next_cursor is not None:
            notes.append("Select Next results to continue")
        elif self._text_skipped or not data["complete"]:
            notes.append("Partial text coverage")
        else:
            notes.append("End of document")
        if self._text_skipped:
            notes.append(f"{self._text_skipped:,} pages with incomplete text")
        self.status.setText(" · ".join(notes))

    def interrupt(self, message):
        if self.loading or self.detail_dialog:
            self.sequence += 1
        if self.loading:
            self.loading = False
            self.status.setText(message)
            self._sync_actions()
        if self.detail_dialog:
            self.detail_dialog.failed(message)

    def progress(self, sequence, fraction, message):
        if sequence != self.sequence:
            return
        label = self.status if self.loading else self.detail_dialog.status if self.detail_dialog else None
        if label is not None:
            label.setText(f"{message} · {fraction:.0%}")

    def failed(self, operation, message, sequence):
        if sequence != self.sequence:
            return False
        if operation == "index_tag_details":
            if self.detail_dialog:
                self.detail_dialog.failed(message)
        else:
            self.loading = False
            self.status.setText(message)
            self._sync_actions()
        return True

    def _selected(self):
        index = self.view.currentIndex()
        return self.model.rows[index.row()] if index.isValid() else {}

    def _sync_actions(self, *_):
        row = self._selected()
        self.first.setEnabled(not self.loading and bool(row.get("first_page")))
        self.last.setEnabled(not self.loading and bool(row.get("last_page")))
        self.details.setVisible(self.mode == "index")
        self.details.setEnabled(not self.loading and row.get("kind") == "tag")
        self.previous.setVisible(bool(self.cursor_history))
        self.previous.setEnabled(not self.loading)
        self.next.setVisible(self.next_cursor is not None)
        self.next.setEnabled(not self.loading)

    def _open_hit(self, index):
        if index.isValid() and not self.loading:
            page = self.model.rows[index.row()].get("page")
            if type(page) is int and page > 0:
                self.pageRequested.emit(page)

    def _go_to(self, key):
        page = self._selected().get(key)
        if not self.loading and type(page) is int and page > 0:
            self.pageRequested.emit(page)

    def _show_details(self):
        if self.detail_dialog is not None:
            return
        row = self._selected()
        if row.get("kind") != "tag":
            return
        dialog = self.detail_dialog = TagDetails(row["offset"], self)
        dialog.requested.connect(lambda cursor: self.requested.emit("index_tag_details", {
            "offset": dialog.offset, "cursor": cursor, "sequence": self.sequence,
        }))
        dialog.finished.connect(self._close_details)
        dialog.open()
        dialog.load(0)

    def _close_details(self):
        self.sequence += 1
        self.invalidated.emit()
        self.detail_dialog.deleteLater()
        self.detail_dialog = None


class TagDetails(QDialog):
    requested = pyqtSignal(int)

    def __init__(self, offset, parent):
        super().__init__(parent)
        self.offset = offset
        self.cursor = 0
        self.next_cursor = None
        self.setWindowTitle(f"AFP tag at source byte {offset:,}")
        self.resize(650, 360)
        layout = QVBoxLayout(self)
        self.status = QLabel("Loading raw tag details…")
        layout.addWidget(self.status)
        self.details = QPlainTextEdit(readOnly=True)
        self.details.setAccessibleName("Raw AFP tag bytes")
        layout.addWidget(self.details, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.more = buttons.addButton("More", QDialogButtonBox.ButtonRole.ActionRole)
        self.more.clicked.connect(lambda: self.load(self.next_cursor))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def load(self, cursor):
        self.cursor = cursor
        self.more.setEnabled(False)
        self.requested.emit(cursor)

    def receive(self, data):
        if data.get("offset") != self.offset or data.get("cursor") != self.cursor:
            return
        self.next_cursor = data.get("next_cursor")
        for item in data["items"]:
            identifier = item.get("id")
            label = f"Triplet 0x{identifier:02X} payload" if identifier is not None else "Unparsed bytes"
            self.details.appendPlainText(
                f"Byte {item['offset']:,} · {label} · {item['raw_hex'].upper()}"
            )
        self.status.setText("Raw AFP data" if data["items"] or self.cursor else "No raw data available")
        self.more.setEnabled(self.next_cursor is not None)

    def failed(self, message):
        self.status.setText(message)
