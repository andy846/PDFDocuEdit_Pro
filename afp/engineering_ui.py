"""Resource inspection, group planning and review inside AFP Studio."""
import re
from pathlib import Path

from PyQt6.QtCore import QStandardPaths, Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .contracts import DOCUMENT_EDITS, ENGINEERING_OPERATIONS, PAIRED_EDITS, RESOURCE_EDITS
from .models import Rows
from .snapshot import is_network_source


def group_numbers(expression):
    if not re.fullmatch(r"\s*[0-9]{1,5}(?:\s*-\s*[0-9]{1,5})?(?:\s*,\s*[0-9]{1,5}(?:\s*-\s*[0-9]{1,5})?)*\s*", expression):
        raise ValueError("Enter group numbers or ranges in output order, for example 5, 1–3.")
    numbers = []
    for item in expression.split(","):
        start, separator, stop = item.partition("-")
        start, stop = int(start), int(stop) if separator else int(start)
        if not 1 <= start <= stop <= 50_000 or len(numbers) + stop - start + 1 > 50_000:
            raise ValueError("Use group numbers from 1 to 50,000 in ascending ranges.")
        numbers.extend(range(start, stop + 1))
    if len(numbers) != len(set(numbers)):
        raise ValueError("Each group can be included once.")
    return numbers


class EngineeringDialog(QDialog):
    def __init__(self, pane, table_factory, start_delivery, parent):
        super().__init__(parent)
        self.pane, self.start_delivery = pane, start_delivery
        self.waiting, self.task, self.target, self.approved = None, None, None, None
        self.sequence = 0
        self.cursors = [0, 0]
        self.next_cursors = [None, None]
        self.queries = ["", ""]
        self.requested_page = None
        self.setWindowTitle("AFP Engineering")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.resize(930, 600)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(pane.session.source.name, textFormat=Qt.TextFormat.PlainText))
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.resource_rows = Rows([("Role", "role"), ("Type", "kind"), ("Resource", "name"), ("Source", "origin"),
                                  ("Status", "status"), ("Page", "declared_on_page"),
                                  ("Source byte", "offset"), ("Bytes", "bytes"), ("Definition bytes", "definitions")])
        resource_tab = QWidget()
        resource_layout = QVBoxLayout(resource_tab)
        resource_search = QHBoxLayout()
        self.resource_filter = QLineEdit()
        self.resource_filter.setAccessibleName("Filter resources")
        self.resource_filter.setPlaceholderText("Name, type or status")
        self.resource_filter.setMaxLength(256)
        self.resource_filter.returnPressed.connect(self._filter_resources)
        resource_search.addWidget(self.resource_filter)
        self.find_resources = QPushButton("Find Resources")
        self.find_resources.clicked.connect(self._filter_resources)
        resource_search.addWidget(self.find_resources)
        resource_layout.addLayout(resource_search)
        self.resource_table = table_factory(self.resource_rows)
        self.resource_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        resource_layout.addWidget(self.resource_table, 1)
        self.replace_map = QPushButton("Replace selected resource…")
        self.replace_map.clicked.connect(self._replace_selected)
        self.resource_table.selectionModel().selectionChanged.connect(self._sync)
        resource_layout.addWidget(self.replace_map, alignment=Qt.AlignmentFlag.AlignLeft)
        self.tabs.addTab(resource_tab, "Resource Manager")

        group_tab = QWidget()
        groups_layout = QVBoxLayout(group_tab)
        self.operation = QComboBox()
        self.operation.setAccessibleName("AFP engineering operation")
        self.operation.addItem("Organize Page Groups", "groups")
        self.operation.addItem("Extract Complete Documents", "documents")
        self.operation.addItem("Byte-identical Copy", "copy")
        self.operation.addItem("Merge AFP Files · Append All Groups", "merge")
        self.operation.addItem("Merge AFP Files · Complete Documents (Simplex)", "merge_documents")
        self.operation.addItem("Merge Documents · Rename Conflicting Medium Maps (Simplex)", "merge_rename")
        self.operation.addItem("Replace Medium Map · CALL TRAY", "replace")
        self.operation.addItem("Replace Overlay · Positioned Text", "replace_overlay")
        self.operation.addItem("Replace Page Segment · Positioned Text", "replace_segment")
        self.operation.addItem("Replace TrueType · Check Glyph Metrics", "replace_font")
        self.operation.currentIndexChanged.connect(self._change_kind)
        groups_layout.addWidget(self.operation)
        self.other_source = QWidget()
        sources = QHBoxLayout(self.other_source)
        sources.setContentsMargins(0, 0, 0, 0)
        sources.addWidget(QLabel("Second AFP"))
        self.peer = QComboBox()
        self.peer.setAccessibleName("Second AFP from open tabs")
        self.peer.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.peer.currentIndexChanged.connect(self._invalidate)
        sources.addWidget(self.peer, 1)
        self.map_label = QLabel("Medium Map")
        self.medium_map = QLineEdit()
        self.medium_map.setAccessibleName("Exact Medium Map name")
        # Reject overly long pasted names instead of silently selecting an eight-character prefix.
        self.medium_map.setMaxLength(256)
        self.medium_map.setPlaceholderText("Select a group or type name")
        self.medium_map.textChanged.connect(self._invalidate)
        sources.addWidget(self.map_label)
        sources.addWidget(self.medium_map, 1)
        groups_layout.addWidget(self.other_source)
        self.lookup_bar = QWidget()
        lookup = QHBoxLayout(self.lookup_bar)
        lookup.setContentsMargins(0, 0, 0, 0)
        lookup.addWidget(QLabel("TLE name or value"))
        self.tle = QLineEdit()
        self.tle.setMaxLength(256)
        lookup.addWidget(self.tle, 1)
        self.filter = QPushButton("Find Groups")
        self.filter.clicked.connect(self._filter)
        self.tle.returnPressed.connect(self._filter)
        lookup.addWidget(self.filter)
        groups_layout.addWidget(self.lookup_bar)
        self.group_rows = Rows([("Group", "number"), ("Name", "name"), ("Document", "document"),
                                ("First page", "first"), ("Last page", "last"), ("Medium Map", "medium_map"),
                                ("CALL TRAY", "selectors"), ("Sides", "sides"), ("Source byte", "offset"),
                                ("Copies", "copies"), ("Copy ranges → tray", "copy_trays")])
        self.groups = table_factory(self.group_rows)
        self.groups.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.groups.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.groups.selectionModel().selectionChanged.connect(self._pick_map)
        groups_layout.addWidget(self.groups, 1)
        self.add_groups = QPushButton("Add selected")
        self.add_groups.clicked.connect(self._add_selected)
        groups_layout.addWidget(self.add_groups, alignment=Qt.AlignmentFlag.AlignLeft)
        self.selection_label = QLabel("Groups in output order")
        groups_layout.addWidget(self.selection_label)
        self.selection = QLineEdit()
        self.selection.setMaxLength(350_000)
        self.selection.setPlaceholderText("Example 5, 1-3")
        self.selection.textChanged.connect(self._invalidate)
        groups_layout.addWidget(self.selection)
        self.tabs.addTab(group_tab, "Organizer")
        self.tabs.currentChanged.connect(lambda index: self._load(0))

        self.status = QLabel(textFormat=Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        controls = QHBoxLayout()
        self.previous = QPushButton("Previous")
        self.previous.clicked.connect(lambda: self._load(max(0, self.cursors[self.tabs.currentIndex()] - 100)))
        self.next = QPushButton("Next")
        self.next.clicked.connect(lambda: self._load(self.next_cursors[self.tabs.currentIndex()]))
        controls.addWidget(self.previous)
        controls.addWidget(self.next)
        controls.addStretch()
        self.review = QPushButton("Review output")
        self.review.clicked.connect(self._review)
        self.export = QPushButton("Save AFP bundle…")
        self.export.clicked.connect(self._export)
        self.close_button = QPushButton("Close")
        self.close_button.clicked.connect(self.reject)
        for button in (self.review, self.export, self.close_button):
            button.setAutoDefault(False)
            controls.addWidget(button)
        layout.addLayout(controls)

    def open_tab(self, index):
        if not self.isVisible() and not self.waiting and not self.task:
            self._refresh_peers()
        self.show()
        self.raise_()
        self.activateWindow()
        if self.tabs.currentIndex() != index:
            self.tabs.setCurrentIndex(index)
        elif not self.waiting:
            self._load(0)

    def _can_request(self):
        session = self.pane.session
        return (self.waiting is None and self.task is None and not self.pane.close_requested
                and session.supervisor.access_allowed and session.state in {"ready", "queued", "busy"})

    def _refresh_peers(self):
        own = self.pane.session
        self.peer.clear()
        self.peer.addItem("Open another compatible AFP tab first", None)
        for session in own.supervisor.sessions:
            if (session is own or session.snapshot is None or not session.handle
                    or session.state not in {"ready", "queued", "busy"} or session.handle.get("diagnostic_only")
                    or session.snapshot.form_defs or session.options.get("input_format") not in {"standard", "auto"}
                    or session.options.get("codepage") != own.options.get("codepage")):
                continue
            self.peer.addItem(f"{session.source.name} · {session.snapshot.sha256[:12]}", session.snapshot)
            self.peer.setItemData(self.peer.count()-1, str(session.source), Qt.ItemDataRole.ToolTipRole)
        if self.peer.count() > 1:
            self.peer.setItemText(0, "Choose an open AFP tab…")

    def peer_snapshot(self):
        return self.peer.currentData() if self.operation.currentData() in PAIRED_EDITS else None

    def _pick_map(self, selected):
        if (selected.isEmpty() or self.tabs.currentIndex() != 1 or self.operation.currentData() != "replace"
                or not self._can_request()):
            return
        rows = self.groups.selectionModel().selectedRows()
        if len(rows) == 1:
            name = self.group_rows.rows[rows[0].row()].get("medium_map")
            if name:
                self.medium_map.setText(name)

    def _selected_resource(self):
        rows = self.resource_table.selectionModel().selectedRows()
        if len(rows) == 1 and rows[0].row() < len(self.resource_rows.rows):
            item = self.resource_rows.rows[rows[0].row()]
            if item["role"] == "Definition" and item.get("name"):
                for kind, label in RESOURCE_EDITS.items():
                    if item["kind"] == label.lower():
                        return kind, item["name"]
        return None

    def _replace_selected(self):
        selected = self._selected_resource()
        if selected and self._can_request():
            kind, name = selected
            self.operation.setCurrentIndex(self.operation.findData(kind))
            self.medium_map.setText(name)
            self.tabs.setCurrentIndex(1)

    def _sync(self):
        tab = self.tabs.currentIndex()
        kind = self.operation.currentData()
        available = self._can_request()
        self.tabs.tabBar().setEnabled(available)
        self.operation.setEnabled(available)
        paired = kind in PAIRED_EDITS
        self.other_source.setVisible(paired)
        self.other_source.setEnabled(available)
        self.map_label.setVisible(kind in RESOURCE_EDITS)
        self.medium_map.setVisible(kind in RESOURCE_EDITS)
        self.replace_map.setEnabled(available and bool(self._selected_resource()))
        self.lookup_bar.setVisible(kind == "groups")
        for widget in (self.selection, self.selection_label, self.add_groups):
            widget.setVisible(kind in {"groups", "documents"})
        self.resource_filter.setEnabled(available)
        self.find_resources.setEnabled(available)
        self.filter.setEnabled(available and kind == "groups")
        self.tle.setEnabled(available and kind == "groups")
        self.previous.setEnabled(available and self.cursors[tab] > 0)
        self.next.setEnabled(available and self.next_cursors[tab] is not None)
        self.add_groups.setEnabled(available and kind != "copy")
        self.selection.setEnabled(available and kind != "copy")
        named = kind not in RESOURCE_EDITS or self.medium_map.text().strip()
        ready = bool(self.peer_snapshot() and named) if paired else (
            kind == "copy" or bool(self.selection.text().strip()))
        self.review.setEnabled(available and tab == 1 and ready)
        self.export.setEnabled(available and tab == 1 and self.approved is not None)
        self.close_button.setText("Cancel" if self.waiting or self.task else "Close")

    def _request(self, operation, payload, message):
        if not self._can_request():
            return
        self.waiting = operation
        self.sequence += 1
        self.status.setText(message)
        self._sync()
        try:
            self.pane.submit(operation, {**payload, "sequence": self.sequence})
        except (OSError, ValueError) as error:
            self.interrupt(str(error))

    def _load(self, cursor, query=None):
        if cursor is None or not self._can_request():
            return
        tab = self.tabs.currentIndex()
        self.approved = None
        query = self.queries[tab] if query is None else query
        self.requested_page = (tab, cursor, query)
        self._request("engineering_groups" if tab else "resource_inventory",
                      {"cursor": cursor, "tle" if tab else "resource": query,
                       "kind": self.operation.currentData()}, "Reading AFP structure…")

    def _filter(self):
        self._load(0, self.tle.text())

    def _filter_resources(self):
        self._load(0, self.resource_filter.text())

    def _change_kind(self):
        self.selection.clear()
        self._invalidate()
        kind = self.operation.currentData()
        self.selection_label.setText("Groups in output order" if kind == "groups" else "Documents in source order")
        self.group_rows.columns[0] = ("Item" if kind in DOCUMENT_EDITS else "Group", "number")
        self.medium_map.clear()
        label = RESOURCE_EDITS.get(kind, "Resource")
        self.map_label.setText(label)
        self.medium_map.setAccessibleName(f"Exact {label} name")
        self.medium_map.setPlaceholderText("Select a group or type name" if kind == "replace" else "Exact name")
        for column in (5, 6, 7, 9, 10):
            self.groups.setColumnHidden(column, kind in DOCUMENT_EDITS)
        self.group_rows.replace([])
        self.groups.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection if kind == "replace"
                                     else QAbstractItemView.SelectionMode.ExtendedSelection)
        self.cursors[1] = 0
        self.next_cursors[1] = None
        self.tle.clear()
        self.queries[1] = ""
        if self.tabs.currentIndex() == 1:
            self._load(0)

    def _add_selected(self):
        selected = sorted(self.groups.selectionModel().selectedRows(), key=lambda index: index.row())
        if selected:
            entries = self.group_rows.rows
            suffix = ", ".join(str(entries[index.row()]["number"]) for index in selected)
            prefix = self.selection.text().strip()
            self.selection.end(False)
            self.selection.insert(f", {suffix}" if prefix else suffix)

    def _invalidate(self):
        self.approved = None
        self.status.setText("Review the current selection before saving.")
        self._sync()

    def _review(self):
        try:
            options = self._options()
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.approved = None
        self._request("engineering_plan", options, "Checking the selected AFP structure…")

    def _options(self):
        kind = self.operation.currentData()
        if kind in PAIRED_EDITS:
            peer = self.peer_snapshot()
            if kind in RESOURCE_EDITS and not 1 <= len(self.medium_map.text().strip()) <= 8:
                raise ValueError(f"Choose a {RESOURCE_EDITS[kind]} name of up to eight characters.")
            if not peer or not any(session.snapshot is peer and session.state in {"ready", "busy", "queued"}
                                   for session in self.pane.session.supervisor.sessions):
                raise ValueError("Reopen the second AFP tab and review again.")
            return {"kind": kind, "peer": peer.engineering_reference(), "groups": [],
                    ("medium_map" if kind == "replace" else "resource_name"):
                        self.medium_map.text().strip() if kind in RESOURCE_EDITS else None}
        return {"kind": kind, "groups": [] if kind == "copy" else group_numbers(self.selection.text().replace("–", "-"))}

    def _export(self):
        approval = self.approved
        source = self.pane.session.source
        folder_parent = source.parent
        if is_network_source(source):
            for location in (QStandardPaths.StandardLocation.DocumentsLocation,
                             QStandardPaths.StandardLocation.HomeLocation):
                candidate = Path(QStandardPaths.writableLocation(location))
                if candidate.is_absolute() and not is_network_source(candidate):
                    folder_parent = candidate
                    break
            else:
                folder_parent = Path.cwd()
        folder = QFileDialog.getSaveFileName(
            self, "Name the new AFP output folder",
            str(folder_parent / (source.stem + " - AFP Engineering")),
            options=QFileDialog.Option.DontConfirmOverwrite,
        )[0]
        if folder and approval is not None and self.approved == approval and self._can_request():
            self.target = Path(folder)
            try:
                options = self._options()
            except ValueError as exc:
                self.interrupt(str(exc))
                return
            self._request("engineering_export", {**options, "plan_sha256": approval},
                          "Verifying the derived AFP…")

    def receive(self, operation, data):
        if ((data.get("operation") if operation == "error" else operation) != self.waiting
                or data.get("engineering_sequence") != self.sequence):
            return False
        self.waiting = None
        requested = self.requested_page
        self.requested_page = None
        if requested is not None:
            tab, cursor, query = requested
            if operation != "error":
                self.cursors[tab], self.queries[tab] = cursor, query
            else:
                field = self.tle if tab else self.resource_filter
                field.setText(self.queries[tab])
        if operation == "error":
            self.approved = None
            self.status.setText(data.get("message", "AFP engineering operation failed."))
        elif operation == "resource_inventory":
            forms = self.pane.session.options["form_defs"]
            rows = [{**item, "definitions": ", ".join(map(str, item.get("definition_offsets", []))),
                     "status": item.get("status") or item.get("code"),
                     "origin": forms[item["source"] - 1].name if item.get("source") else "Source AFP"}
                    for item in data["items"]]
            self.resource_rows.replace(rows)
            self.next_cursors[0] = data["next_cursor"]
            self.status.setText(f"{data['total']:,} resource records · Partial dependency coverage")
        elif operation == "engineering_groups":
            self.group_rows.replace(data["items"])
            self.next_cursors[1] = data["next_cursor"]
            noun = "documents" if self.operation.currentData() in DOCUMENT_EDITS else "groups"
            status = f"{data['total']:,} {noun}" + ("" if data["complete"] else " · Partial index")
            if data.get("unverified_tags"):
                status += f" · {data['unverified_tags']:,} TLE fields could not be verified"
            detail = (data["reason"] or data["mode"]) if noun == "groups" else ""
            self.status.setText(f"{status} · {detail}" if detail else status)
        elif operation == "engineering_plan":
            self.approved = data["plan_sha256"]
            preview = data["preview"][:8]
            order = ", ".join(str(group["number"]) for group in preview)
            more = "…" if data["groups"] > len(preview) else ""
            noun = "documents" if data["mode"] in DOCUMENT_EDITS else "groups"
            detail = data.get("detail") or f"Output order {order}{more}"
            if data["mode"] == "mixed":
                detail = "Output order " + " → ".join(
                    f"{row['number']} ({row['medium_map']}, {row['sides']})" for row in preview) + more
            if not data.get("detail") and any(row.get("copies", 1) > 1 for row in preview):
                detail += " · Copies " + ", ".join(f"#{row['number']} × {row['copies']}" for row in preview) + more
            if peer := self.peer_snapshot():
                detail += f" · Second AFP {peer.original_path.name} [{peer.sha256[:12]}]"
            self.status.setText(f"{detail} · {data['groups']:,} {noun} · "
                                f"{data['pages']:,} pages · Internal engineering output")
        elif operation == "engineering_export":
            self.task = self.start_delivery(self.pane, data, self.target, self)
            self.status.setText("Publishing the verified AFP bundle…")
        self._sync()
        return True

    def interrupt(self, message):
        self.waiting = None
        self.requested_page = None
        self.approved = None
        if self.task:
            self.task.cancel()
        self.status.setText(message)
        self._sync()

    def delivery_finished(self, task, error):
        self.task = None
        if error:
            self.approved = None
        self.status.setText(error or f"Saved {task.target}")
        self._sync()

    def reject(self):
        if self.task:
            self.task.cancel()
        if self.waiting:
            session = self.pane.session
            self.pane.pending = [(op, payload) for op, payload in self.pane.pending if op not in ENGINEERING_OPERATIONS]
            request = session._request or session._queued
            if (request and request["operation"] == self.waiting
                    and request["payload"].get("sequence") == self.sequence):
                session.cancel()
        self.interrupt("AFP engineering operation cancelled.")
        super().reject()
