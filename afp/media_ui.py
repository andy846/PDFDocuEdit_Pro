"""Compact, independently paginated Media inspector for an AFP document."""
from PyQt6.QtCore import QModelIndex, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from styles.tokens import S

from .media import MEDIA_BATCH, media_row, parse_selector, selector_label
from .models import Rows


class MediaPanel(QWidget):
    queryRequested = pyqtSignal(dict)
    definitionsRequested = pyqtSignal(int, int)
    pageRequested = pyqtSignal(int)

    def __init__(self, table_factory):
        super().__init__()
        self.filters = {}
        self.sequence = 0
        self.offset = 0
        self.matched = 0
        self.current_page = 1
        self.requested_anchor = None
        self.available = False
        self.loading = False
        self._tray_dialog = None
        self.model = Rows([("Page", "page_number"), ("CALL TRAY (AFP)", "call_tray"), ("Medium Map", "medium_map"),
                           ("Profile Tray", "tray"), ("Status", "status"), ("Stock", "stock"), ("Sides", "sides_label"),
                           ("FormDef", "form_def")], self)
        self.view = table_factory(self.model)
        self.view.setAccessibleName("AFP Media results")
        self.view.verticalHeader().hide()
        self.view.horizontalHeader().setMaximumSectionSize(220)
        self.view.clicked.connect(self._open_page)
        self.view.activated.connect(self._open_page)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(S.XS, S.XS, S.XS, S.XS)
        self.status = QLabel("Media: Not Checked")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.page_evidence = QLabel()
        self.page_evidence.setTextFormat(Qt.TextFormat.PlainText)
        self.page_evidence.setWordWrap(True)
        self.page_evidence.hide()
        layout.addWidget(self.page_evidence)
        self.notice = QLabel()
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        self.notice.hide()
        layout.addWidget(self.notice)

        self.tray_details = QPushButton("CALL TRAY details…")
        self.tray_details.setEnabled(False)
        self.tray_details.clicked.connect(self._show_tray_details)
        tools = QHBoxLayout()
        tools.addWidget(self.tray_details)

        toggle = self.filter_toggle = QPushButton("Media filters")
        toggle.setCheckable(True)
        toggle.setEnabled(False)
        tools.addWidget(toggle)
        layout.addLayout(tools)
        options = QWidget()
        form = QFormLayout(options)
        form.setContentsMargins(0, 0, 0, 0)
        self.stock, self.tray, self.selector = QLineEdit(), QLineEdit(), QLineEdit()
        for field in (self.stock, self.tray, self.selector):
            field.setMaxLength(120)
            field.returnPressed.connect(self._apply_filters)
        form.addRow("Stock", self.stock)
        self.selector.setMaxLength(12)
        self.selector.setPlaceholderText("e.g. 3 or 0x03")
        form.addRow("CALL TRAY (AFP)", self.selector)
        form.addRow("Profile Tray", self.tray)
        self.sides = QComboBox()
        for text, value in (("All", ""), ("Simplex", "simplex"), ("Duplex", "duplex"), ("Unknown", "unknown")):
            self.sides.addItem(text, value)
        form.addRow("Sides", self.sides)
        self.unresolved = QCheckBox("Unresolved preflight")
        form.addRow(self.unresolved)
        self.unresolved_tray = QCheckBox("Undetermined or conflicting CALL TRAY")
        form.addRow(self.unresolved_tray)
        self.filter_error = QLabel()
        self.filter_error.setWordWrap(True)
        self.filter_error.hide()
        form.addRow(self.filter_error)
        apply = QPushButton("Apply filters")
        apply.clicked.connect(self._apply_filters)
        reset = QPushButton("Clear")
        reset.clicked.connect(self._clear_filters)
        controls = QHBoxLayout()
        controls.addWidget(apply)
        controls.addWidget(reset)
        form.addRow(controls)
        toggle.toggled.connect(options.setVisible)
        options.hide()
        layout.addWidget(options)
        layout.addWidget(self.view, 1)

        navigation = QHBoxLayout()
        self.previous = QPushButton("Previous Media")
        self.next = QPushButton("Next Media")
        self.previous.clicked.connect(lambda: self._query(self.offset - MEDIA_BATCH))
        self.next.clicked.connect(lambda: self._query(self.offset + MEDIA_BATCH))
        navigation.addWidget(self.previous)
        navigation.addWidget(self.next)
        layout.addLayout(navigation)
        self._sync_navigation()

    def set_notice(self, text):
        self.notice.setText(text)
        self.notice.setVisible(bool(text))

    def refresh(self, preflight, page):
        self.available = True
        self.filter_toggle.setEnabled(True)
        self.tray_details.setEnabled(True)
        pages = preflight["pages"]
        has_selectors = not pages or "call_tray_status" in pages[0]["requested"]
        if has_selectors and not any(self.filters.values()) and page <= MEDIA_BATCH:
            self.sequence += 1
            total = preflight["page_total"] or 0
            self.receive({"sequence": self.sequence, "rows": [media_row(row) for row in pages],
                          "offset": 0, "matched": total, "total": total, "status": preflight["status"],
                          "anchor_filtered": False}, page)
        else:
            self._query(0, page)

    def follow(self, page, *, load=False):
        self.current_page = page
        self.page_evidence.setText(f"Page {page:,} · Loading media…" if self.available else "")
        self.page_evidence.setVisible(self.available)
        if load and self.loading and self.requested_anchor != page:
            self.view.setCurrentIndex(QModelIndex())
            self._query(self.offset, page)
            return
        for index, row in enumerate(self.model.rows):
            if row["page_number"] == page:
                current = self.model.index(index, 0)
                self.view.setCurrentIndex(current)
                self.view.scrollTo(current)
                self.page_evidence.setText(
                    f"Page {page:,} · CALL TRAY {row['call_tray']}\n"
                    f"Medium Map {row['medium_map'] or 'Undetermined'} · Profile Tray {row['tray'] or 'Not mapped'}"
                )
                return
        self.view.clearSelection()
        self.view.setCurrentIndex(QModelIndex())
        self.page_evidence.setText(f"Page {page:,} · Media unavailable in this result window." if self.available else "")
        if load and self.available and not self.loading:
            self._query(self.offset, page)

    def receive(self, data, page):
        if data["sequence"] != self.sequence:
            return
        self.loading = False
        self.offset, self.matched = data["offset"], data["matched"]
        rows = data["rows"]
        self.model.replace(rows)
        status = data["status"].replace("_", " ").capitalize()
        if rows:
            detail = f"{self.offset + 1:,}–{self.offset + len(rows):,} of {self.matched:,} matching"
        else:
            detail = "No matching pages"
        if data["anchor_filtered"] and data["total"]:
            detail += " · Current page outside filter"
        self.status.setText(f"Media: {status} · {detail} · {data['total']:,} source pages")
        self.follow(page)
        self._sync_navigation()

    def interrupted(self, message, *, sequence=None):
        if sequence is not None and sequence != self.sequence:
            return False
        if self.loading:
            self.loading = False
            self.sequence += 1
            self.status.setText(message)
            self.follow(self.current_page)
            self._sync_navigation()
        return True

    def _query(self, offset, anchor=None):
        self.sequence += 1
        self.requested_anchor = anchor
        self.loading = True
        self.status.setText("Loading Media…")
        self._sync_navigation()
        self.queryRequested.emit({"offset": max(0, offset), "anchor": anchor,
                                  "filters": self.filters, "sequence": self.sequence})

    def _sync_navigation(self):
        self.previous.setVisible(self.offset > 0)
        self.next.setVisible(self.offset + MEDIA_BATCH < self.matched)
        self.previous.setEnabled(not self.loading)
        self.next.setEnabled(not self.loading)

    def _apply_filters(self):
        selector = self.selector.text().strip()
        try:
            parse_selector(selector)
        except ValueError as error:
            self.filter_error.setText(str(error))
            self.filter_error.show()
            self.selector.setFocus()
            return
        self.filter_error.hide()
        self.filters = {"stock": self.stock.text().strip(), "tray": self.tray.text().strip(),
                        "selector": selector,
                        "sides": self.sides.currentData(), "unresolved": self.unresolved.isChecked(),
                        "unresolved_tray": self.unresolved_tray.isChecked()}
        active = sum(bool(value) for value in self.filters.values())
        self.filter_toggle.setText(f"Media filters ({active})" if active else "Media filters")
        self.model.replace([])
        self._query(0, self.current_page)
        self.filter_toggle.setChecked(False)

    def _clear_filters(self):
        self.stock.clear()
        self.tray.clear()
        self.selector.clear()
        self.sides.setCurrentIndex(0)
        self.unresolved.setChecked(False)
        self.unresolved_tray.setChecked(False)
        self._apply_filters()

    def _open_page(self, index):
        if index.isValid() and not self.loading:
            self.pageRequested.emit(self.model.rows[index.row()]["page_number"])

    def _show_tray_details(self):
        if self._tray_dialog is not None:
            self._tray_dialog.raise_()
            return
        row = next((row for row in self.model.rows if row["page_number"] == self.current_page), None)
        dialog = self._tray_dialog = TrayDetails(self.current_page, row, self)
        dialog.definitionsRequested.connect(self.definitionsRequested)
        dialog.finished.connect(self._close_tray_details)
        dialog.open()
        dialog.request(0)

    def _close_tray_details(self):
        self._tray_dialog.deleteLater()
        self._tray_dialog = None

    def receive_definitions(self, data):
        if self._tray_dialog is not None:
            self._tray_dialog.receive(data)

    def definitions_failed(self, message):
        if self._tray_dialog is not None:
            self._tray_dialog.failed(message)


class TrayDetails(QDialog):
    definitionsRequested = pyqtSignal(int, int)
    BATCH = 50

    def __init__(self, page, row, parent):
        super().__init__(parent)
        self.setWindowTitle("CALL TRAY details")
        self.resize(660, 460)
        self.page = page
        self.cursor = 0
        self.next_cursor = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"Source page {page:,}"))
        self.evidence = QPlainTextEdit(readOnly=True)
        self.evidence.setAccessibleName("Current page paper source evidence")
        self._show_evidence(row, "Loading current page evidence…")
        layout.addWidget(self.evidence, 1)
        layout.addWidget(QLabel("Paper source definitions in the document and selected FormDefs"))
        self.definitions = QPlainTextEdit(readOnly=True)
        self.definitions.setAccessibleName("Listed paper source definitions")
        layout.addWidget(self.definitions, 2)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.previous = buttons.addButton("Previous", QDialogButtonBox.ButtonRole.ActionRole)
        self.next = buttons.addButton("Next", QDialogButtonBox.ButtonRole.ActionRole)
        self.previous.clicked.connect(lambda: self.request(max(0, self.cursor - self.BATCH)))
        self.next.clicked.connect(lambda: self.request(self.next_cursor))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def request(self, cursor):
        self.cursor = cursor
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self.definitions.setPlainText("Loading paper source definitions…")
        self.definitionsRequested.emit(cursor, self.page)

    def receive(self, data):
        if data["cursor"] != self.cursor or data["page"]["page_number"] != self.page:
            return
        self._show_evidence(data["page"], data["page_evidence"])
        self.next_cursor = data.get("next_cursor")
        descriptions = [f"{selector_label(item['selectors'])}\n{item['evidence']}" for item in data["items"]]
        self.definitions.setPlainText("\n\n".join(descriptions) if descriptions else "No paper source selectors declared.")
        self.previous.setEnabled(self.cursor > 0)
        self.next.setEnabled(self.next_cursor is not None)

    def _show_evidence(self, row, evidence):
        if row:
            evidence = (f"CALL TRAY (AFP)  {row['call_tray']}\nMedium Map  {row['medium_map'] or 'Undetermined'}"
                        f"\nProfile Tray  {row['tray'] or 'Not mapped'}\n\n{evidence}")
        self.evidence.setPlainText(evidence)

    def failed(self, message):
        self.definitions.setPlainText(message)
        self.evidence.setPlainText(message)
        self.previous.setEnabled(self.cursor > 0)
