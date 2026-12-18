"""Independent read-only AFP workspace, using the application's existing Qt theme."""
import copy
import re
from math import isfinite
from pathlib import Path

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QLocale, QSignalBlocker, QStandardPaths, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QKeySequence
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTabBar,
    QTableView,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.commands import Command
from styles.tokens import D, S
from ui.bottom_bar import BottomBar
from ui.motion import MotionIconButton
from ui.shortcut_bindings import CommandAction

from .artifacts import discard_export_artifact, discard_render_artifact, read_artifact
from .capture_ui import RegionCapture
from .commands import AFP_COMMANDS, shortcut_values
from .contracts import ENGINEERING_OPERATIONS, SEARCH_OPERATIONS
from .direct_print import DirectPrint
from .media_ui import MediaPanel
from .models import Pages, Rows
from .navigation_ui import Navigation
from .renderer import ZOOM_STEP, ImageCache
from .renderer_quality import PREVIEW_DPI, preview_dpi
from .reports import Export
from .search_ui import SearchPanel
from .sheet_ui import SheetCanvas
from .snapshot import capture_signatures, source_path
from .status_ui import DocumentActivity, Fidelity, PageContext
from .supervisor import Supervisor
from .welcome import AfpWelcome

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
    pageChanged = pyqtSignal()
    panelsChanged = pyqtSignal()
    statusChanged = pyqtSignal()

    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.setObjectName("afpDocument")
        self.session = session
        self.pending = []
        self.engineering_dialog = None
        self.page_index0 = 0
        self.fields_cursor = self.findings_cursor = 0
        self.fields_next = self.findings_next = None
        self.rechecking = False
        self.source_changed = False
        self.profile_name = None
        self.operation_errors = {}
        self.report_target = self.profile_request = None
        self.close_requested = False
        self.tab_close_button = None
        self._page_context_sequence = 0
        self._page_context_loading = False
        self._resource_sequence = 0
        self._resource_loading = False
        self._resource_cursor = 0
        self._resource_next = None
        self._sheet_render_attempt = None
        self._sheet_render_pending = None
        self._inspector_preference = None
        self._results_height = 0
        self._preview_sequence = 0
        self._preview_attempt = None
        self._preview_pending_dpi = None
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(150)
        self._preview_timer.timeout.connect(self._refine_preview)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        header = QWidget()
        header.setObjectName("afpPreviewInfo")
        header.setFixedHeight(36)
        row = QHBoxLayout(header)
        row.setContentsMargins(S.MD, 0, S.SM, 0)
        row.setSpacing(S.SM)
        self.fidelity = Fidelity()
        row.addWidget(self.fidelity)
        self._context_divider = QFrame()
        self._context_divider.setObjectName("statusSeparator")
        self._context_divider.setFrameShape(QFrame.Shape.VLine)
        self._context_divider.setFixedHeight(22)
        self._context_divider.hide()
        row.addWidget(self._context_divider)
        self.page_context = PageContext()
        row.addWidget(self.page_context, 1)
        self.page_context_media = QToolButton()
        self.page_context_media.setText("CALL TRAY")
        self.page_context_media.setAccessibleName("CALL TRAY details")
        self.page_context_media.hide()
        self.page_context_media.clicked.connect(self._open_context_media)
        row.addWidget(self.page_context_media)
        self.preview_findings_button = QToolButton()
        self.preview_findings_button.setText("Findings")
        self.preview_findings_button.setToolTip("Preview findings")
        self.preview_findings_button.hide()
        self.preview_findings_button.clicked.connect(self.show_preview_findings)
        row.addWidget(self.preview_findings_button)
        layout.addWidget(header)
        vertical = self._vertical = QSplitter(Qt.Orientation.Vertical)
        vertical.setChildrenCollapsible(False)
        horizontal = QSplitter(Qt.Orientation.Horizontal)
        horizontal.setChildrenCollapsible(False)
        self.pages_model = Pages(self)
        self.pages = table(self.pages_model)
        self.pages.setAccessibleName("AFP pages")
        self.pages.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.pages.horizontalHeader().hide()
        self.pages.verticalHeader().setMinimumSectionSize(24)
        self.pages.verticalHeader().setDefaultSectionSize(30)
        self.pages.verticalHeader().hide()
        self.pages.setMaximumWidth(170)
        self.pages.clicked.connect(lambda index: self.show_page(index.row()))
        self.pages.activated.connect(lambda index: self.show_page(index.row()) if index.row() != self.page_index0 else None)
        self.navigation = Navigation(self.pages, self)
        self.navigation.mode.setEnabled(False)
        self.navigation.requested.connect(self._request_navigation)
        self.navigation.pageRequested.connect(self._show_source_page)
        horizontal.addWidget(self.navigation)
        self.sheet = SheetCanvas(parent.image_cache)
        self.preview = self.sheet.primary
        self.capture = RegionCapture(self)
        self.capture_view = self.preview
        capture_row = QHBoxLayout()
        self.capture_status = QLabel()
        self.capture_status.setTextFormat(Qt.TextFormat.PlainText)
        self.capture_status.setWordWrap(True)
        self.capture_status.hide()
        capture_row.addWidget(self.capture_status, 1)
        self.copy_image = QPushButton("Copy 300 DPI PNG")
        self.copy_coordinates = QPushButton("Copy coordinates")
        for button in (self.copy_image, self.copy_coordinates):
            button.hide()
            capture_row.addWidget(button)
        layout.addLayout(capture_row)
        self.copy_image.clicked.connect(lambda: self.capture.copy())
        self.copy_coordinates.clicked.connect(lambda: self.capture.copy(coordinates=True))
        self.capture.changed.connect(self._sync_capture)
        self.capture.status.connect(self._capture_message)
        self.capture.requested.connect(lambda payload: self.submit("capture_preview", payload))
        for view in (self.preview, self.sheet.companion):
            view.regionChanged.connect(self.capture.selection_changed)
        self.preview.renderNeeded.connect(lambda: self.show_page(self.page_index0))
        self.preview.qualityChanged.connect(self._preview_timer.start)
        self._sheet_timer = QTimer(self)
        self._sheet_timer.setSingleShot(True)
        self._sheet_timer.setInterval(150)
        self._sheet_timer.timeout.connect(self._refine_sheet)
        self.sheet.companion.qualityChanged.connect(self._sheet_timer.start)
        self.sheet.companion.renderNeeded.connect(self._restore_sheet_side)
        self.sheet.modeChanged.connect(self._request_sheet)
        horizontal.addWidget(self.sheet)
        self.inspector = QTabWidget()
        self.inspector.setObjectName("annotationTabs")
        self.inspector.setAccessibleName("AFP inspector")
        self.inspector.tabBar().setUsesScrollButtons(True)
        self.inspector.setMinimumWidth(210)
        self.fields_model = Rows([("Offset", "offset"), ("SF", "name"), ("Length", "length")], self)
        self.fields = table(self.fields_model)
        self.fields.verticalHeader().hide()
        self.fields.horizontalHeader().setStretchLastSection(False)
        self.fields.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        fields_panel = QWidget()
        fields_layout = QVBoxLayout(fields_panel)
        fields_layout.setContentsMargins(0, 0, 0, 0)
        fields_layout.addWidget(self.fields)
        self.next_fields = QPushButton("More fields")
        self.next_fields.hide()
        self.next_fields.clicked.connect(self.more_fields)
        fields_layout.addWidget(self.next_fields)
        self.inspector.addTab(fields_panel, "Structure")
        self.media = MediaPanel(table)
        self.media_model, self.media_status = self.media.model, self.media.status
        self.media.queryRequested.connect(self._request_media)
        self.media.definitionsRequested.connect(self._request_media_definitions)
        self.media.pageRequested.connect(lambda page: self.show_page(page - 1) if page - 1 != self.page_index0 else None)
        self.inspector.addTab(self.media, "Media")
        self.inspector.currentChanged.connect(lambda _: self._follow_media())
        self.resources_model = Rows([("Kind", "kind"), ("Resource", "name"), ("Declared on page", "page"),
                                     ("Evidence", "evidence_text"), ("Source byte", "offset"), ("Finding", "message")], self)
        resources_panel = QWidget()
        resources_layout = QVBoxLayout(resources_panel)
        resources_layout.setContentsMargins(0, 0, 0, 0)
        self.resources_status = QLabel("Resources: Not Checked")
        self.resources_status.setWordWrap(True)
        resources_layout.addWidget(self.resources_status)
        self.resources_panel = resources_panel
        self.resources_scope = QComboBox()
        self.resources_scope.addItems(("Entire document", "Current page and unscoped findings"))
        self.resources_scope.currentIndexChanged.connect(lambda: self._request_resources())
        resources_layout.addWidget(self.resources_scope)
        resources = table(self.resources_model)
        resources.activated.connect(lambda index: self._jump_finding(self.resources_model, index))
        resources_layout.addWidget(resources, 1)
        resource_navigation = QHBoxLayout()
        self.resource_previous = QPushButton("Previous")
        self.resource_next = QPushButton("Next")
        self.resource_previous.clicked.connect(lambda: self._request_resources(max(0, self._resource_cursor - 100)))
        self.resource_next.clicked.connect(lambda: self._request_resources(self._resource_next) if self._resource_next is not None else None)
        for button in (self.resource_previous, self.resource_next):
            button.hide()
            resource_navigation.addWidget(button)
        resources_layout.addLayout(resource_navigation)
        self.inspector.addTab(resources_panel, "Resources")
        self.inspector.currentChanged.connect(lambda _: self._request_resources())
        self.preview_findings_model = Rows([("Code", "code"), ("Impact", "impact"),
                                            ("Source byte", "offset"), ("Finding", "message")], self)
        self.preview_findings = table(self.preview_findings_model)
        self.preview_findings.activated.connect(lambda _: self._open_preview_resources())
        preview_findings_tab = self.inspector.addTab(self.preview_findings, "Findings")
        self.inspector.setTabToolTip(preview_findings_tab, "Preview findings")
        horizontal.addWidget(self.inspector)
        horizontal.setStretchFactor(1, 1)
        horizontal.setSizes([125, 700, 315])
        vertical.addWidget(horizontal)
        self.results = QTabWidget()
        self.results.setAccessibleName("AFP results")
        self.results.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        self.results.setMinimumHeight(160)
        self.summary = QLabel("Production summary: Not Checked")
        self.summary.setWordWrap(True)
        self.summary.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.summary.setContentsMargins(S.SM, S.SM, S.SM, S.SM)
        summary_scroll = QScrollArea()
        summary_scroll.setWidgetResizable(True)
        summary_scroll.setFrameShape(QFrame.Shape.NoFrame)
        summary_scroll.setWidget(self.summary)
        self.results.addTab(summary_scroll, "Summary")
        self.findings_model = Rows([("Status", "status"), ("Code", "code"), ("Page", "page"), ("Finding", "message")], self)
        findings_panel = QWidget()
        findings_layout = QVBoxLayout(findings_panel)
        findings_layout.setContentsMargins(0, 0, 0, 0)
        self.check_context = QLabel()
        self.check_context.setTextFormat(Qt.TextFormat.PlainText)
        self.check_context.setWordWrap(True)
        self.check_status = QLabel("Preflight: Not Checked")
        self.check_status.setWordWrap(True)
        findings_layout.addWidget(self.check_context)
        self.findings = table(self.findings_model)
        self.findings.clicked.connect(self._finding_page)
        self.findings.activated.connect(self._finding_page)
        finding_navigation = QHBoxLayout()
        finding_navigation.addWidget(self.check_status, 1)
        self.previous_findings = QPushButton("Previous findings")
        self.previous_findings.hide()
        self.previous_findings.clicked.connect(lambda: self.submit("preflight", {"cursor": max(0, self.findings_cursor - 100)}))
        finding_navigation.addWidget(self.previous_findings)
        self.next_findings = QPushButton("Next findings")
        self.next_findings.hide()
        self.next_findings.clicked.connect(self.more_findings)
        finding_navigation.addWidget(self.next_findings)
        findings_layout.addLayout(finding_navigation)
        findings_layout.addWidget(self.findings, 1)
        self.preflight_tab = self.results.addTab(findings_panel, "Preflight")
        self.search_panel = SearchPanel(table, session.options.get("codepage", "cp500"), self)
        self.search_panel.requested.connect(self.submit)
        self.search_panel.invalidated.connect(self._drop_queued_search)
        self.search_panel.pageRequested.connect(self._open_search_page)
        self.results.addTab(self.search_panel, "Search")
        vertical.addWidget(self.results)
        vertical.setStretchFactor(0, 1)
        self.results.hide()
        layout.addWidget(vertical, 1)
        self.status = "Opening…"
        self.page_size = ""
        self.task_bar = DocumentActivity(self)
        self.task_bar.changed.connect(self.statusChanged)
        layout.addWidget(self.task_bar)
        session.result.connect(self._received)
        session.search_progress.connect(self.search_panel.progress)
        session.search_progress.connect(self._search_progress)
        session.changed.connect(self._changed)

    def _search_progress(self, sequence, fraction, message):
        if sequence == self.search_panel.sequence and self.task_bar.key != "print":
            self.task_bar.progress(fraction, message)

    def set_status(self, message):
        self.status = message
        self.statusChanged.emit()

    def _set_dimensions(self, dimensions):
        self.page_size = dimensions
        self.statusChanged.emit()

    def _changed(self):
        if self.session.state == "failed":
            self.fidelity.describe("AFP unavailable", "error", self.session.error)
            self.set_status(self.session.error)
            self._interrupt_review(self.session.error)
            self.search_panel.interrupt(self.session.error)
            self._interrupt_page_queries(self.session.error)
            self._clear_capture()
            if not self.preview.has_image:
                self.preview.message(self.session.error)
        elif self.session.state == "closing":
            self._clear_capture()
            self._interrupt_page_queries("Closing AFP document…")
            self.pending.clear()
            self.set_status("Closing AFP document and stopping its worker…")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_inspector()

    def _update_inspector(self):
        visible = self._inspector_preference
        if visible is None:
            handle = self.session.handle or {}
            visible = self.width() >= 1000 or bool(handle.get("diagnostic_only"))
        self.set_panel_visible("inspector", visible, explicit=False)

    def panel(self, name):
        return self.navigation if name == "pages" else getattr(self, name)

    def set_panel_visible(self, name, visible, *, explicit=True):
        panel = self.panel(name)
        if name == "inspector" and explicit:
            self._inspector_preference = visible
        if panel.isHidden() == visible:
            if name == "results" and not visible:
                self._results_height = panel.height()
            panel.setVisible(visible)
            if name == "results" and visible:
                height = self._vertical.height()
                default_height = height * 2 // 5 if self.results.currentWidget() is self.search_panel else min(225, height // 3)
                wanted = self._results_height or default_height
                size = max(panel.minimumHeight(), min(wanted, height * 45 // 100))
                self._vertical.setSizes([max(0, height - size), size])
            self.panelsChanged.emit()
            if name == "inspector" and visible:
                self._follow_media()

    def show_results(self, tab):
        self.results.setCurrentIndex(tab)
        self.set_panel_visible("results", True)

    def show_inspector(self, widget):
        self.inspector.setCurrentWidget(widget)
        self.set_panel_visible("inspector", True)

    def show_preview_findings(self):
        self.show_inspector(self.preview_findings)

    def recheck(self):
        if (not self.session.supervisor.access_allowed or self.session.state != "ready" or self.close_requested
                or self.profile_request is not None
                or not self.session.handle or self.session.handle.get("diagnostic_only") or self.rechecking):
            return
        self.show_results(self.preflight_tab)
        if not self._verify_originals():
            return
        self.rechecking = True
        self.check_status.setText("Rechecking AFP media and resources…")
        self.media.set_notice("Preflight recheck in progress. Showing the previous results.")
        self.submit("recheck", {})

    def _verify_originals(self):
        try:
            self.session.snapshot.check_originals()
        except (OSError, ValueError):
            self.source_changed = True
            text = "Source AFP or FormDef changed or is unavailable. Reopen with the current files before rechecking."
            self.check_status.setText(text)
            self.media.set_notice("Previous snapshot · " + text)
            self.set_status(text)
            return False
        self.source_changed = False
        return True

    def _interrupt_review(self, message):
        if self.rechecking:
            self.rechecking = False
            self.check_status.setText(message)
            self.media.set_notice("Showing the previous preflight results.")
        self.media.interrupted(message)

    def _drop_queued_search(self):
        self.pending = [(operation, payload) for operation, payload in self.pending if operation not in SEARCH_OPERATIONS]

    def _request_media(self, payload):
        if not self.session.supervisor.access_allowed or self.session.state in {"closed", "closing", "failed"}:
            self.media.interrupted("AFP Media is unavailable for this session.")
            return
        self.pending = [(op, value) for op, value in self.pending if op != "media"]
        self.submit("media", payload)

    def _follow_media(self):
        load = self.inspector.currentWidget() is self.media and self.inspector.isVisible()
        self.media.follow(self.page_index0 + 1, load=load)

    def _request_media_definitions(self, cursor, page):
        if not self.session.supervisor.access_allowed or self.session.state in {"closing", "closed", "failed"}:
            self.media.definitions_failed("Paper source definitions are unavailable for this session.")
            return
        self.submit("media_definitions", {"cursor": cursor, "page": page})

    def _show_source_page(self, page):
        if page != self.page_index0 + 1:
            self.show_page(page - 1)
        elif self.navigation.mode.currentIndex():
            self.navigation.follow(page)

    def _open_search_page(self, page):
        self._show_source_page(page)
        if self.search_panel.mode == "index":
            self.navigation.mode.setCurrentIndex(1)

    def _request_navigation(self, payload):
        if "page" in payload:
            self.pending = [(op, item) for op, item in self.pending if op != "navigate_index"]
        self.submit("navigate_index", payload)

    def _request_page_context(self):
        self._page_context_sequence += 1
        self._page_context_loading = True
        page = self.page_index0 + 1
        self._set_dimensions("…")
        self.page_context_media.setToolTip("Loading page details…")
        self.page_context.describe("Loading page details…")
        self.pending = [(op, item) for op, item in self.pending if op != "page_context"]
        self.submit("page_context", {"page": page, "sequence": self._page_context_sequence})

    def _interrupt_page_queries(self, message):
        self.navigation.interrupted(message)
        self._page_context_sequence += 1
        self._resource_sequence += 1
        if self._page_context_loading:
            self._page_context_loading = False
            self._set_dimensions("Unknown")
            self.page_context_media.setToolTip(message)
            self.page_context.describe(f"Source page {self.page_index0 + 1:,} · {message}")
        if self._resource_loading:
            self._resource_loading = False
            self.resources_status.setText(message)

    def _open_context_media(self):
        self.show_inspector(self.media)
        self.media._show_tray_details()

    def _show_page_context(self, data):
        group, media = data["group"], data["media"] or {}
        width, height = data.get("page_size_mm", (None, None))
        dimensions = (f"{width:.1f} × {height:.1f} mm"
                      if all(type(value) in (int, float) and isfinite(value) and value > 0 for value in (width, height))
                      else "Unknown")
        self._set_dimensions(dimensions)
        name = group.get("group")
        if group.get("first_page") is not None:
            first, last = group["first_page"], group["last_page"]
            name = f"{name or 'Unnamed group'} ({first:,}–{last:,})"
        summary = "  ·  ".join(filter(None, (
            f"Group {group['group']}" if group.get("group") else "",
            f"Map {media.get('medium_map') or 'undetermined'}",
            f"Tray {media.get('call_tray') or 'undetermined'}",
        )))
        self.page_context.describe(
            summary,
            f"Source page {data['page']:,} · Group {name or '—'}"
            f" · Medium Map {media.get('medium_map') or 'Undetermined'}"
            f" · CALL TRAY {media.get('call_tray') or 'Undetermined'}"
            f" · Profile Tray {media.get('tray') or 'Undetermined'}"
        )
        self.page_context_media.setToolTip(self.page_context.toolTip())

    def _open_preview_resources(self):
        with QSignalBlocker(self.resources_scope):
            self.resources_scope.setCurrentIndex(1)
        self.show_inspector(self.resources_panel)

    def _request_resources(self, cursor=0):
        handle = self.session.handle or {}
        if (self.inspector.currentWidget() is not self.resources_panel or not handle.get("page_count")
                or handle.get("diagnostic_only") or not self.session.supervisor.access_allowed):
            return
        self._resource_sequence += 1
        self._resource_loading = True
        self._resource_next = None
        self.resource_next.hide()
        self.resource_previous.hide()
        self.resources_model.replace([])
        self.resources_status.setText("Loading resource evidence…")
        self.pending = [(op, item) for op, item in self.pending if op != "resource_details"]
        self.submit("resource_details", {"cursor": cursor, "sequence": self._resource_sequence,
                                        "page": self.page_index0 + 1 if self.resources_scope.currentIndex() else None})

    def _show_resources(self, data):
        evidence = {"external_unverified": "External availability undetermined",
                    "definition_present_scope_unverified": "Definition observed · scope unverified",
                    "inventory_attested_available": "Profile attested · load unobserved",
                    "partial_coverage": "Partial evidence"}
        self._resource_cursor = data["cursor"]
        self._resource_next = data["next_cursor"]
        self.resource_previous.setVisible(bool(self._resource_cursor))
        self.resource_next.setVisible(self._resource_next is not None)
        rows = [{**row, "evidence_text": evidence.get(row["evidence"], "Undetermined")} for row in data["items"]]
        self.resources_model.replace(rows)
        scope = "Document" if data["page"] is None else f"Page {data['page']:,} and unscoped"
        start = self._resource_cursor + 1 if rows else 0
        range_label = f"{start:,}–{self._resource_cursor + len(rows):,} / {data['total']:,}"
        partial = " · Partial resource coverage" if not data["complete"] else ""
        self.resources_status.setText(f"{scope} · {range_label}{partial} · Declarations are evidence, not confirmed usage.")
        if data["page"] == self.page_index0 + 1 and self.preview_findings_model.rows:
            self.resources_status.setText(self.resources_status.text() + " See Findings for observed preview issues.")

    def begin_capture(self):
        self.capture.begin(self.capture_view if self.capture_view.isVisible() else self.preview)

    def _capture_message(self, message):
        self.capture_status.setText(message)
        self.capture_status.setVisible(bool(message))

    def _sync_capture(self):
        ready = self.capture.ready()
        for button in (self.copy_image, self.copy_coordinates):
            button.setVisible(ready)
            button.setEnabled(ready and not self.capture.pending)
        if self.capture.view is None:
            self._capture_message("")

    def _clear_capture(self):
        self.capture.clear()
        self.capture_view = self.preview
        self.pending = [(op, item) for op, item in self.pending if op != "capture_preview"]

    def _request_sheet(self):
        self._clear_capture()
        self._sheet_timer.stop()
        self.sheet.reset("Checking source sheet layout…" if self.sheet.active else "")
        self._sheet_render_attempt = self._sheet_render_pending = None
        self.pending = [(op, item) for op, item in self.pending if op not in {"sheet_preview", "sheet_render"}]
        if self.sheet.active and self.session.supervisor.access_allowed:
            self.submit("sheet_preview", {"page": self.page_index0 + 1, "sequence": self.sheet.sequence})

    def _receive_sheet(self, operation, data):
        request = data.get("afp_request", {})
        if not self.sheet.active or request.get("sequence") != self.sheet.sequence:
            return
        if operation == "error" or not data.get("eligible"):
            self.sheet.unavailable(data.get("reason") or data.get("message") or "Sheet layout is unavailable.")
            return
        if self.page_index0 + 1 != data.get("page"):
            return
        self.sheet.show_pair(data)
        self._refine_sheet()

    def _restore_sheet_side(self):
        self._sheet_render_attempt = None
        self._refine_sheet()

    def _refine_sheet(self):
        view = self.sheet.companion
        page = self.sheet.companion_page
        if (not page or not view.isVisible() or self._sheet_render_pending is not None
                or self.close_requested or not self.session.supervisor.access_allowed):
            return
        target = preview_dpi(view.transform().m11(), view.devicePixelRatioF()) if view.has_image else PREVIEW_DPI[0]
        visible = view.last_key[2] if view.has_image and view.last_key is not None else 0
        if visible >= target or self._sheet_render_attempt == target:
            return
        key = self.session.snapshot.session_id, page - 1, target
        if view.restore(key):
            return
        self._sheet_render_pending = target
        self.submit("sheet_render", {"page_index0": page - 1, "dpi": target, "sequence": self.sheet.sequence})

    def _receive_sheet_render(self, operation, data):
        snapshot = self.session.snapshot
        ref = data.get("artifact")
        request = data.get("preview_request", {})
        try:
            page = self.sheet.companion_page
            if (not page or not self.sheet.active or request.get("sequence") != self.sheet.sequence
                    or request.get("page_index0") != page - 1):
                return
            self._sheet_render_attempt = request.get("dpi")
            self._sheet_render_pending = None
            view = self.sheet.companion
            if operation == "error":
                if not view.has_image:
                    view.message(data.get("message", "Side preview unavailable."))
                else:
                    self.sheet.companion_label.setToolTip(data.get("message", "Higher resolution unavailable."))
                return
            dpi = data["dpi"]
            details = self._render_details(data, request)
            if not view.has_image or view.last_key is None or dpi > view.last_key[2]:
                view.display(read_artifact(snapshot.directory, ref, snapshot.sha256), data["width"], data["height"],
                             key=(snapshot.session_id, page - 1, dpi), details=details)
            if details[0]:
                self.sheet.companion_label.setToolTip("Preview findings: " + " · ".join(
                    item.get("code", "") for item in details[0]))
            self._sheet_timer.start()
        except (KeyError, OSError, ValueError):
            if not self.sheet.companion.has_image:
                self.sheet.companion.message("Side preview could not be displayed safely.")
        finally:
            if ref is not None:
                discard_render_artifact(snapshot.directory, ref, snapshot.sha256)

    @staticmethod
    def _render_details(data, request):
        return (data.get("issues", []), data["preview_status"].replace("_", " ").capitalize(),
                data["dpi"] < request["dpi"], data.get("page_size_mm"))

    def zoom_previews(self, action, *args):
        getattr(self.preview, action)(*args)
        if self.sheet.companion_page:
            getattr(self.sheet.companion, action)(*args)

    def _set_check_context(self):
        snapshot = self.session.snapshot
        definitions = [Path(path).name for path in self.session.options.get("form_defs", ())]
        short = ", ".join(definitions[:2]) or "None selected"
        if len(definitions) > 2:
            short += f" (+{len(definitions) - 2})"
        info = f"Profile: {self.profile_name or 'Not selected'} · External FormDefs: "
        self.check_context.setText(f"{info}{short} · Source SHA-256: {snapshot.sha256[:12]}")
        self.check_context.setToolTip(f"{info}{', '.join(definitions) or short}\n{snapshot.original_path.name}\nSHA-256: {snapshot.sha256}")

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
        self._clear_capture()
        self.pages.setCurrentIndex(self.pages_model.index(index, 0))
        self.preview.message(f"Rendering AFP source page {index + 1:,}…")
        self.operation_errors.pop("render", None)
        self.fields_model.replace([])
        self.fields_next = None
        self.next_fields.hide()
        self.pending = [(op, payload) for op, payload in self.pending if op not in {"render", "fields"}]
        self._preview_sequence += 1
        self._preview_attempt = self._preview_pending_dpi = None
        self._preview_timer.stop()
        self.preview_findings_model.replace([])
        self.preview_findings_button.hide()
        self.fidelity.describe("Rendering…")
        if not self._restore_preview(PREVIEW_DPI[0]):
            self._request_preview(PREVIEW_DPI[0], first=True)
        self.submit("fields", {"page_index0": index, "cursor": 0, "limit": 100})
        self._follow_media()
        self.navigation.follow(index + 1)
        self._request_sheet()
        self._request_page_context()
        if self.resources_scope.currentIndex():
            self._request_resources()
        self.pageChanged.emit()

    def _preview_key(self, dpi):
        return self.session.snapshot.session_id, self.page_index0, dpi

    def _restore_preview(self, minimum_dpi):
        for dpi in reversed(PREVIEW_DPI):
            if dpi < minimum_dpi:
                break
            key = self._preview_key(dpi)
            entry = self.preview.cache.entry(key)
            if entry is not None and self.preview.restore(key):
                self._set_preview_status(dpi, entry[1])
                return True
        return False

    def _request_preview(self, dpi, *, first=False):
        payload = {"page_index0": self.page_index0, "dpi": dpi, "sequence": self._preview_sequence}
        self._preview_pending_dpi = dpi
        if first and self.pending:
            self.pending.insert(0, ("render", payload))
            self._drain_pending()
        else:
            self.submit("render", payload)

    def _refine_preview(self):
        if (not self.preview.isVisible() or not self.preview.has_image or self.close_requested
                or not self.session.supervisor.access_allowed or self.session.state not in {"ready", "queued", "busy"}):
            return
        target = preview_dpi(self.preview.transform().m11(), self.preview.devicePixelRatioF())
        if target == self._preview_pending_dpi:
            return
        pending = [(op, payload) for op, payload in self.pending if op != "render"]
        if len(pending) != len(self.pending):
            self.pending = pending
            self._preview_pending_dpi = None
        if target <= self.preview.last_key[2]:
            # Allow retrying a failed quality tier after the viewport demands a lower one.
            self._preview_attempt = None
            return
        if self._preview_pending_dpi is None and target != self._preview_attempt:
            if not self._restore_preview(target):
                self._request_preview(target)

    def _set_preview_status(self, dpi, details):
        issues, status, limited = details[:3] if details else ([], "Not verified", False)
        self.preview_findings_model.replace(issues)
        self.preview_findings_button.setVisible(bool(issues))
        self.preview_findings_button.setText(f"Findings ({len(issues)})")
        level = {"Incomplete": "error", "Approximate": "warning"}.get(status, "neutral")
        if limited:
            status += " · DPI limited"
            if level == "neutral":
                level = "warning"
        self.fidelity.describe(f"{dpi} DPI · {status}", level,
                               "Page size limits resolution." if limited else "")

    def _finish_preview(self, request):
        if request.get("sequence") != self._preview_sequence:
            return False
        self._preview_pending_dpi = None
        self._preview_attempt = request["dpi"]
        return True

    def _preview_failed(self, message):
        if self.preview.has_image or self.preview.last_key is not None:
            self.fidelity.describe(f"{self.preview.last_key[2]} DPI · Higher resolution unavailable",
                                   "warning", message)
        else:
            self.preview.message("Preview unavailable: " + message)
            self.fidelity.describe("Preview unavailable", "error", message)

    def stop_preview_requests(self):
        self._preview_timer.stop()
        self._clear_capture()
        self._sheet_timer.stop()
        self.sheet.sequence += 1
        self._sheet_render_pending = None
        self._preview_sequence += 1
        if self._preview_pending_dpi is not None:
            self._preview_attempt = self._preview_pending_dpi
        self._preview_pending_dpi = None

    def more_fields(self):
        if self.fields_next is not None:
            self.submit("fields", {"cursor": self.fields_next, "limit": 100, "page_index0": self.page_index0})

    def more_findings(self):
        if self.findings_next is not None:
            self.submit("preflight", {"cursor": self.findings_next, "limit": 100})

    def _finding_page(self, index):
        self._jump_finding(self.findings_model, index)

    def _jump_finding(self, model, index):
        if not index.isValid() or not 0 <= index.row() < len(model.rows):
            return
        page = model.rows[index.row()].get("page")
        if type(page) is int and page > 0:
            self._show_source_page(page)

    def _received(self, operation, data):
        if self.session.state in {"closing", "closed"}:
            return
        source_operation = data.get("operation") if operation == "error" else operation
        if source_operation == "print_pdf_render":
            self._drain_pending()
            return
        if source_operation in SEARCH_OPERATIONS:
            self._received_search(operation, source_operation, data)
            return
        if source_operation == "sheet_preview":
            try:
                self._receive_sheet(operation, data)
            except (KeyError, TypeError, ValueError):
                self.sheet.unavailable("Sheet layout could not be displayed safely.")
            self._drain_pending()
            return
        if source_operation == "capture_preview":
            self.capture.receive(operation, data)
            self._drain_pending()
            return
        if source_operation == "sheet_render":
            self._receive_sheet_render(operation, data)
            self._drain_pending()
            return
        if source_operation == "resource_details":
            if data.get("afp_request", {}).get("sequence") == self._resource_sequence:
                self._resource_loading = False
                if operation == "error":
                    self.resources_status.setText(data.get("message", "Resource evidence unavailable."))
                else:
                    try:
                        self._show_resources(data)
                    except (KeyError, TypeError, ValueError):
                        self.resources_status.setText("Resource evidence could not be displayed safely.")
            self._drain_pending()
            return
        if source_operation in {"navigate_index", "page_context"}:
            self._receive_page_information(operation, source_operation, data)
            self._drain_pending()
            return
        try:
            if operation == "open":
                count = data.get("page_count")
                self.pages_model.set_count(count or data.get("indexed_page_count", 0))
                if data.get("diagnostic_only"):
                    self._update_inspector()
                    self.preview.message("This AFP layout can be inspected in Structure. Preview and media preflight require explicit document pages.")
                    self.fidelity.describe("Structure only", "warning", STRUCTURE_ONLY)
                    self.pages.setEnabled(False)
                    self.media_status.setText("Media: Not Checked · This AFP layout supports structure inspection only.")
                    self.summary.setText("Production summary: Not Checked · This AFP layout supports structure inspection only.")
                    self.submit("fields", {"limit": 100})
                else:
                    self.navigation.mode.setEnabled(True)
                    self._context_divider.show()
                    self.page_context_media.show()
                    self.show_page(0)
                    self.submit("preflight", {"limit": 100})
                    self.submit("statistics", {})
            elif operation == "render":
                reference = data["artifact"]
                snapshot = self.session.snapshot
                request = data["preview_request"]
                try:
                    if self._finish_preview(request):
                        dpi = data["dpi"]
                        details = self._render_details(data, request)
                        if self.preview.last_key is None or dpi > self.preview.last_key[2]:
                            raw = read_artifact(snapshot.directory, reference, snapshot.sha256)
                            self.preview.display(raw, data["width"], data["height"], key=self._preview_key(dpi), details=details)
                        self._set_preview_status(dpi, details)
                finally:
                    discard_render_artifact(snapshot.directory, reference, snapshot.sha256)
                self._preview_timer.start()
            elif operation == "fields":
                if data.get("page_index0") in {None, self.page_index0}:
                    self.fields_model.replace(data["items"])
                    self.fields_next = data.get("next_cursor")
                    self.next_fields.setVisible(self.fields_next is not None)
            elif operation in {"preflight", "profile", "recheck"}:
                if operation == "profile" and "profile_artifact" in data:
                    self._drain_pending()
                    return
                if operation == "recheck":
                    if not self.rechecking:
                        self._drain_pending()
                        return
                    self.rechecking = False
                    if not self._verify_originals():
                        self._drain_pending()
                        return
                if operation != "preflight":
                    self.findings_cursor = 0
                self.profile_name = data.get("profile_name")
                self.findings_model.replace(data["findings"])
                total = data.get("finding_total") or 0
                next_cursor = self.findings_cursor + 100
                self.findings_next = next_cursor if next_cursor < total else None
                self.previous_findings.setVisible(self.findings_cursor > 0)
                self.next_findings.setVisible(self.findings_next is not None)
                self._set_check_context()
                if not self.source_changed:
                    status = data.get("status", "not_checked").replace("_", " ").capitalize()
                    count = (f"{self.findings_cursor + 1:,}–{self.findings_cursor + len(data['findings']):,} of {total:,} findings"
                             if total else "No findings")
                    label = "Recheck complete" if operation == "recheck" else "Preflight"
                    self.check_status.setText(f"{label} · {status} · {count}")
                    self.media.set_notice("")
                if operation != "preflight" or not self.media.available:
                    self.media.refresh(data, self.page_index0 + 1)
                if operation != "preflight":
                    self._request_sheet()
                    self._request_page_context()
                    self._request_resources()
                if operation == "recheck":
                    self.submit("statistics", {})
            elif operation == "media":
                self.media.receive(data, self.page_index0 + 1)
            elif operation == "media_definitions":
                self.media.receive_definitions(data)
            elif operation == "statistics":
                if not self._resource_sequence:
                    rows = data.get("missing_resources", [])
                    self.resources_model.replace(rows)
                    total = data.get("missing_resources_count")
                    if total is not None:
                        note = ("Partial list — export the complete report for all findings." if total > len(rows)
                                else "Open Resources for evidence.")
                        self.resources_status.setText(f"Showing {len(rows):,} / {total:,} resource findings. {note}")
                names = (("total_pages", "Source pages"), ("estimated_sheets", "Estimated sheets"),
                         ("mailpieces", "Mailpieces"), ("dispatched", "Dispatched"))
                self.summary.setText("\n".join(f"{label}: {data[key]['value'] if data[key]['value'] is not None else 'Unknown'} · {data[key]['basis']}" for key, label in names)
                                     + "\nPreflight: " + data.get("preflight_status", "Not Checked")
                                     + "\nSoftware preflight is not production authorization or printer verification.")
            elif operation == "error":
                message = data.get("message", "AFP operation failed.")
                failed_operation = data.get("operation", "AFP")
                if failed_operation == "render" and not self._finish_preview(data.get("preview_request", {})):
                    self._drain_pending()
                    return
                if failed_operation == "media" and not self.media.interrupted(message, sequence=data.get("media_sequence")):
                    self._drain_pending()
                    return
                if data.get("code") != "cancelled":
                    self.operation_errors[failed_operation] = message
                if failed_operation == "render":
                    if data.get("code") != "cancelled" or not self.preview.has_image:
                        self._preview_failed(message)
                elif failed_operation == "preflight":
                    self.media_status.setText("Media unavailable: " + message)
                elif failed_operation == "media_definitions":
                    self.media.definitions_failed(message)
                elif failed_operation == "recheck":
                    self._interrupt_review(message)
                self.set_status(message)
                if data.get("code") == "cancelled":
                    self.pending.clear()
            if operation != "error":
                self.operation_errors.pop(operation, None)
                if operation in {"profile", "recheck"}:
                    self.operation_errors.pop("preflight", None)
                if self.operation_errors:
                    preview_label = "Higher-resolution preview" if self.preview.last_key is not None else "Preview"
                    self.set_status(" · ".join((preview_label if key == "render" else key.capitalize()) +
                        " unavailable: " + value for key, value in self.operation_errors.items()))
                elif self.session.handle and self.session.handle.get("diagnostic_only"):
                    self.set_status(STRUCTURE_ONLY)
                else:
                    self.set_status("Ready")
        except (ValueError, OSError, KeyError):
            message = "AFP response or preview could not be displayed safely."
            self.operation_errors[operation] = message
            if operation == "render":
                self._preview_failed(message)
            elif operation in {"preflight", "profile"}:
                self.media_status.setText("Media unavailable: " + message)
            elif operation == "media_definitions":
                self.media.definitions_failed(message)
            elif operation == "media":
                self.media.interrupted(message, sequence=data.get("sequence"))
            elif operation == "recheck":
                self._interrupt_review(message)
            self.set_status(message)
        self._drain_pending()

    def _receive_page_information(self, operation, source_operation, data):
        request = data.get("afp_request", {})
        navigation = source_operation == "navigate_index"
        sequence = self.navigation.serial if navigation else self._page_context_sequence
        if request.get("sequence") != sequence:
            return
        if not navigation:
            self._page_context_loading = False
        if operation != "error":
            try:
                if navigation:
                    self.navigation.receive(data, request)
                elif data["page"] == self.page_index0 + 1:
                    self._show_page_context(data)
                return
            except (KeyError, TypeError, ValueError):
                data = {"message": "Page details could not be displayed safely."}
        message = data.get("message", "Page details unavailable.")
        if navigation:
            self.navigation.interrupted(message)
        else:
            self._set_dimensions("Unknown")
            self.page_context_media.setToolTip(message)
            self.page_context.describe(f"Source page {self.page_index0 + 1:,} · {message}")

    def _received_search(self, operation, source_operation, data):
        sequence = data.get("search_sequence")
        try:
            if operation == "error":
                self.search_panel.failed(source_operation, data.get("message", "AFP search failed."), sequence)
            else:
                self.search_panel.receive(operation, data)
        except (KeyError, TypeError, ValueError):
            self.search_panel.failed(source_operation, "AFP search results could not be displayed safely.", sequence)
        self._drain_pending()

    def _drain_pending(self):
        while self.pending and self.session.state == "ready":
            operation, payload = self.pending.pop(0)
            if operation == "render" and payload["dpi"] > PREVIEW_DPI[0] and not self.preview.isVisible():
                self._preview_pending_dpi = None
                continue
            if operation == "preflight":
                self.findings_cursor = payload.get("cursor", 0)
            self.session.request(operation, payload)
            break


class AfpWorkspace(QWidget):
    activityChanged = pyqtSignal()
    shortcutSettingsRequested = pyqtSignal()

    def __init__(self, parent=None, *, directory=None, start_print_jobs=None, print_preferences=None):
        super().__init__(parent)
        self.setAccessibleName("AFP Studio workspace")
        self.setAcceptDrops(True)
        self._active = False
        self._animations_enabled = True
        self._access_allowed = True
        self.exports = []
        self.direct_print = None
        self.start_print_jobs = start_print_jobs
        self._print_preferences = print_preferences
        self.batch_dialog = None
        self.batch_pdf_dialog = None
        self.shutting_down = False
        self.image_cache = ImageCache()
        self.profile_directory = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppDataLocation)) / "afp-studio/profiles"
        directory = directory or Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)) / "afp-studio/sessions"
        self.supervisor = Supervisor(directory, self)
        self.supervisor.changed.connect(self.activityChanged)
        self.actions = {}
        self.menu = QMenu("AFP Tools", self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        handlers = {
            "open": self.open_dialog,
            "print": self.print_document,
            "close": lambda: self.close_tab(self.tabs.currentIndex()),
            "previous": lambda: self.move_page(-1),
            "next": lambda: self.move_page(1),
            "first": lambda: self._go_to_page(0),
            "last": lambda: self._go_to_page(self.current.session.handle["page_count"] - 1),
            "goto": lambda: self.bottom_bar.focus_page_box(),
            "find": self.focus_search,
            "fit_width": lambda: self.current.zoom_previews("fit_width"),
            "fit": lambda: self.current.zoom_previews("fit_page"),
            "actual_size": lambda: self.current.zoom_previews("set_zoom", 1.0),
            "zoom_out": lambda: self.current.zoom_previews("zoom", 1 / ZOOM_STEP),
            "zoom_in": lambda: self.current.zoom_previews("zoom", ZOOM_STEP),
            "page_media": lambda: self.current.show_inspector(self.current.media),
            "preview_findings": lambda: self.current.show_preview_findings(),
            "capture": lambda: self.current.begin_capture(),
            "check": self.check,
            "cancel": self.cancel,
            "profiles": self.profiles,
            "resource_manager": lambda: self._open_engineering(0),
            "organizer": lambda: self._open_engineering(1),
            "csv": lambda: self.export_report("csv"),
            "xlsx": lambda: self.export_report("xlsx"),
            "batch_report": self.batch_report,
            "batch_pdf": self.batch_pdf,
            "cancel_batch_report": lambda: self._cancel_batch(self.batch_dialog),
            "cancel_batch_pdf": lambda: self._cancel_batch(self.batch_pdf_dialog),
            "pages": lambda: self._toggle_panel("pages"),
            "inspector": lambda: self._toggle_panel("inspector"),
            "results": lambda: self._toggle_panel("results"),
            "tab_next": lambda: self.cycle_tab(1),
            "tab_previous": lambda: self.cycle_tab(-1),
        }
        for key, text, _ in AFP_COMMANDS:
            action = CommandAction(text, self)
            action.setProperty("commandId", "afp." + key)
            action.triggered.connect(handlers[key])
            self.actions[key] = action
            self.addAction(action)
            self.menu.addAction(action)
        for key in ("pages", "inspector", "results"):
            self.actions[key].setCheckable(True)
        self.preview_menu = QMenu(self)
        for group in (("previous", "next", "first", "last", "goto"),
                      ("zoom_in", "zoom_out", "fit_width", "fit", "actual_size"),
                      ("find", "page_media", "preview_findings"), ("resource_manager", "organizer"), ("capture", "print")):
            if self.preview_menu.actions():
                self.preview_menu.addSeparator()
            for key in group:
                self.preview_menu.addAction(self.actions[key])

        self.toolbar = QFrame()
        self.toolbar.setObjectName("taskBar")
        self.toolbar.setAccessibleName("AFP Studio tools")
        self.toolbar.setFixedHeight(D.COMMAND_H)
        self._title_integrated = False
        self._inline_search = True
        self._search_requested = False
        self._search_return_focus = None
        toolbar_layout = QHBoxLayout(self.toolbar)
        toolbar_layout.setContentsMargins(S.SM, 0, S.SM, 0)
        toolbar_layout.setSpacing(S.XS)
        self.open_button = self._tool_button("open", "folder-open")
        toolbar_layout.addWidget(self.open_button)
        self._print_button = self._tool_button("print", "printer")
        self._pages_button = self._tool_button("pages", "panel-left")
        self.find_button = self._tool_button("find", "search")
        toolbar_layout.addWidget(self._print_button)
        toolbar_layout.addWidget(self._pages_button)
        toolbar_layout.addWidget(self.find_button)
        self._search_controls = QWidget()
        search_layout = QHBoxLayout(self._search_controls)
        search_layout.setContentsMargins(0, 0, 0, 0)
        search_layout.setSpacing(S.XS)
        self.search_source = QComboBox()
        self.search_source.setAccessibleName("AFP search source")
        self.search_source.addItem("Page text", "text")
        self.search_source.addItem("AFP index", "index")
        self.search_source.currentIndexChanged.connect(self._change_search_source)
        search_layout.addWidget(self.search_source)
        self.search = QLineEdit()
        self.search.setObjectName("afpSearch")
        self.search.setPlaceholderText("Find preview text…")
        self.search.setAccessibleName("Search the current AFP")
        self.search.setMaximumWidth(280)
        self.search.setMinimumWidth(90)
        self.search.setMaxLength(256)
        self.search.textChanged.connect(self._remember_search_query)
        self.search.returnPressed.connect(self.search_text)
        search_layout.addWidget(self.search, 1)
        toolbar_layout.addWidget(self._search_controls)
        self.batch_button = QToolButton()
        self.batch_button.setAccessibleName("AFP batch tools")
        self.batch_button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.batch_button.setMinimumHeight(D.CONTROL_H)
        self.batch_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.batch_menu = QMenu(self.batch_button)
        for key in ("batch_pdf", "batch_report", "cancel_batch_pdf", "cancel_batch_report"):
            self.batch_menu.addAction(self.actions[key])
        self.batch_button.setMenu(self.batch_menu)
        toolbar_layout.addWidget(self.batch_button)
        self.activityChanged.connect(self._sync_batch_actions)
        toolbar_layout.addStretch(2)
        self._results_button = self._tool_button("results", "panels-top-bottom")
        self._inspector_button = self._tool_button("inspector", "panel-right")
        toolbar_layout.addWidget(self._results_button)
        toolbar_layout.addWidget(self._inspector_button)
        self.tools_button = MotionIconButton("more", "AFP tools and export", D.ICON_MD)
        self.tools_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.tools_menu = QMenu(self.tools_button)
        for group in (("print",), ("check", "cancel", "profiles"), ("resource_manager", "organizer"),
                      ("csv", "xlsx"), ("pages", "inspector", "results"),
                      ("close", "tab_next", "tab_previous")):
            if self.tools_menu.actions():
                self.tools_menu.addSeparator()
            for key in group:
                self.tools_menu.addAction(self.actions[key])
        self.tools_menu.addSeparator()
        self.tools_menu.addAction("Customize shortcuts…", self.shortcutSettingsRequested.emit)
        self.tools_button.setMenu(self.tools_menu)
        toolbar_layout.addWidget(self.tools_button)
        layout.addWidget(self.toolbar)
        self._search_row = QFrame()
        self._search_row.setObjectName("taskBar")
        self._search_row.setFixedHeight(D.COMMAND_H)
        row_layout = QHBoxLayout(self._search_row)
        row_layout.setContentsMargins(S.SM, 0, S.SM, 0)
        row_layout.addStretch()
        self._search_row.hide()
        layout.addWidget(self._search_row)
        for control in (self.search, self.search_source):
            control.installEventFilter(self)

        self.empty = AfpWelcome(self.actions, self)
        layout.addWidget(self.empty, 1)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("documentTabs")
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.tabs.setMovable(True)
        self.tabs.currentChanged.connect(self._tab_changed)
        layout.addWidget(self.tabs, 1)
        self._navigation_state = None
        self.bottom_bar = BottomBar(preview_only=True, preview_layouts=(
            ("Logical Pages", "logical"), ("Sheet Preview", "sheet"),
        ))
        self.bottom_bar.layoutChanged.connect(self._set_page_view)
        self.bottom_bar.gotoClicked.connect(self._go_to_page)
        for signal, key in (
            (self.bottom_bar.prevClicked, "previous"), (self.bottom_bar.nextClicked, "next"),
            (self.bottom_bar.fitWidthClicked, "fit_width"), (self.bottom_bar.fitPageClicked, "fit"),
            (self.bottom_bar.actualSizeClicked, "actual_size"), (self.bottom_bar.zoomInClicked, "zoom_in"),
            (self.bottom_bar.zoomOutClicked, "zoom_out"),
        ):
            signal.connect(self.actions[key].trigger)
        self.bottom_bar.zoomSet.connect(self._set_zoom)
        self.bottom_bar.zoomSliderChanged.connect(lambda percent: self._set_zoom(percent / 100))
        layout.addWidget(self.bottom_bar)
        self.sync_actions()
        from auth import guard
        if guard.runtime_access is False:
            self.set_access(False)

    @property
    def current(self):
        return self.tabs.currentWidget()

    def attach_title_toolbar(self, command_bar):
        self._title_integrated = True
        self.toolbar.setObjectName("afpTitleTools")
        self.toolbar.setFixedHeight(D.COMMAND_H - 2 * S.XS)
        self.search.setMinimumWidth(150)
        toolbar_layout = self.toolbar.layout()
        toolbar_layout.setContentsMargins(0, 0, 0, 0)
        self.toolbar.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.tools_button.hide()
        first = self.tools_menu.actions()[0]
        for action in (self.actions["open"], self.actions["find"], self.batch_menu.menuAction()):
            self.tools_menu.insertAction(first, action)
        self.tools_menu.insertSeparator(first)
        command_bar.set_afp_toolbar(self.toolbar, self.tools_menu, self.fit_title_toolbar)

    def fit_title_toolbar(self, width):
        controls = (self.open_button, self.find_button, self.batch_button, self._search_controls,
                    self._print_button, self._pages_button, self._results_button, self._inspector_button)
        remaining = width + S.XS
        for control in controls:
            control.ensurePolished()
            preferred = max(control.minimumWidth(), control.minimumSizeHint().width(), control.sizeHint().width())
            needed = min(control.maximumWidth(), preferred) + S.XS
            fits = needed <= remaining
            if fits:
                remaining -= needed
            if control is self._search_controls:
                self._set_inline_search(fits)
            else:
                control.setVisible(fits)

    def _set_inline_search(self, inline):
        if inline == self._inline_search:
            return
        focused = QApplication.focusWidget()
        keep_focus = focused is not None and self._search_controls.isAncestorOf(focused)
        self._inline_search = inline
        if inline:
            self._search_requested = False
            layout = self.toolbar.layout()
            layout.insertWidget(layout.indexOf(self.batch_button), self._search_controls)
        else:
            self._search_requested |= keep_focus
            self._search_row.layout().insertWidget(0, self._search_controls)
        self._sync_search_row()
        if keep_focus:
            focused.setFocus()

    def _sync_search_row(self):
        expanded = self._search_requested and self._active and not self._inline_search
        self._search_row.setVisible(expanded)
        self._search_controls.setVisible(self._inline_search or expanded)

    def eventFilter(self, watched, event):
        if (watched in (self.search, self.search_source) and self._search_row.isVisible()
                and event.type() in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress)
                and event.key() == Qt.Key.Key_Escape and not self.search_source.view().isVisible()):
            event.accept()
            if event.type() == QEvent.Type.KeyPress:
                self._dismiss_search(restore_focus=True)
            return True
        return super().eventFilter(watched, event)

    def _tool_button(self, key, icon_name):
        action = self.actions[key]
        button = MotionIconButton(icon_name, action.text(), D.ICON_MD)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        def sync_action():
            shortcut = action.shortcut().toString()
            button.setToolTip(f"{action.text()} ({shortcut})" if shortcut else action.text())
            button.setEnabled(action.isEnabled())

        sync_action()
        button.setCheckable(action.isCheckable())
        button.clicked.connect(action.trigger)
        action.changed.connect(sync_action)
        action.toggled.connect(button.setChecked)
        return button

    def _toggle_panel(self, name):
        if pane := self.current:
            pane.set_panel_visible(name, self.actions[name].isChecked())

    def _sync_panels(self):
        pane = self.current
        for name in ("pages", "inspector", "results"):
            self.actions[name].setChecked(pane is not None and not pane.panel(name).isHidden())

    def refresh_icons(self):
        for button in self._icon_buttons():
            button.refresh_icon()
        self.bottom_bar.refresh_icons()
        self.empty.refresh_icons()

    def set_animations_enabled(self, enabled):
        self._animations_enabled = enabled
        for button in self._icon_buttons():
            button.set_animations_enabled(enabled)
        self.bottom_bar.set_animations_enabled(enabled)

    def _icon_buttons(self):
        yield from self.toolbar.findChildren(MotionIconButton)
        for index in range(self.tabs.count()):
            button = self.tabs.widget(index).tab_close_button
            if button is not None:
                yield button

    def _dropped_afp_paths(self, event):
        if (not self._active or not self._access_allowed or self.shutting_down
                or not event.possibleActions() & Qt.DropAction.CopyAction):
            return []
        paths = (url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile())
        return [path for path in paths if path.casefold().endswith(".afp")]

    def dragEnterEvent(self, event):
        paths = self._dropped_afp_paths(event)
        self.empty.set_drag_active(bool(paths) and self.empty.isVisible())
        if paths:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
        else:
            event.ignore()

    dragMoveEvent = dragEnterEvent

    def dragLeaveEvent(self, event):
        self.empty.set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self.empty.set_drag_active(False)
        paths = self._dropped_afp_paths(event)
        if not paths:
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        for path in dict.fromkeys(paths):
            self.open_path(path)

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
        from ui.workspace import TabCloseButton

        try:
            path = source_path(path)
            options = self._normalized_open_options(options)
            existing = self._matching_pane(path, options)
            if existing is not None:
                self.tabs.setCurrentWidget(existing)
                return existing
            session = self.supervisor.open(path, options)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "AFP open", str(error))
            return None
        pane = DocumentPane(session, self)
        name = Path(path).name
        index = self.tabs.addTab(pane, name)
        self.tabs.setTabToolTip(index, name)
        button = TabCloseButton()
        button.set_animations_enabled(self._animations_enabled)
        button.clicked.connect(lambda: self.close_tab(self.tabs.indexOf(pane)))
        pane.tab_close_button = button
        self.tabs.tabBar().setTabButton(index, QTabBar.ButtonPosition.RightSide, button)
        self.tabs.setCurrentWidget(pane)
        session.changed.connect(lambda: self._session_changed(pane))
        session.result.connect(lambda operation, data: self._result(pane, operation, data))
        session.progress.connect(lambda fraction, message: self._worker_progress(pane, fraction, message))
        pane.task_bar.cancelRequested.connect(lambda: self.cancel() if self.current is pane else None)
        pane.statusChanged.connect(lambda: self._sync_status(pane))
        pane.pageChanged.connect(self.sync_actions)
        pane.panelsChanged.connect(self._sync_panels)
        pane.preview.zoomChanged.connect(lambda percent: self.bottom_bar.set_zoom_percent(percent) if self.current is pane else None)
        for view in (pane.preview, pane.sheet.companion):
            view.menuRequested.connect(lambda point, view=view: self._show_preview_menu(pane, point, view))
        self.sync_actions()
        return pane

    def _show_preview_menu(self, pane, point, view=None):
        if self.current is pane and self._active and self._access_allowed and not pane.close_requested:
            pane.capture_view = view or pane.preview
            self.sync_actions()
            self.preview_menu.popup(point)

    @staticmethod
    def _normalized_open_options(options):
        options = {"input_format": "standard", "codepage": "cp500", **(options or {})}
        options["form_defs"] = tuple(source_path(path) for path in options.get("form_defs", ()))
        return options

    def _matching_pane(self, path, options):
        if not self.supervisor.access_allowed or self.shutting_down:
            return None
        for index in range(self.tabs.count()):
            pane = self.tabs.widget(index)
            session = pane.session
            if (pane.close_requested or session.state in {"closing", "closed", "failed"}
                    or session.source != path or session.options != options):
                continue
            if session.open_signatures is None:
                if session.state == "preparing":
                    return pane
                continue
            try:
                if session.snapshot is not None:
                    session.snapshot.check_originals()
                elif capture_signatures((path, *options["form_defs"])) != session.open_signatures:
                    continue
            except (ValueError, OSError):
                continue
            return pane
        return None

    def _session_changed(self, pane):
        self._follow_activity(pane)
        if self.direct_print is not None and self.direct_print.pane is pane:
            self.direct_print.session_changed()
        if pane.session.state == "failed":
            self._cancel_peer_operations(pane)
            if pane.engineering_dialog is not None:
                pane.engineering_dialog.interrupt(pane.session.error)
            pane.report_target = None
            self._finish_profile(pane, pane.session.error)
        if pane.session.state == "closed":
            if pane.session.snapshot:
                self.image_cache.clear_session(pane.session.snapshot.session_id)
            index = self.tabs.indexOf(pane)
            if index >= 0:
                button, pane.tab_close_button = pane.tab_close_button, None
                if button is not None:
                    self.tabs.tabBar().setTabButton(index, QTabBar.ButtonPosition.RightSide, None)
                    button.deleteLater()
                self.tabs.removeTab(index)
                pane.deleteLater()
        self.sync_actions()
        self.activityChanged.emit()

    def _cancel_peer_operations(self, pane):
        if pane.session.snapshot is None:
            return
        for index in range(self.tabs.count()):
            dialog = self.tabs.widget(index).engineering_dialog
            if dialog is not None and dialog.peer_snapshot() is pane.session.snapshot:
                dialog.reject()

    def close_tab(self, index):
        pane = self.tabs.widget(index)
        if pane:
            pane.close_requested = True
            self._cancel_peer_operations(pane)
            if pane.engineering_dialog is not None:
                pane.engineering_dialog.reject()
            pane.pending.clear()
            pane.stop_preview_requests()
            tasks = [task for task in self.exports if task.pane is pane]
            for task in tasks:
                task.cancel()
            if self.direct_print is not None and self.direct_print.pane is pane:
                self._cancel_print()
            elif not tasks:
                pane.session.close()

    def move_page(self, delta):
        if self.current:
            self.current.show_page(self.current.page_index0 + delta)

    def _set_page_view(self, mode):
        if self.current and self.actions["goto"].isEnabled():
            self.current.sheet.set_active(mode == "sheet")

    def _go_to_page(self, index):
        if pane := self.current:
            if pane.page_index0 != index:
                pane.show_page(index)

    def _set_zoom(self, scale):
        if self.current and self.current.preview.has_image:
            self.current.zoom_previews("set_zoom", scale)

    def check(self):
        if self.current:
            self.current.recheck()

    def cancel(self):
        if self.direct_print is not None and self.direct_print.pane is self.current:
            self._cancel_print()
            return
        if self.current:
            self.current.task_bar.cancelling_now()
            self.current.set_status("Cancelled")
            self.current.pending.clear()
            self.current.stop_preview_requests()
            self.current.report_target = None
            self.current._interrupt_review("AFP task cancelled.")
            self.current.search_panel.interrupt("AFP search cancelled.")
            self.current._interrupt_page_queries("AFP page lookup cancelled.")
            if self.current.engineering_dialog is not None:
                self.current.engineering_dialog.interrupt("AFP engineering operation cancelled.")
            if not self.current.session.applying_profile():
                self._cancel_profile(self.current)
            self.current.session.cancel()
            for task in self.exports:
                if task.pane is self.current:
                    task.cancel()

    def _cancel_profile(self, pane):
        self._finish_profile(pane, "Profile operation cancelled.")

    def _finish_profile(self, pane, error=None):
        request, pane.profile_request = pane.profile_request, None
        if request:
            if error and request.get("saved"):
                error = "Profile saved to the library. Apply did not complete: " + error
            elif error and request["name"] is not None:
                error = "Profile was not saved or applied: " + error
            if error:
                pane.set_status(error)
            dialog = request.get("dialog")
            if dialog is not None and not sip.isdeleted(dialog):
                dialog.save.setEnabled(True)
                dialog.status.setText(error or "AFP profile saved and applied.")
                if not error:
                    dialog.accept()

    def set_access(self, allowed):
        self._access_allowed = bool(allowed)
        if not allowed:
            self._cancel_batches()
            self._cancel_print()
            for index in range(self.tabs.count()):
                pane = self.tabs.widget(index)
                pane.pending.clear()
                pane.stop_preview_requests()
                pane.report_target = None
                pane._interrupt_review("Sign in again before starting AFP work.")
                pane.search_panel.interrupt("Sign in again before starting AFP work.")
                pane._interrupt_page_queries("Sign in again before starting AFP work.")
                if pane.engineering_dialog is not None:
                    pane.engineering_dialog.reject()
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
        if (pane is None or pane.session.state != "ready" or pane.profile_request is not None
                or pane.close_requested or not self._access_allowed):
            raise ValueError("Wait for the current AFP task to finish.")
        if save_name is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _-]{0,127}", save_name):
            raise ValueError("Use letters, numbers, spaces, underscores or hyphens for the library file name.")
        profile = copy.deepcopy(profile)
        pane.profile_request = {"name": save_name, "overwrite": overwrite, "dialog": dialog, "profile": profile}
        try:
            pane.submit("profile", {"profile": profile, "save": save_name is not None})
        except (ValueError, TypeError):
            self._cancel_profile(pane)
            raise

    def _can_print(self, pane):
        if not (pane and self.start_print_jobs and self.direct_print is None and self._active
                and self._access_allowed and not self.shutting_down and not pane.close_requested
                and not pane.source_changed and pane.session.state in {"ready", "queued", "busy"}):
            return False
        handle = pane.session.handle or {}
        return bool(handle.get("page_count") and not handle.get("diagnostic_only"))

    def print_document(self):
        from dialogs.document_dialogs import PrintOptionsDialog

        pane = self.current
        if not self._can_print(pane):
            return
        options = PrintOptionsDialog(pane.session.handle["page_count"], pane.page_index0, self,
            document_type="AFP", note=f"{pane.session.source.name}\n"
            "Selected AFP pages are rendered at 300 DPI. Paper, tray, sides and copies are controlled "
            "by the print settings and printer driver. AFP FormDef sheet controls are not applied.")
        if self._print_preferences is not None:
            options.banner_sheet.setChecked(self._print_preferences.get_print_profile()["banner_sheet"])
        accepted = options.exec() == QDialog.DialogCode.Accepted
        details = options.details
        options.deleteLater()
        if not accepted or not details or self.current is not pane or not self._can_print(pane):
            return
        if self._print_preferences is not None:
            self._print_preferences.set_print_banner_sheet(details["banner_sheet"])
        task = self.direct_print = DirectPrint(pane, details, self.start_print_jobs, self)
        task.finished.connect(self._print_finished)
        self.sync_actions()
        self.activityChanged.emit()
        task.start()

    def _worker_progress(self, pane, fraction, message):
        task = self.direct_print
        if task is None or task.pane is not pane or task.phase == "render":
            pane.task_bar.progress(fraction, message)
        dialog = pane.engineering_dialog
        if dialog is not None and dialog.waiting and pane.session._request:
            request = pane.session._request
            if request["operation"] == dialog.waiting and request["payload"].get("sequence") == dialog.sequence:
                dialog.status.setText(f"{message} · {fraction:.0%}")

    def _open_engineering(self, tab):
        pane = self.current
        if pane is None or not self.actions["organizer"].isEnabled():
            return
        if pane.engineering_dialog is None:
            from .engineering_ui import EngineeringDialog

            pane.engineering_dialog = EngineeringDialog(pane, table, self._deliver_engineering, pane)
        pane.engineering_dialog.open_tab(tab)

    def _deliver_engineering(self, pane, data, target, dialog):
        from .engineering_output import EngineeringExport

        task = EngineeringExport(pane, data, target, self.supervisor.outputs, dialog.approved, self,
                                 peer=dialog.peer_snapshot())
        self.exports.append(task)
        self._follow_activity(pane)
        task.signals.done.connect(dialog.delivery_finished)
        task.signals.done.connect(self._engineering_finished)
        self.supervisor.pool.start(task)
        self.activityChanged.emit()
        return task

    def _engineering_finished(self, task, error):
        self.exports.remove(task)
        self._follow_activity(task.pane)
        task.signals.deleteLater()
        self._close_finished_pane(task.pane)
        self.sync_actions()
        self.activityChanged.emit()

    def _cancel_print(self):
        if self.direct_print is not None and not self.direct_print.cancel_requested.is_set():
            self.direct_print.cancel()

    def _print_finished(self, task):
        self.direct_print = None
        pane = task.pane
        self._follow_activity(pane)
        task.deleteLater()
        self._close_finished_pane(pane)
        self.sync_actions()
        self.activityChanged.emit()

    def _close_finished_pane(self, pane):
        if (pane.close_requested and not any(other.pane is pane for other in self.exports)
                and (self.direct_print is None or self.direct_print.pane is not pane)):
            pane.session.close()

    def batch_report(self):
        if self.shutting_down or not self._access_allowed:
            return
        if self.batch_dialog is None:
            from .batch_ui import BatchDialog
            self.batch_dialog = BatchDialog(self)
        self.batch_dialog.show()
        self.batch_dialog.raise_()

    def batch_pdf(self):
        if self.shutting_down or not self._access_allowed:
            return
        if self.batch_pdf_dialog is None:
            from .batch_pdf_ui import BatchPdfDialog

            self.batch_pdf_dialog = BatchPdfDialog(self)
        self.batch_pdf_dialog.show()
        self.batch_pdf_dialog.raise_()

    def export_report(self, fmt, *, target=None, overwrite=False):
        pane = self.current
        if (pane is None or pane.session.state != "ready" or pane.report_target is not None
                or pane.profile_request is not None or pane.close_requested or not self._access_allowed):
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
        self._follow_activity(pane)
        task.signals.done.connect(self._export_finished)
        self.supervisor.pool.start(task)
        pane.set_status("Publishing AFP report…")
        self.activityChanged.emit()

    def _export_finished(self, task, error):
        pane = task.pane
        if task in self.exports:
            self.exports.remove(task)
        self._follow_activity(pane)
        request = task.profile_request
        if request is None:
            pane.set_status(error or "AFP report saved: " + task.target.name)
        elif pane.profile_request is request:
            request["saved"] = not error
            if error or pane.close_requested or self.shutting_down or not self._access_allowed:
                self._finish_profile(pane, error or "The document is no longer available.")
            else:
                pane.set_status("Profile saved. Applying to AFP…")
                pane.submit("profile", {"profile": request["profile"]})
        elif not error and not pane.close_requested:
            pane.set_status("Profile saved to the library. Apply was cancelled.")
        task.signals.deleteLater()
        self._close_finished_pane(pane)
        self.sync_actions()
        self.activityChanged.emit()

    def _result(self, pane, operation, data):
        if operation in ENGINEERING_OPERATIONS or data.get("operation") in ENGINEERING_OPERATIONS:
            dialog = pane.engineering_dialog
            if not pane.close_requested and self._active and self._access_allowed and dialog is not None:
                if dialog.receive(operation, data):
                    return
            if operation == "engineering_export":
                from .engineering_output import discard_engineering

                discard_engineering(pane.session.snapshot, data)
        elif operation == "open":
            size = pane.session.snapshot.size
            self.tabs.setTabToolTip(self.tabs.indexOf(pane), f"{pane.session.source.name}\nAFP file size: {size:,} bytes")
        elif operation == "print_pdf_render" or data.get("operation") == "print_pdf_render":
            if self.direct_print is not None and self.direct_print.pane is pane:
                self.direct_print.receive(operation, data)
        elif operation == "report" or (operation == "profile" and "profile_artifact" in data):
            reference = data.get("artifact" if operation == "report" else "profile_artifact")
            if not pane.close_requested:
                if operation == "report" and pane.report_target is not None:
                    target, pane.report_target = pane.report_target, None
                    self._start_export(pane, reference, target["path"], overwrite=target["overwrite"])
                    return
                if operation == "profile" and pane.profile_request is not None:
                    request = pane.profile_request
                    self._start_export(pane, reference, self.profile_directory / (request["name"] + ".json"),
                        overwrite=request["overwrite"], profile_request=request)
                    return
            snapshot = pane.session.snapshot
            discard_export_artifact(snapshot.directory, reference, snapshot.sha256)
        elif pane.close_requested:
            return
        elif operation == "profile":
            self._finish_profile(pane)
            pane.submit("statistics", {})
        elif operation == "error":
            if data.get("operation") == "report":
                pane.report_target = None
            elif data.get("operation") == "profile":
                self._finish_profile(pane, data.get("message", "AFP profile operation failed."))

    def _tab_changed(self, _index):
        self._sync_search_controls()
        self.sync_actions()

    def _sync_search_controls(self):
        panel = self.current.search_panel if self.current else None
        mode = panel.mode if panel else "text"
        with QSignalBlocker(self.search_source), QSignalBlocker(self.search):
            self.search_source.setCurrentIndex(self.search_source.findData(mode))
            self.search.setText(panel.query if panel else "")
        self.search.setPlaceholderText("Find a group or tag…" if mode == "index" else "Find preview text…")

    def _change_search_source(self):
        if self.current:
            self.current.search_panel.set_mode(self.search_source.currentData())
        self._sync_search_controls()

    def _remember_search_query(self, query):
        if self.current:
            self.current.search_panel.query = query

    def search_text(self):
        if not self.current or not self.search.isEnabled():
            return
        panel = self.current.search_panel
        query = self.search.text()
        if query.strip() or panel.mode == "index":
            self.current.show_results(self.current.results.indexOf(panel))
            panel.start(query)

    def focus_search(self):
        if not self.actions["find"].isEnabled():
            return
        if self._title_integrated:
            focus = QApplication.focusWidget()
            if (focus is not None and not self._search_controls.isAncestorOf(focus)
                    and (self.isAncestorOf(focus) or self.toolbar.isAncestorOf(focus))):
                self._search_return_focus = focus
            self._search_requested = not self._inline_search
            self._sync_search_row()
        self.search.setFocus()
        self.search.selectAll()

    def _dismiss_search(self, *, restore_focus=False):
        prior = self._search_return_focus
        self._search_requested = False
        self._search_return_focus = None
        self._sync_search_row()
        if restore_focus:
            if prior is not None and not sip.isdeleted(prior) and prior.isVisible() and prior.isEnabled():
                prior.setFocus()
            elif self.current is not None:
                self.current.preview.setFocus()

    def set_active(self, active, *, reserved_shortcuts=(), shortcut_overrides=None):
        was_active = self._active
        self._active = bool(active)
        if was_active and not self._active:
            for index in range(self.tabs.count()):
                dialog = self.tabs.widget(index).engineering_dialog
                if dialog is not None and (dialog.isVisible() or dialog.waiting or dialog.task):
                    dialog.reject()
        bindings = shortcut_values(shortcut_overrides or {}, reserved_shortcuts) if self._active else {}
        for key, _, default in AFP_COMMANDS:
            action = self.actions[key]
            shortcut = bindings.get(key, "")
            action.setProperty("shortcutWhileEditing", key in {"open", "close", "find"} and shortcut == default)
            action.setShortcut(QKeySequence(shortcut))
        self.sync_actions()

    def _follow_activity(self, pane):
        session = pane.session
        request = session._request or session._queued
        if self.direct_print is not None and self.direct_print.pane is pane:
            pane.task_bar.follow("print", "print")
        elif session.state == "preparing":
            pane.task_bar.follow("preparing", "preparing")
        elif request and session.state in {"queued", "busy"}:
            pane.task_bar.follow(request["request_id"], request["operation"])
        elif any(task.pane is pane for task in self.exports):
            pane.task_bar.follow("publish", "publish")
        else:
            pane.task_bar.follow(None)

    def _sync_status(self, pane):
        if self.current is not pane:
            return
        session = pane.session
        name = session.source.name
        capacity = ""
        details = [name]
        if session.snapshot:
            size = session.snapshot.size
            capacity = QLocale().formattedDataSize(size)
            details.append(f"AFP file size: {size:,} bytes")
        if pane.page_size:
            details.append(f"Page size: {pane.page_size}")
        details.append("Read-only AFP source")
        self.bottom_bar.set_preview_info(name, capacity, "\n".join(details), pane.page_size)
        self.bottom_bar.set_status(pane.task_bar.summary() or pane.status)

    def sync_actions(self):
        pane = self.current
        running = self._active and self._access_allowed and not self.shutting_down
        document = pane is not None and not pane.close_requested
        state = pane.session.state if document else None
        ready = state == "ready"
        handle = (pane.session.handle or {}) if document else {}
        count = handle.get("page_count") or 0
        diagnostic = handle.get("diagnostic_only")
        page = pane.page_index0 if document else 0
        navigable = bool(count and not diagnostic and state in {"ready", "queued", "busy"})
        zoomable = navigable and pane.preview.has_image
        self.tabs.setVisible(pane is not None)
        self.empty.setVisible(pane is None)
        self.bottom_bar.setVisible(pane is not None)
        if not running or pane is not None:
            self.empty.set_drag_active(False)
        # A background tab or a refinement request must not erase a page being typed.
        navigation = (pane, count, page)
        if self._navigation_state != navigation:
            self._navigation_state = navigation
            self.bottom_bar.set_document_info(self.tabs.tabText(self.tabs.currentIndex()), count)
            self.bottom_bar.set_current_page(page)
        self.bottom_bar.set_document_available(running and navigable)
        self.bottom_bar.set_zoom_available(running and zoomable)
        if pane is not None:
            self.bottom_bar.set_layout_mode("sheet" if pane.sheet.active else "logical")
            self._follow_activity(pane)
            self._sync_status(pane)
        if zoomable:
            self.bottom_bar.set_zoom_percent(pane.preview.zoom_percent)
        elif not navigable:
            self.bottom_bar.set_zoom_percent(100)
        self._sync_panels()
        enabled = {
            "open": True,
            "resource_manager": ready and not diagnostic and bool(handle.get("native_engineering")),
            "organizer": ready and not diagnostic and bool(handle.get("native_engineering")),
            "print": self._can_print(pane),
            "batch_report": True,
            "batch_pdf": True,
            "close": document,
            "cancel": document and (state in {"preparing", "queued", "busy"}
                or self.direct_print is not None and self.direct_print.pane is pane
                or any(task.pane is pane for task in self.exports)),
            "pages": document,
            "inspector": document,
            "results": document,
            "previous": navigable and page > 0,
            "next": navigable and page < count - 1,
            "first": navigable and page > 0,
            "last": navigable and page < count - 1,
            "goto": navigable,
            "find": navigable,
            "page_media": navigable,
            "preview_findings": zoomable,
            "capture": navigable and pane.capture_view.has_image,
            "fit_width": zoomable,
            "fit": zoomable,
            "actual_size": zoomable,
            "zoom_out": zoomable,
            "zoom_in": zoomable,
            "tab_next": self.tabs.count() > 1,
            "tab_previous": self.tabs.count() > 1,
        }
        for key, action in self.actions.items():
            enabled_by_profile = key not in {"check", "profiles", "csv", "xlsx"} or not document or pane.profile_request is None
            action.setEnabled(running and enabled_by_profile and enabled.get(key, ready and not diagnostic))
        self.tools_button.setEnabled(running)
        self._sync_batch_actions()
        self.search.setEnabled(self.actions["find"].isEnabled())
        self.search_source.setEnabled(self.search.isEnabled())
        if (self._search_requested or self._search_return_focus is not None) and not self.search.isEnabled():
            self._dismiss_search()

    def commands(self):
        commands = []
        for key, _, default in AFP_COMMANDS:
            action = self.actions[key]
            commands.append(Command("afp." + key, action.text(), action.shortcut().toString(), "AFP Studio",
                                    action.trigger, action.isEnabled, default_shortcut=default, scope="afp"))
        return commands

    def _batch_busy(self):
        return any(dialog is not None and dialog.job.busy for dialog in (self.batch_dialog, self.batch_pdf_dialog))

    def _sync_batch_actions(self):
        running = self._active and self._access_allowed and not self.shutting_down
        active = 0
        for key, dialog in (("cancel_batch_pdf", self.batch_pdf_dialog), ("cancel_batch_report", self.batch_dialog)):
            busy = dialog is not None and dialog.job.busy
            active += int(busy)
            self.actions[key].setVisible(busy)
            self.actions[key].setEnabled(running and busy)
        title = f"Batch ({active})" if active else "Batch"
        self.batch_button.setText(title)
        self.batch_menu.setTitle(title)
        self.batch_button.setToolTip(f"{active} AFP batch jobs running" if active else "AFP batch tools")
        self.batch_button.setEnabled(running)

    @staticmethod
    def _cancel_batch(dialog):
        if dialog is not None:
            dialog.job.cancel()

    def _cancel_batches(self):
        for dialog in (self.batch_dialog, self.batch_pdf_dialog):
            self._cancel_batch(dialog)

    def is_busy(self):
        return self._batch_busy() or bool(self.exports) or self.direct_print is not None or any(
            session.state in {"preparing", "queued", "busy", "closing"} for session in self.supervisor.sessions)

    def confirm_exit(self):
        if not self.is_busy():
            return True
        return QMessageBox.question(self, "Close AFP Studio", "AFP tasks are running. Cancel them and exit?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes

    def shutdown(self):
        self.shutting_down = self.supervisor.closing = True
        self.sync_actions()
        self._cancel_batches()
        for index in reversed(range(self.tabs.count())):
            self.close_tab(index)
        return not self.supervisor.sessions and not self.exports and self.direct_print is None and not self._batch_busy()
