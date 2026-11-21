"""Independent read-only AFP workspace, using the application's existing Qt theme."""
import re
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QStandardPaths, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableView,
    QTabWidget,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from core.commands import Command

from .artifacts import read_artifact
from .models import Pages, Rows
from .renderer import ImageCache, Preview
from .reports import Export
from .supervisor import Supervisor

STRUCTURE_ONLY = "Structure only · Preview and media preflight unavailable"


def table(model, parent=None):
    view = QTableView(parent)
    view.setModel(model)
    view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
    view.setAlternatingRowColors(True)
    view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    view.horizontalHeader().setStretchLastSection(True)
    return view


class DocumentPane(QWidget):
    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self.pending = []
        self.page_index0 = 0
        self.fields_cursor = self.findings_cursor = 0
        self.fields_next = self.findings_next = None
        self.profile_name = None
        self.operation_errors = {}
        self.report_target = self.profile_request = None
        self.close_requested = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.fidelity = QLabel("AFP preview — not production validated. Source is read-only.")
        self.fidelity.setWordWrap(True)
        layout.addWidget(self.fidelity)
        vertical = QSplitter(Qt.Orientation.Vertical)
        horizontal = QSplitter(Qt.Orientation.Horizontal)
        self.pages_model = Pages(self)
        self.pages = table(self.pages_model)
        self.pages.setMaximumWidth(170)
        self.pages.clicked.connect(lambda index: self.show_page(index.row()))
        horizontal.addWidget(self.pages)
        self.preview = Preview(cache=parent.image_cache)
        self.preview.renderNeeded.connect(lambda: self.show_page(self.page_index0))
        horizontal.addWidget(self.preview)
        self.inspector = QTabWidget()
        self.fields_model = Rows([("Offset", "offset"), ("SF", "name"), ("Length", "length")], self)
        self.fields = table(self.fields_model)
        fields_panel = QWidget()
        fields_layout = QVBoxLayout(fields_panel)
        fields_layout.setContentsMargins(0, 0, 0, 0)
        fields_layout.addWidget(self.fields)
        self.next_fields = QPushButton("Next fields")
        self.next_fields.clicked.connect(self.more_fields)
        fields_layout.addWidget(self.next_fields)
        self.inspector.addTab(fields_panel, "Structure")
        self.media_model = Rows([("Page", "page_number"), ("Media map", "medium_map"),
                                ("Stock", "resolved.stock_name"), ("Status", "status")], self)
        media_panel = QWidget()
        media_layout = QVBoxLayout(media_panel)
        media_layout.setContentsMargins(0, 0, 0, 0)
        self.media_status = QLabel("Media: Not Checked")
        self.media_status.setWordWrap(True)
        media_layout.addWidget(self.media_status)
        media_layout.addWidget(table(self.media_model))
        self.inspector.addTab(media_panel, "Media")
        self.resources_model = Rows([("Kind", "kind"), ("Resource", "name"), ("Finding", "message")], self)
        resources_panel = QWidget()
        resources_layout = QVBoxLayout(resources_panel)
        resources_layout.setContentsMargins(0, 0, 0, 0)
        self.resources_status = QLabel("Resources: Not Checked")
        self.resources_status.setWordWrap(True)
        resources_layout.addWidget(self.resources_status)
        resources_layout.addWidget(table(self.resources_model))
        self.inspector.addTab(resources_panel, "Resources")
        self.preview_findings_model = Rows([("Code", "code"), ("Impact", "impact"), ("Finding", "message")], self)
        self.inspector.addTab(table(self.preview_findings_model), "Preview findings")
        horizontal.addWidget(self.inspector)
        horizontal.setStretchFactor(1, 3)
        horizontal.setStretchFactor(2, 1)
        horizontal.setSizes([130, 760, 320])
        vertical.addWidget(horizontal)
        self.results = QTabWidget()
        self.summary = QLabel("Production summary: Not Checked")
        self.summary.setWordWrap(True)
        self.summary.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.results.addTab(self.summary, "Summary")
        self.findings_model = Rows([("Status", "status"), ("Code", "code"), ("Page", "page"), ("Finding", "message")], self)
        findings_panel = QWidget()
        findings_layout = QVBoxLayout(findings_panel)
        findings_layout.setContentsMargins(0, 0, 0, 0)
        self.findings = table(self.findings_model)
        self.findings.clicked.connect(self._finding_page)
        findings_layout.addWidget(self.findings)
        self.next_findings = QPushButton("Next findings / media pages")
        self.next_findings.clicked.connect(self.more_findings)
        findings_layout.addWidget(self.next_findings)
        self.results.addTab(findings_panel, "Preflight")
        self.search_model = Rows([("Page", "page"), ("Preview text", "text")], self)
        self.search_results = table(self.search_model)
        self.search_results.clicked.connect(lambda index: self.show_page(self.search_model.rows[index.row()]["page"] - 1))
        self.search_panel = QWidget()
        search_layout = QVBoxLayout(self.search_panel)
        self.search_status = QLabel("Preview text search: Not Checked")
        search_layout.addWidget(self.search_status)
        search_layout.addWidget(self.search_results)
        self.results.addTab(self.search_panel, "Search")
        vertical.addWidget(self.results)
        vertical.setStretchFactor(0, 3)
        vertical.setStretchFactor(1, 1)
        vertical.setSizes([500, 170])
        layout.addWidget(vertical, 1)
        self.status = QLabel("Preparing local AFP snapshot…")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        session.result.connect(self._received)
        session.progress.connect(lambda fraction, message: self.status.setText(f"{message} · {fraction:.0%}"))
        session.changed.connect(self._changed)

    def _changed(self):
        if self.session.state == "failed":
            self.status.setText(self.session.error)
            if not self.preview.has_image:
                self.preview.message(self.session.error)
        elif self.session.state == "closing":
            self.pending.clear()
            self.status.setText("Closing AFP document and stopping its worker…")

    def submit(self, operation, payload):
        if self.session.state in {"closing", "closed", "failed"} or self.close_requested:
            return
        if self.session.state == "ready" and not self.pending:
            if operation == "preflight":
                self.findings_cursor = payload.get("cursor", 0)
            self.session.request(operation, payload)
        else:
            self.pending.append((operation, payload))

    def show_page(self, index):
        if not self.session.handle or self.session.handle.get("diagnostic_only"):
            return
        count = self.session.handle.get("page_count")
        if not 0 <= index < count:
            return
        self.page_index0 = index
        self.preview.message(f"Rendering AFP source page {index + 1:,}…")
        self.fields_model.replace([])
        self.pending = [(op, payload) for op, payload in self.pending if op not in {"render", "fields"}]
        self.submit("render", {"page_index0": index, "dpi": 96})
        self.submit("fields", {"page_index0": index, "cursor": 0, "limit": 100})

    def more_fields(self):
        if self.fields_next is not None:
            self.submit("fields", {"cursor": self.fields_next, "limit": 100, "page_index0": self.page_index0})

    def more_findings(self):
        if self.findings_next is not None:
            self.submit("preflight", {"cursor": self.findings_next, "limit": 100})

    def _finding_page(self, index):
        page = self.findings_model.rows[index.row()].get("page")
        if type(page) is int and page > 0:
            self.show_page(page - 1)

    def _received(self, operation, data):
        if self.session.state in {"closing", "closed"}:
            return
        try:
            if operation == "open":
                count = data.get("page_count")
                self.pages_model.set_count(count or data.get("indexed_page_count", 0))
                if data.get("diagnostic_only"):
                    self.preview.message("This AFP layout can be inspected in Structure. Preview and media preflight require explicit document pages.")
                    self.fidelity.setText(STRUCTURE_ONLY)
                    self.pages.setEnabled(False)
                    self.media_status.setText("Media: Not Checked · This AFP layout supports structure inspection only.")
                    self.summary.setText("Production summary: Not Checked · This AFP layout supports structure inspection only.")
                    self.submit("fields", {"limit": 100})
                else:
                    self.show_page(0)
                    self.submit("preflight", {"limit": 100})
                    self.submit("statistics", {})
            elif operation == "render":
                reference = data["artifact"]
                raw = read_artifact(self.session.snapshot.directory, reference, self.session.snapshot.sha256)
                if data["page_index0"] == self.page_index0:
                    self.preview.display(raw, data["width"], data["height"],
                        key=(self.session.snapshot.session_id, data["page_index0"], 96))
                    self.preview_findings_model.replace(data.get("issues", []))
                    self.fidelity.setText(f"AFP preview · {data['preview_status']} · not production validated · Page {data['page_index0'] + 1:,}")
                (self.session.snapshot.directory / reference["path"]).unlink(missing_ok=True)
            elif operation == "fields":
                if data.get("page_index0") in {None, self.page_index0}:
                    self.fields_model.replace(data["items"])
                    self.fields_next = data.get("next_cursor")
                    self.next_fields.setEnabled(self.fields_next is not None)
            elif operation in {"preflight", "profile"}:
                self.profile_name = data.get("profile_name")
                self.findings_model.replace(data["findings"])
                self.media_model.replace(data["pages"])
                self.media_status.setText(f"Media: {data.get('status', 'Not Checked')} · "
                    f"{len(data['pages'])} rows shown / {data.get('page_total', 'Not Available')} source pages · "
                    f"Profile: {self.profile_name or 'Not selected'}")
                total = max(data.get("finding_total") or 0, data.get("page_total") or 0)
                self.findings_cursor = 0 if operation == "profile" else self.findings_cursor
                next_cursor = self.findings_cursor + 100
                self.findings_next = next_cursor if next_cursor < total else None
                self.next_findings.setEnabled(self.findings_next is not None)
            elif operation == "statistics":
                self.resources_model.replace(data.get("missing_resources", []))
                displayed = len(data.get("missing_resources", []))
                total = data.get("missing_resources_count")
                if total is None:
                    self.resources_status.setText("Resource coverage: Not Available")
                else:
                    note = ("Partial list — export the complete report for all findings." if total > displayed
                            else "See the complete report for resource evidence.")
                    self.resources_status.setText(f"Showing {displayed:,} / {total:,} resource findings. " + note)
                names = (("total_pages", "Source pages"), ("estimated_sheets", "Estimated sheets"),
                         ("mailpieces", "Mailpieces"), ("dispatched", "Dispatched"))
                self.summary.setText("\n".join(f"{label}: {data[key]['value'] if data[key]['value'] is not None else 'Unknown'} · {data[key]['basis']}" for key, label in names)
                                     + "\nPreflight: " + data.get("preflight_status", "Not Checked")
                                     + "\nSoftware preflight is not production authorization or printer verification.")
            elif operation == "search":
                self.search_model.replace(data.get("items", []))
                self.search_status.setText(f"Scanned {data.get('scanned_pages', 0):,} / {data.get('total_pages', 0):,} pages · "
                    + ("Complete" if data.get("complete") else "Incomplete") + " · preview text coverage only")
                self.results.setCurrentWidget(self.search_panel)
            elif operation == "error":
                message = data.get("message", "AFP operation failed.")
                failed_operation = data.get("operation", "AFP")
                if data.get("code") != "cancelled":
                    self.operation_errors[failed_operation] = message
                if failed_operation == "render":
                    self.preview.message("Preview unavailable: " + message)
                    self.fidelity.setText("AFP preview unavailable · " + data.get("code", "engine_error"))
                elif failed_operation == "preflight":
                    self.media_status.setText("Media unavailable: " + message)
                self.status.setText(message)
                if data.get("code") == "cancelled":
                    self.pending.clear()
            if operation != "error":
                self.operation_errors.pop(operation, None)
                if operation == "profile":
                    self.operation_errors.pop("preflight", None)
                if self.operation_errors:
                    self.status.setText(" · ".join(("Preview" if key == "render" else key.capitalize()) +
                        " unavailable: " + value for key, value in self.operation_errors.items()))
                elif self.session.handle and self.session.handle.get("diagnostic_only"):
                    self.status.setText(STRUCTURE_ONLY)
                else:
                    self.status.setText("AFP ready · source is read-only")
        except (ValueError, OSError, KeyError):
            message = "AFP response or preview could not be displayed safely."
            self.operation_errors[operation] = message
            if operation == "render":
                self.preview.message("Preview unavailable: " + message)
                self.fidelity.setText("AFP preview unavailable · display_validation_failed")
            elif operation in {"preflight", "profile"}:
                self.media_status.setText("Media unavailable: " + message)
            self.status.setText(message)
        if self.pending and self.session.state == "ready":
            operation, payload = self.pending.pop(0)
            if operation == "preflight":
                self.findings_cursor = payload.get("cursor", 0)
            self.session.request(operation, payload)


class AfpWorkspace(QWidget):
    activityChanged = pyqtSignal()

    def __init__(self, parent=None, *, directory=None):
        super().__init__(parent)
        self.setAccessibleName("AFP Studio workspace")
        self._active = False
        self._access_allowed = True
        self.exports = []
        self.shutting_down = False
        self.image_cache = ImageCache()
        self.profile_directory = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)) / "afp-studio/profiles"
        directory = directory or Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)) / "afp-studio/sessions"
        self.supervisor = Supervisor(directory, self)
        self.supervisor.changed.connect(self.activityChanged)
        self.actions = {}
        self.menu = QMenu("AFP Studio", self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        self.toolbar = QToolBar("AFP Studio", self)
        layout.addWidget(self.toolbar)
        for key, text, shortcut, callback in (
            ("open", "Open AFP…", "Ctrl+O", self.open_dialog),
            ("close", "Close AFP", "Ctrl+W", lambda: self.close_tab(self.tabs.currentIndex())),
            ("previous", "Previous page", "Ctrl+Left", lambda: self.move_page(-1)),
            ("next", "Next page", "Ctrl+Right", lambda: self.move_page(1)),
            ("fit", "Fit page", "Ctrl+9", lambda: self.current.preview.fit_page() if self.current else None),
            ("check", "Check again", "", self.check),
            ("cancel", "Cancel task", "", self.cancel),
            ("profiles", "AFP profiles…", "", self.profiles),
            ("csv", "Export CSV…", "", lambda: self.export_report("csv")),
            ("xlsx", "Export Excel…", "", lambda: self.export_report("xlsx")),
            ("tab_next", "Next AFP tab", "Ctrl+Tab", lambda: self.cycle_tab(1)),
            ("tab_previous", "Previous AFP tab", "Ctrl+Shift+Tab", lambda: self.cycle_tab(-1)),
        ):
            action = QAction(text, self)
            action.setProperty("afpShortcut", shortcut)
            action.triggered.connect(callback)
            self.actions[key] = action
            self.addAction(action)
            self.menu.addAction(action)
            self.toolbar.addAction(action)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search AFP preview text")
        self.search.setAccessibleName("Search AFP preview text")
        self.search.returnPressed.connect(self.search_text)
        self.toolbar.addWidget(self.search)
        self.page_number = QSpinBox()
        self.page_number.setPrefix("Page ")
        self.page_number.setRange(1, 1)
        self.page_number.setAccessibleName("AFP source page")
        self.page_number.valueChanged.connect(lambda value: self.current.show_page(value - 1) if self.current else None)
        self.toolbar.addWidget(self.page_number)
        self.empty = QLabel("AFP Studio\nOpen an AFP document to inspect its pages, structure and preflight findings.\nThis workspace is independent of PDF Workspace and Document Designer.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setWordWrap(True)
        layout.addWidget(self.empty)
        self.tabs = QTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(lambda _: self.sync_actions())
        layout.addWidget(self.tabs, 1)
        self.sync_actions()
        from auth import guard
        if guard.runtime_access is False:
            self.set_access(False)

    @property
    def current(self):
        return self.tabs.currentWidget()

    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open AFP document", "", "AFP documents (*.afp *.AFP);;All files (*)")
        if path:
            dialog = QDialog(self)
            dialog.setWindowTitle("AFP source settings")
            layout = QFormLayout(dialog)
            format_choice, codepage = QComboBox(), QComboBox()
            format_choice.addItems(["standard", "rdw"])
            codepage.addItems(["cp500", "cp037"])
            layout.addRow("Input format", format_choice)
            layout.addRow("Fallback code page", codepage)
            definitions = []
            selected = QLabel("No external FormDefs selected")
            browse = QPushButton("Select FormDefs…")
            def choose():
                paths, _ = QFileDialog.getOpenFileNames(dialog, "Select external FormDefs", "", "AFP resources (*.afp *.fdef);;All files (*)")
                definitions[:] = paths[:16]
                selected.setText(f"{len(definitions)} FormDef(s) selected")
            browse.clicked.connect(choose)
            layout.addRow(selected)
            layout.addRow(browse)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addRow(buttons)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.open_path(path, {"input_format": format_choice.currentText(), "codepage": codepage.currentText(), "form_defs": definitions})
            dialog.deleteLater()

    def open_path(self, path, options=None):
        try:
            session = self.supervisor.open(path, options)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "AFP open", str(error))
            return None
        pane = DocumentPane(session, self)
        self.tabs.addTab(pane, Path(path).name)
        self.tabs.setCurrentWidget(pane)
        session.changed.connect(lambda: self._session_changed(pane))
        session.result.connect(lambda operation, data: self._result(pane, operation, data))
        self.empty.hide()
        self.sync_actions()
        return pane

    def _session_changed(self, pane):
        if pane.session.state == "closed":
            if pane.session.snapshot:
                self.image_cache.clear_session(pane.session.snapshot.session_id)
            index = self.tabs.indexOf(pane)
            if index >= 0:
                self.tabs.removeTab(index)
                pane.deleteLater()
        self.empty.setVisible(self.tabs.count() == 0)
        self.sync_actions()
        self.activityChanged.emit()

    def close_tab(self, index):
        pane = self.tabs.widget(index)
        if pane:
            pane.close_requested = True
            pane.pending.clear()
            tasks = [task for task in self.exports if task.pane is pane]
            for task in tasks:
                task.cancel()
            if not tasks:
                pane.session.close()

    def move_page(self, delta):
        if self.current:
            self.current.show_page(self.current.page_index0 + delta)

    def check(self):
        if self.current:
            self.current.submit("preflight", {"limit": 100})
            self.current.submit("statistics", {})

    def cancel(self):
        if self.current:
            self.current.pending.clear()
            self.current.report_target = None
            self._cancel_profile(self.current)
            self.current.session.cancel()
            for task in self.exports:
                if task.pane is self.current:
                    task.cancel()

    def _cancel_profile(self, pane):
        request, pane.profile_request = pane.profile_request, None
        if request:
            dialog = request.get("dialog")
            if dialog is not None and not sip.isdeleted(dialog):
                dialog.save.setEnabled(True)
                dialog.status.setText("Profile save cancelled; you can retry.")

    def set_access(self, allowed):
        self._access_allowed = bool(allowed)
        if not allowed:
            for index in range(self.tabs.count()):
                pane = self.tabs.widget(index)
                pane.pending.clear()
                pane.report_target = None
                self._cancel_profile(pane)
            for task in self.exports:
                task.cancel()
        self.supervisor.set_access(allowed)
        self.sync_actions()

    def cycle_tab(self, delta):
        if self.tabs.count():
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + delta) % self.tabs.count())

    def profiles(self):
        if not self.current:
            return
        from .profile_ui import ProfileDialog
        dialog = ProfileDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def apply_profile(self, profile, *, save_name=None, overwrite=False, dialog=None):
        pane = self.current
        if pane is None or pane.session.state != "ready" or pane.profile_request is not None:
            raise ValueError("Wait for the current AFP task to finish.")
        if save_name is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,127}", save_name):
            raise ValueError("Use letters, numbers, spaces, underscores or hyphens for the library file name.")
        pane.profile_request = {"name": save_name, "overwrite": overwrite, "dialog": dialog}
        try:
            pane.submit("profile", {"profile": profile, "save": save_name is not None})
        except (ValueError, TypeError):
            self._cancel_profile(pane)
            raise

    def export_report(self, fmt, *, target=None, overwrite=False):
        pane = self.current
        if pane is None or pane.session.state != "ready" or pane.report_target is not None:
            return
        if target is None:
            path, _ = QFileDialog.getSaveFileName(self, "Export AFP report", "AFP report." + fmt,
                "CSV report (*.csv)" if fmt == "csv" else "Excel report (*.xlsx)",
                options=QFileDialog.Option.DontConfirmOverwrite)
            if not path:
                return
            target = Path(path)
            if target.with_suffix("." + fmt).exists():
                if QMessageBox.question(self, "Replace AFP report", "Replace this existing report?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return
                overwrite = True
        target = Path(target).with_suffix("." + fmt)
        if target.exists() and not overwrite:
            raise ValueError("Confirm report replacement explicitly.")
        pane.report_target = {"path": target, "overwrite": overwrite}
        pane.submit("report", {"format": fmt})

    def _start_export(self, pane, reference, target, *, overwrite=False, profile_request=None):
        task = Export(pane, reference, target, self.supervisor.outputs, overwrite=overwrite, parent=self)
        task.profile_request = profile_request
        self.exports.append(task)
        task.signals.done.connect(self._export_finished)
        self.supervisor.pool.start(task)
        pane.status.setText("Publishing AFP report…")
        self.activityChanged.emit()

    def _export_finished(self, task, error):
        pane = task.pane
        if task in self.exports:
            self.exports.remove(task)
        pane.status.setText(error or "AFP report / profile saved: " + task.target.name)
        request = task.profile_request
        if request:
            dialog = request.get("dialog")
            if dialog is not None and not sip.isdeleted(dialog):
                dialog.status.setText(error or "AFP profile saved and applied.")
                dialog.save.setEnabled(True)
                if not error:
                    dialog.accept()
        task.signals.deleteLater()
        remaining = any(other.pane is pane for other in self.exports)
        if (pane.close_requested or self.shutting_down) and not remaining:
            pane.session.close()
        self.sync_actions()
        self.activityChanged.emit()

    def _result(self, pane, operation, data):
        if pane.close_requested:
            return
        if operation == "report" and pane.report_target is not None:
            target, pane.report_target = pane.report_target, None
            self._start_export(pane, data["artifact"], target["path"], overwrite=target["overwrite"])
        elif operation == "profile" and pane.profile_request is not None:
            request, pane.profile_request = pane.profile_request, None
            if request["name"] is not None:
                self._start_export(pane, data["profile_artifact"], self.profile_directory / (request["name"] + ".json"),
                    overwrite=request["overwrite"], profile_request=request)
            pane.submit("statistics", {})
        elif operation == "error":
            pane.report_target = None
            request, pane.profile_request = pane.profile_request, None
            if request:
                dialog = request.get("dialog")
                if dialog is not None and not sip.isdeleted(dialog):
                    dialog.save.setEnabled(True)
                    dialog.status.setText(data.get("message", "Profile was not saved."))

    def search_text(self):
        if self.current and self.search.text().strip():
            self.current.submit("search", {"query": self.search.text().strip()})

    def set_active(self, active):
        self._active = bool(active)
        self.sync_actions()

    def sync_actions(self):
        pane = self.current
        ready = pane is not None and pane.session.state == "ready" and not pane.close_requested
        handle = pane.session.handle if pane and pane.session.handle else {}
        count = handle.get("page_count")
        diagnostic = handle.get("diagnostic_only")
        self.page_number.blockSignals(True)
        self.page_number.setRange(1, count or 1)
        self.page_number.setValue(pane.page_index0 + 1 if pane else 1)
        self.page_number.blockSignals(False)
        self.page_number.setEnabled(self._active and bool(count))
        for key, action in self.actions.items():
            action.setShortcut(QKeySequence(str(action.property("afpShortcut"))) if self._active else QKeySequence())
            enabled = key == "open" or (pane is not None if key in {"close", "cancel"} else ready)
            if diagnostic and key in {"previous", "next", "fit", "check", "csv", "xlsx", "profiles"}:
                enabled = False
            action.setEnabled(self._active and self._access_allowed and not self.shutting_down and enabled)
        self.search.setEnabled(self._active and self._access_allowed and ready and not diagnostic)

    def commands(self):
        return [Command("afp." + key, action.text(), action.shortcut().toString(), "AFP Studio", action.trigger, action.isEnabled)
                for key, action in self.actions.items()]

    def is_busy(self):
        return bool(self.exports) or any(session.state in {"preparing", "queued", "busy", "closing"} for session in self.supervisor.sessions)

    def confirm_exit(self):
        if not self.is_busy():
            return True
        return QMessageBox.question(self, "Close AFP Studio", "AFP tasks are running. Cancel them and exit?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def shutdown(self):
        self.shutting_down = self.supervisor.closing = True
        for index in range(self.tabs.count()):
            self.close_tab(index)
        return not self.supervisor.sessions and not self.exports
