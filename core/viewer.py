"""Modern PyQt6 main window for PDFDocuEdit Pro."""

from __future__ import annotations

import base64
import os
import shutil
import sys
import tempfile
import textwrap
import uuid
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path
from time import perf_counter

import pymupdf as fitz
from PyQt6.QtCore import (
    QBuffer,
    QByteArray,
    QEvent,
    QIODevice,
    QPoint,
    QRectF,
    Qt,
    QThreadPool,
    QTimer,
)
from PyQt6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QImage,
    QKeySequence,
    QPainter,
    QPen,
    QShortcut,
)
from PyQt6.QtPrintSupport import QPrintDialog, QPrinter, QPrinterInfo
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.analysis import (
    AnalysisRequest,
    Finding,
    FindingSource,
    InspectionReport,
    Severity,
    ValidationStatus,
    inspect_and_analyze,
)
from core.annotation_io import (
    export_annotation_summary,
    export_annotations_json,
    import_annotations_json,
)
from core.annotations import (
    AnnotationOp,
    AnnotationStyle,
    AnnotationValidationError,
    add_watermark_image,
    add_watermark_text,
    apply_annotation,
    apply_redaction_marks,
    list_document_annotations,
    recalibrate_measurements,
    remove_annotation,
    update_annotation,
    update_annotation_geometry,
    update_annotation_text,
    update_saved_measurement,
    validate_annotation_op,
)
from core.capabilities import CapabilityId, detect_capabilities, refresh_capabilities
from core.commands import Command
from core.diagnostics import log_failure, log_lifecycle
from core.file_association import (
    is_default_app,
    is_installed,
    open_default_apps_settings,
    register_default_app,
)
from core.font_inspector import inspect_font_at
from core.measurement import (
    calibrated_factor,
    distance_mm,
    format_distance,
    saved_measurements,
    valid_factor,
)
from core.ocr import OCRMode, OCRResult, run_ocr
from core.overlay import OverlayFileResult
from core.pdf_engine import (
    DOCUMENT_LOCK,
    PdfEngine,
    PdfInvalidPassword,
    PdfPasswordRequired,
    parse_page_range,
    search_pdf_file,
)
from core.performance import LARGE_DOCUMENT_PAGES, PerformanceTrace
from core.platform_service import PlatformService
from core.printing import PrintJob, PrintRenderSettings, render_page_image
from core.reader_lifetime import after_readers
from core.redaction_images import redaction_spot_image_count
from core.resources import APP_VERSION, COPYRIGHT_NOTICE
from core.settings import SettingsManager
from core.tasks import FunctionTask, TaskCancelled
from core.tools import (
    compress_pdfs,
    convert_office_files,
    convert_pdf_to_word,
    convert_postscript,
    convert_postscript_files,
    create_page_count_report,
    decrypt_pdf_file,
    encrypt_pdf_file,
    merge_spreadsheets,
    overlay_pdfs,
    scan_barcodes_batch,
    text_files_to_pdfs,
)
from core.undo import UndoStack
from core.verapdf import validate_with_verapdf
from dialogs.annotation_dialogs import WatermarkDialog
from dialogs.barcode_dialogs import BarcodeResultsDialog, BarcodeScanDialog
from dialogs.base import ask_password, remember_save_directory, start_in_save_directory
from dialogs.batch_print_dialog import BatchPrintDialog
from dialogs.batch_tools import CompressionDialog, OverlayDialog
from dialogs.conversion_dialogs import (
    OfficeConversionDialog,
    PostScriptConversionDialog,
    TextConversionDialog,
)
from dialogs.data_dialogs import PageCountReportDialog, SpreadsheetMergeDialog
from dialogs.document_dialogs import PrintOptionsDialog, VisualOrganizerDialog
from dialogs.ocr_dialog import OCRDialog, OCRTextResultDialog
from dialogs.overlay_tool import OverlayResultsDialog
from dialogs.page_operations import InsertPagesDialog, PageSelectionDialog, SplitDialog
from dialogs.readme_dialog import ReadmeDialog
from dialogs.search_open_dialog import SearchOpenDialog
from dialogs.security_dialogs import DecryptDialog, EncryptDialog
from dialogs.shortcuts_dialog import ShortcutsDialog
from dialogs.undo_history_dialog import UndoHistoryDialog
from styles.components import global_style
from styles.theme import ThemeMode, apply_theme, set_application_stylesheet
from ui.bottom_bar import BottomBar
from ui.command_bar import CommandBar
from ui.command_palette import CommandPalette
from ui.context_panel import ContextPanel
from ui.deep_search_dialog import OPEN_CURRENT, OPEN_NEW_TAB, DeepSearchDialog
from ui.diagnostics_dialog import DiagnosticsDialog, PreferencesDialog
from ui.document_session import DocumentSession
from ui.form_mode import FormChoiceEditor, FormDraft, FormMultilineEditor
from ui.icons import clear_icon_cache
from ui.infobar import InfoBar
from ui.mutation_controller import MutationController
from ui.page_overlay import InlineTextEditor
from ui.print_controller import PrintController
from ui.side_panel import SHORTCUT_HINTS, SidePanel
from ui.task_bar import TaskBar
from ui.window_chrome import FramelessResizeHandles, request_system_rounded_corners
from ui.workspace import DocumentWorkspace


def _prepare_pdf_engine(
    path: str,
    password: str | None = None,
    *, progress=None, is_cancelled=None, cache_config=None,
) -> tuple[str, PdfEngine | str | None]:
    """Prepare an independent engine without blocking the GUI thread."""
    engine = PdfEngine()
    try:
        suffix = Path(path).suffix.casefold()
        if suffix in {".ps", ".eps"}:
            from core.capabilities import _postscript_capability
            from core.postscript_cache import cache_from_config
            from core.postscript_open import open_postscript_engine
            capability = _postscript_capability()
            if not capability.available:
                raise ValueError(capability.reason + " " + capability.guidance)
            engine = open_postscript_engine(path, capability.path, cache=cache_from_config(cache_config),
                                            progress=progress, is_cancelled=is_cancelled)
        elif suffix == ".pdf":
            engine.open(path, password)
        else:
            raise ValueError("Choose a PDF, PostScript, or EPS file.")
    except TaskCancelled:
        engine.close()
        raise
    except PdfPasswordRequired:
        engine.close()
        return ("password_required", None)
    except PdfInvalidPassword:
        engine.close()
        return ("invalid_password", None)
    except Exception as exc:
        log_failure('viewer._prepare_pdf_engine: fallback after failure', 10)
        engine.close()
        return ("error", str(exc) or exc.__class__.__name__)
    return ("ok", engine)


def _dispose_prepared_pdf(result):
    if isinstance(result, tuple) and len(result) == 2 and isinstance(result[1], PdfEngine):
        result[1].close()


def _perform_document_analysis(
    source_path: str,
    document_id: str,
    revision: int,
    request: AnalysisRequest,
    *,
    progress=None,
    is_cancelled=None,
) -> InspectionReport:
    """Compose deterministic inspection with optional formal validation."""

    report = inspect_and_analyze(
        source_path,
        document_id,
        revision,
        request,
        progress=progress,
        is_cancelled=is_cancelled,
    )
    if request.standard_profile and not (is_cancelled and is_cancelled()):
        if progress:
            progress(0, 0, "Running veraPDF formal validation")
        validation = validate_with_verapdf(
            source_path,
            request.standard_profile,
            configured_path=request.verapdf_path,
            is_cancelled=is_cancelled,
        )
        report.standard_profile = request.standard_profile
        report.validation_summary = validation.summary
        report.standard_raw_xml = validation.raw_xml
        validation_status = (
            validation.summary.status
            if validation.summary
            else ValidationStatus.ERROR
        )
        if validation_status == ValidationStatus.PASS:
            report.standard_status = "Passed"
        elif validation_status == ValidationStatus.FAIL:
            unique_rules = (
                validation.summary.failed_rule_count
                if validation.summary
                else len(validation.findings)
            )
            report.standard_status = (
                f"Failed  -  {unique_rules} unique rule failure"
                f"{'s' if unique_rules != 1 else ''}"
            )
        elif validation_status == ValidationStatus.VALIDATOR_UNAVAILABLE:
            report.standard_status = "Validator unavailable"
        else:
            report.standard_status = "Error during validation"
        report.finding_set.findings.extend(validation.findings)
        report.finding_set.normalize()
        if validation.compliant is None and validation.message:
            unavailable = (
                validation_status == ValidationStatus.VALIDATOR_UNAVAILABLE
            )
            report.finding_set.findings.append(
                Finding(
                    FindingSource.STANDARD,
                    "verapdf.unavailable" if unavailable else "verapdf.error",
                    Severity.WARNING,
                    None,
                    (
                        "PDF/A validation engine is unavailable."
                        if unavailable
                        else "PDF/A validation could not be completed."
                    ),
                    validation.message,
                    category="PDF/A Compliance",
                )
            )
    return report


class PDFViewer(QMainWindow):
    def __init__(self, initial_path: str | None = None, *, pdf_only=False, document_windows=None):
        self._startup_trace = PerformanceTrace("startup")
        super().__init__()
        self._integrated_chrome = os.name == "nt"
        self._rounded_corner_hwnd = 0
        if self._integrated_chrome:
            self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        with self._startup_trace.span("settings"):
            self.settings = SettingsManager()
        self._pdf_only_window = pdf_only
        if pdf_only:
            # closeEvent accepts only after workers/readers are safely closed.
            # Release a retired secondary widget tree instead of retaining it
            # for later application-wide theme repolish.
            self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._window_closed = False
        self._window_exit_approved = False
        self._sessions: list[DocumentSession] = []
        self._session: DocumentSession | None = None
        self._idle_engine = PdfEngine()
        self._mutation_controller = MutationController(self)
        self._last_context_key: str | None = None
        self._tasks: set[FunctionTask] = set()
        self._search_tasks: dict[int, FunctionTask] = {}
        self._pending_searches: dict[int, tuple] = {}
        self._search_generations: dict[int, int] = {}
        self._child_windows: list[PDFViewer] = []
        self._task_had_error = False
        self._closing = False
        self._printing = False
        self._queued_open_paths: list[tuple[str, str | None, DocumentSession | None, float]] = []
        self._open_queue_scheduled = False
        self._open_activity_owner = object()
        self._queued_open_status = "Ready"
        self._thread_pool = QThreadPool.globalInstance()
        with self._startup_trace.span("main_window"):
            self._init_ui()
        from ui.close_lifecycle import CloseLifecycle
        self._close_lifecycle = CloseLifecycle(self)
        with self._startup_trace.span("restore_window"):
            self._restore_window_state()
        with self._startup_trace.span("theme"):
            self._apply_theme(self.settings.get_theme())
        from ui.document_windows import DocumentWindows
        self.document_windows = document_windows or DocumentWindows(self)
        self.document_windows.register(self)
        if initial_path:
            self.queue_open_files([initial_path])

    # --- compatibility accessors (current session) ----------------------
    @property
    def engine(self) -> PdfEngine:
        """The current session's engine, or an idle engine when none is open."""
        return self._session.engine if self._session else self._idle_engine

    @property
    def _display_path(self) -> Path | None:
        return self._session.display_path if self._session else None

    @_display_path.setter
    def _display_path(self, value: Path | None) -> None:
        if self._session:
            self._session.display_path = value

    @property
    def _page(self) -> int:
        return self._session.page if self._session else 0

    @_page.setter
    def _page(self, value: int) -> None:
        if self._session:
            self._session.page = value

    @property
    def _undo_stack(self) -> UndoStack | None:
        return self._session.undo_stack if self._session else None

    # --- UI construction -------------------------------------------------
    def _init_ui(self) -> None:
        self.setWindowTitle("PDFDocuEdit Pro")
        app = QApplication.instance()
        if isinstance(app, QApplication) and not app.windowIcon().isNull():
            self.setWindowIcon(app.windowIcon())
        self.setMinimumSize(640, 400)
        self.setAcceptDrops(True)

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.command_bar = CommandBar(self.settings.get_theme())
        layout.addWidget(self.command_bar)
        self.task_bar = TaskBar()
        layout.addWidget(self.task_bar)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(1)
        self.side_panel = SidePanel(
            bool(self.settings.get("left_panel_collapsed", False)),
            bool(self.settings.get("animations_enabled", True)),
        )
        self.workspace = DocumentWorkspace(
            self.settings.recent_files(),
            recent_info=self.settings.get("recent_file_info", {}),
            animations_enabled=bool(self.settings.get("animations_enabled", True)),
        )
        self.info_bar = InfoBar(root)
        self.info_bar.set_overlay_anchor(self.workspace)
        self.context_panel = ContextPanel()
        self.context_panel.hide()
        self.splitter.addWidget(self.side_panel)
        self.splitter.addWidget(self.workspace)
        self.splitter.addWidget(self.context_panel)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 0)
        self.splitter.setCollapsible(1, False)
        self.side_panel.set_collapsed(self.side_panel.is_collapsed(), animate=False)
        layout.addWidget(self.splitter, 1)

        self.bottom_bar = BottomBar()
        layout.addWidget(self.bottom_bar)
        self._registered_shortcut_actions: list[QAction] = []
        self._command_action_map: dict[str, QAction] = {}
        self._command_shortcuts: list[QShortcut] = []
        self._build_menu_bar()
        self.command_bar.set_application_menu(self.menuBar())
        self.command_bar.set_integrated_chrome(self._integrated_chrome)
        if self._integrated_chrome:
            self.menuBar().hide()

        self._connect_signals()
        self._load_custom_stamps()
        self._commands: list[Command] = []
        self._build_command_registry()
        self._install_shortcuts()
        from composition.enabled import is_enabled
        if is_enabled() and not self._pdf_only_window:
            from ui.workspace_mode_controller import WorkspaceModeController
            self._mode_controller = WorkspaceModeController(self, layout)
        self._set_motion_enabled(bool(self.settings.get("animations_enabled", True)))
        self._set_document_available(False)
        self._resize_handles = (
            FramelessResizeHandles(self) if self._integrated_chrome else None
        )

    def _build_menu_bar(self) -> None:
        menu = self.menuBar()
        menu.setNativeMenuBar(True)
        file_menu = menu.addMenu("&File")
        self.open_action = self._action(
            "Open…", QKeySequence.StandardKey.Open, self._open_dialog
        , command_id='open')
        self.search_open_action = self._action(
            "Search and Open PDF…", "Ctrl+Shift+O", self._search_and_open
        , command_id='search_open')
        self.save_action = self._action(
            "Save", QKeySequence.StandardKey.Save, self.save_file
        , command_id='save')
        self.save_as_action = self._action(
            "Save As…", QKeySequence.StandardKey.SaveAs, self.save_as_file
        , command_id='save_as')
        self.print_action = self._action(
            "Print…", QKeySequence.StandardKey.Print, self.print_pdf
        , command_id='print')
        self.close_action = self._action(
            "Close Document", "Ctrl+W", self.close_document
        , command_id='close')
        file_menu.addAction(self.open_action)
        self.open_postscript_action = self._action(
            "Open PostScript…", None, self._open_postscript
        , command_id='open_postscript')
        file_menu.addAction(self.open_postscript_action)
        file_menu.addAction(self.search_open_action)
        file_menu.addSeparator()
        self.save_all_action = self._action("Save All", None, self.save_all_files, command_id='save_all')
        for action in (self.save_action, self.save_as_action, self.save_all_action):
            file_menu.addAction(action)
        file_menu.addSeparator()
        self.encrypt_action = self._action("Encrypt PDF…", None, self._encrypt_pdf, command_id='encrypt')
        self.decrypt_action = self._action("Decrypt PDF…", None, self._decrypt_pdf, command_id='decrypt')
        file_menu.addAction(self.encrypt_action)
        file_menu.addAction(self.decrypt_action)
        file_menu.addSeparator()
        file_menu.addAction(self.print_action)
        file_menu.addSeparator()
        file_menu.addAction(self.close_action)
        file_menu.addSeparator()
        file_menu.addAction(self._action("Quit", "Ctrl+Q", self.close, command_id='quit'))

        edit_menu = menu.addMenu("&Edit")
        self.undo_action = self._action("Undo", "Ctrl+Z", self._undo, command_id='undo')
        self.redo_action = self._action("Redo", "Ctrl+Y", self._redo, command_id='redo')
        self.redo_action.setShortcuts(
            [QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")]
        )
        self.undo_action.setEnabled(False)
        self.redo_action.setEnabled(False)
        edit_menu.addAction(self.undo_action)
        edit_menu.addAction(self.redo_action)
        edit_menu.addSeparator()
        self.find_action = self._action(
            "Search…", QKeySequence.StandardKey.Find, self.search_document
        , command_id='search')
        edit_menu.addAction(self.find_action)
        edit_menu.addSeparator()
        self.rotate_action = self._action(
            "Rotate Pages…", "F6", lambda: self._show_context("rotate")
        , command_id='rotate')
        self.insert_action = self._action(
            "Insert Pages…", "F7", self._insert_pages_dialog
        , command_id='insert')
        self.delete_action = self._action(
            "Delete Pages…", "F8", self._delete_pages_dialog
        , command_id='delete')
        self.extract_action = self._action(
            "Extract Pages…", "F9", self._extract_pages_dialog
        , command_id='extract')
        self.split_pages_action = self._action("Split PDF…", "F10", self._split_dialog, command_id='split')
        edit_menu.addAction(self.rotate_action)
        edit_menu.addAction(self.insert_action)
        edit_menu.addAction(self.delete_action)
        edit_menu.addAction(self.extract_action)
        edit_menu.addAction(self.split_pages_action)
        edit_menu.addSeparator()
        self.undo_history_action = self._action(
            "Undo History…", None, self._show_undo_history
        , command_id='undo_history')
        edit_menu.addAction(self.undo_history_action)

        tools_menu = menu.addMenu("&Tools")
        from composition.enabled import is_enabled
        if is_enabled():
            designer_action = self._action(
                "Document Designer…", None, self._open_composition, command_id="document_designer")
            tools_menu.addAction(designer_action)
            self.command_bar.set_designer_action(designer_action)
            tools_menu.addSeparator()

        for label, key in (
            ("Merge PDFs…", "merge"),
            ("Compress PDF…", "compress"),
            ("PDF Production Tools…", "pdf_production"),
            ("Flatten PDF…", "flatten"),
            ("Font Preflight / Safe Embed Fonts…", "font_preflight"),
            ("PDF Repair / Production Normalise…", "pdf_repair"),
            ("Deep Search…", "deep_search"),
            ("Page Count Report…", "page_report"),
            ("External Tools & Diagnostics…", "diagnostics"),
        ):
            tools_menu.addAction(
                self._action(
                    label,
                    None,
                    lambda _checked=False, value=key: self._tool_requested(value),
                 command_id=key)
            )

        view_menu = menu.addMenu("&View")
        view_menu.addAction(
            self._action("Toggle Tools Panel", "Ctrl+\\", self._toggle_side_panel, command_id='toggle_tools')
        )
        view_menu.addAction(
            self._action("Toggle Context Panel", "Ctrl+.", self._toggle_context_panel, command_id='toggle_context')
        )
        view_menu.addAction(
            self._action("Toggle Page Thumbnails", "Ctrl+T", self._toggle_thumbnails, command_id='toggle_thumbnails')
        )
        view_menu.addSeparator()
        view_menu.addAction(
            self._action(
                "Show Outline Panel", None, lambda: self._show_nav_tab("outline")
            , command_id='nav_outline')
        )
        view_menu.addAction(self._action("Go to Page Label…", None, self._goto_page_label, command_id="goto_page_label"))
        view_menu.addAction(self._action("Show Layers Panel", None, lambda: self._show_nav_tab("layers"), command_id="nav_layers"))
        view_menu.addAction(
            self._action(
                "Show Bookmarks Panel", None, lambda: self._show_nav_tab("bookmarks")
            , command_id='nav_bookmarks')
        )
        view_menu.addAction(
            self._action(
                "Show Search Panel", None, lambda: self._show_nav_tab("search")
            , command_id='nav_search')
        )
        view_menu.addSeparator()

        layout_menu = view_menu.addMenu("Page Layout")
        self.layout_group = QActionGroup(self)
        self.layout_group.setExclusive(True)
        self._layout_actions: list[QAction] = []
        for label, shortcut, mode in (
            ("Single Page", "Ctrl+1", "single"),
            ("Continuous Pages", "Ctrl+2", "continuous"),
            ("Facing Pages", "Ctrl+3", "facing"),
        ):
            from ui.shortcut_bindings import CommandAction
            action = CommandAction(label, self)
            action.setCheckable(True)
            action.setShortcut(shortcut)
            action.setData(mode)
            action.setProperty("commandId", "view_" + mode)
            action.setProperty("shortcutBaseLabel", label)
            action.setProperty("shortcutDefault", shortcut)
            self._registered_shortcut_actions.append(action)
            action.triggered.connect(
                lambda _checked=False, value=mode: self._set_layout_mode(value)
            )
            self.layout_group.addAction(action)
            self._layout_actions.append(action)
            layout_menu.addAction(action)
        self._layout_actions[0].setChecked(True)

        self.fit_width_action = self._action(
            "Fit Page Width", "Ctrl+0", self._canvas_call("fit_width")
        , command_id='fit_width')
        self.fit_page_action = self._action(
            "Fit Whole Page", "Ctrl+9", self._canvas_call("fit_page")
        , command_id='fit_page')
        self.actual_size_action = self._action(
            "Actual Size", "Ctrl+8", self._canvas_call("actual_size")
        , command_id='actual_size')
        view_menu.addAction(self.fit_width_action)
        view_menu.addAction(self.fit_page_action)
        view_menu.addAction(self.actual_size_action)
        view_menu.addSeparator()

        tool_menu = view_menu.addMenu("Canvas Tool")
        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusive(True)
        self._tool_actions: list[QAction] = []
        for label, mode in (
            ("Browse", "browse"),
            ("Hand (drag to pan)", "hand"),
            ("Select Text", "select"),
            ("Magnifier", "magnifier"),
            ("Measure Distance", "measure"),
        ):
            from ui.shortcut_bindings import CommandAction
            action = CommandAction(label, self)
            action.setCheckable(True)
            action.setData(mode)
            action.setProperty("commandId", "tool_" + mode)
            action.setProperty("shortcutBaseLabel", label)
            action.setProperty("shortcutDefault", "")
            self._registered_shortcut_actions.append(action)
            action.triggered.connect(
                lambda _checked=False, value=mode: self._set_canvas_tool(value)
            )
            self.tool_group.addAction(action)
            self._tool_actions.append(action)
            tool_menu.addAction(action)
        self._tool_actions[0].setChecked(True)

        self.show_labels_action = QAction("Show Page Labels", self)
        self.show_labels_action.setCheckable(True)
        self.show_labels_action.setChecked(True)
        self.show_labels_action.triggered.connect(
            lambda checked: self._set_captions(checked)
        )
        view_menu.addAction(self.show_labels_action)

        self.split_action = QAction("Split View (two panes)", self)
        self.split_action.setCheckable(True)
        self.split_action.triggered.connect(self._toggle_split_view)
        view_menu.addAction(self.split_action)
        split_options = view_menu.addMenu("Split View Options")
        self.split_orientation_group = QActionGroup(self)
        self.split_orientation_group.setExclusive(True)
        self._split_orientation_actions: list[QAction] = []
        for label, value in (
            ("Side by side", "horizontal"),
            ("Stacked", "vertical"),
        ):
            from ui.shortcut_bindings import CommandAction
            action = CommandAction(label, self)
            action.setCheckable(True)
            action.setData(value)
            action.setChecked(
                value == str(self.settings.get("split_orientation", "horizontal"))
            )
            action.triggered.connect(
                lambda _checked=False, orientation=value: (
                    self._set_split_orientation(orientation)
                )
            )
            self.split_orientation_group.addAction(action)
            self._split_orientation_actions.append(action)
            split_options.addAction(action)
        self.split_sync_page_action = QAction("Synchronise page", self)
        self.split_sync_page_action.setCheckable(True)
        self.split_sync_page_action.setChecked(
            bool(self.settings.get("split_sync_page", False))
        )
        self.split_sync_page_action.triggered.connect(self._set_split_sync_page)
        split_options.addAction(self.split_sync_page_action)
        self.split_sync_zoom_action = QAction("Synchronise zoom", self)
        self.split_sync_zoom_action.setCheckable(True)
        self.split_sync_zoom_action.setChecked(
            bool(self.settings.get("split_sync_zoom", False))
        )
        self.split_sync_zoom_action.triggered.connect(self._set_split_sync_zoom)
        split_options.addAction(self.split_sync_zoom_action)
        split_options.addSeparator()
        self.split_reset_action = QAction("Reset panes to 50/50", self)
        self.split_reset_action.triggered.connect(self._reset_split_sizes)
        split_options.addAction(self.split_reset_action)
        self.split_open_document_action = QAction("Open comparison PDF…", self)
        self.split_open_document_action.triggered.connect(
            lambda: self._open_split_document(self._session)
            if self._session is not None
            else None
        )
        split_options.addAction(self.split_open_document_action)

        self.zoom_in_action = self._action(
            "Zoom In", "Ctrl+=", self._canvas_call("zoom_in")
        , command_id='zoom_in')
        self.zoom_out_action = self._action(
            "Zoom Out", "Ctrl+-", self._canvas_call("zoom_out")
        , command_id='zoom_out')
        view_menu.addAction(self.zoom_in_action)
        view_menu.addAction(self.zoom_out_action)
        view_menu.addSeparator()
        view_menu.addAction(
            self._action("Toggle Full Screen", "F11", self._toggle_fullscreen, command_id='full_screen')
        )

        navigate_menu = menu.addMenu("&Navigate")
        navigate_menu.addAction(
            self._action("Previous Page", "Ctrl+Left", self.previous_page, command_id='prev_page')
        )
        navigate_menu.addAction(self._action("Next Page", "Ctrl+Right", self.next_page, command_id='next_page'))
        navigate_menu.addAction(
            self._action("First Page", "Home", self._goto_first_page, command_id='first_page')
        )
        navigate_menu.addAction(self._action("Last Page", "End", self._goto_last_page, command_id='last_page'))

        help_menu = menu.addMenu("&Help")
        help_menu.addAction(self._action("Check for Updates…", None, self._check_for_updates, command_id='check_updates'))
        help_menu.addAction(self._action("README", None, self._show_readme, command_id='readme'))
        help_menu.addAction(
            self._action("Command Palette…", "Ctrl+K", self._show_command_palette, command_id='command_palette')
        )
        help_menu.addAction(
            self._action("Keyboard Shortcuts", "Ctrl+/", self._show_shortcuts, command_id='shortcuts')
        )
        help_menu.addSeparator()
        help_menu.addAction(
            self._action("Set as Default App…", None, self._set_default_app, command_id='default_app')
        )
        help_menu.addSeparator()
        help_menu.addAction(
            self._action("About PDFDocuEdit Pro", None, self.show_about, command_id='about')
        )

    def _action(self, label: str, shortcut, callback: Callable, *, command_id: str | None = None) -> QAction:
        from ui.shortcut_bindings import CommandAction
        action = CommandAction(label, self)
        action.setProperty("commandId", command_id)
        if shortcut:
            action.setShortcut(shortcut)
        action.setProperty("shortcutBaseLabel", label)
        action.setProperty(
            "shortcutDefault",
            action.shortcut().toString(QKeySequence.SequenceFormat.PortableText),
        )
        self._registered_shortcut_actions.append(action)
        action.triggered.connect(callback)
        return action

    def _connect_signals(self) -> None:
        command = self.command_bar
        command.panelToggled.connect(self._toggle_side_panel)
        command.openClicked.connect(lambda: self._workspace_command("open", self._open_dialog))
        command.saveClicked.connect(lambda: self._workspace_command("save", self.save_file))
        command.saveAsClicked.connect(lambda: self._workspace_command("save_as", self.save_as_file))
        command.searchClicked.connect(self.search_document)
        command.printClicked.connect(self.print_pdf)
        command.undoClicked.connect(lambda: self._workspace_command("undo", self._undo))
        command.redoClicked.connect(lambda: self._workspace_command("redo", self._redo))
        command.diagnosticsClicked.connect(lambda: self._tool_requested("diagnostics"))
        command.preferencesClicked.connect(self.show_preferences)
        command.aboutClicked.connect(self.show_about)
        command.themeChanged.connect(self._theme_changed)
        command.canvasToolChanged.connect(self._set_canvas_tool)
        command.commandRequested.connect(self._command_bar_requested)
        command.minimizeRequested.connect(self.showMinimized)
        command.maximizeRestoreRequested.connect(self._toggle_maximize_restore)
        command.closeRequested.connect(self.close)
        self.side_panel.toolRequested.connect(self._tool_requested)
        self.side_panel.collapsedChanged.connect(self._side_panel_state_changed)
        self.workspace._empty.toolRequested.connect(self._welcome_tool)
        self.context_panel.annotationScanRequested.connect(self._scan_annotations)
        self.workspace.openRequested.connect(self._open_dialog)
        self.workspace.fileDropped.connect(self._file_dropped)
        self.workspace.missingRecentRequested.connect(self._recover_recent_file)
        self.workspace.extraFilesDropped.connect(self._add_extra_dropped_files)
        self.workspace.tabCloseRequested.connect(self._on_tab_close_requested)
        self.workspace.tabCloseOthersRequested.connect(self._close_other_tabs)
        self.workspace.tabCloseAllRequested.connect(self._close_all_tabs)
        self.workspace.tabChanged.connect(self._on_tab_changed)
        self.bottom_bar.prevClicked.connect(self.previous_page)
        self.bottom_bar.nextClicked.connect(self.next_page)
        self.bottom_bar.gotoClicked.connect(self.goto_page)
        self.bottom_bar.zoomInClicked.connect(self._canvas_call("zoom_in"))
        self.bottom_bar.zoomOutClicked.connect(self._canvas_call("zoom_out"))
        self.bottom_bar.fitWidthClicked.connect(self._canvas_call("fit_width"))
        self.bottom_bar.fitPageClicked.connect(self._canvas_call("fit_page"))
        self.bottom_bar.actualSizeClicked.connect(self._canvas_call("actual_size"))
        self.bottom_bar.layoutChanged.connect(self._set_layout_mode)
        self.bottom_bar.rotateCurrentRequested.connect(self._rotate_current)
        self.bottom_bar.rotatePagesRequested.connect(
            lambda: self._show_context("rotate")
        )
        self.bottom_bar.rotateBoxRequested.connect(self._rotate_box_pages)
        self.bottom_bar.zoomSet.connect(self._canvas_zoom_set)
        self.bottom_bar.zoomSliderChanged.connect(self._zoom_slider_set)
        self.context_panel.annotationStyleChanged.connect(self._set_annot_style)
        self.context_panel.editAnnotationRequested.connect(self._edit_annotation)
        self.context_panel.annotationColorChanged.connect(self._set_annot_color)
        self.context_panel.annotationWidthChanged.connect(self._set_annot_width)
        self.context_panel.stampKindChanged.connect(self._set_stamp_kind)
        self.context_panel.stampImageChanged.connect(self._set_stamp_image)
        self.context_panel.customStampAddRequested.connect(self._add_custom_stamp)
        self.context_panel.customTextStampAddRequested.connect(
            self._add_custom_text_stamp
        )
        self.context_panel.customStampRemoveRequested.connect(
            self._remove_custom_stamp
        )
        self.context_panel.imagePathChanged.connect(self._set_annot_image)
        self.context_panel.removeAnnotationRequested.connect(
            self._handle_remove_annotation
        )
        self.context_panel.applyRedactionsRequested.connect(self._apply_redactions)
        self.context_panel.annotationSelected.connect(self._select_annotation)
        self.context_panel.exportAnnotationsRequested.connect(self._export_annotations)
        self.context_panel.importAnnotationsRequested.connect(self._import_annotations)
        self.context_panel.exportAnnotationSummaryRequested.connect(
            self._export_annotation_summary
        )
        self.context_panel.flattenAnnotationsRequested.connect(
            self._flatten_annotations
        )
        self.context_panel.fontStyleApplyRequested.connect(
            self._apply_inspected_font
        )
        self.context_panel.fontNameCopyRequested.connect(
            self._copy_inspected_font_name
        )
        self.context_panel.closed.connect(self._hide_context)
        self.context_panel.rotateRequested.connect(self._rotate_pages)
        form_panel = self.context_panel.form_panel
        form_panel.fieldSelected.connect(self._form_select_field)
        form_panel.applyRequested.connect(self._apply_form_draft)
        form_panel.discardRequested.connect(self._discard_form_draft)
        form_panel.previewRequested.connect(self._refresh_form_preview)
        form_panel.reloadRequested.connect(self._reload_form_draft)
        self.context_panel.deleteRequested.connect(self._delete_pages)
        self.context_panel.extractRequested.connect(self._extract_pages)
        self.context_panel.splitRequested.connect(self._split_pdf)
        self.context_panel.insertRequested.connect(self._insert_pages)
        self.context_panel.orderRequested.connect(self._order_pages)
        self.task_bar.cancelRequested.connect(self._cancel_tasks)

    # --- Sessions and tabs ------------------------------------------------
    def _create_session(self) -> DocumentSession:
        session = DocumentSession(
            animations_enabled=bool(self.settings.get("animations_enabled", True)),
            parent=self,
        )
        session.set_split_orientation(
            str(self.settings.get("split_orientation", "horizontal"))
        )
        session.set_split_sync(
            page=bool(self.settings.get("split_sync_page", False)),
            zoom=bool(self.settings.get("split_sync_zoom", False)),
        )
        self._sessions.append(session)
        self.workspace.create_tab(session)
        self._wire_session(session)
        self._session = session
        return session

    def _wire_session(self, session: DocumentSession) -> None:
        from ui.editable_split import SessionOwnerRoute
        self = SessionOwnerRoute(session)
        self._wire_canvas(session, session.canvas)
        self._wire_navigation(session)
        session.splitSourceRequested.connect(
            lambda source, s=session: self._set_split_source(s, source)
        )
        session.splitOpenRequested.connect(
            lambda s=session: self._open_split_document(s)
        )
        session.splitCloseRequested.connect(
            lambda s=session: self._close_split_view(s)
        )

    def _wire_canvas(self, session: DocumentSession, canvas) -> None:
        canvas.documentCloseRequested.connect(
            lambda: self.close_document(self._external_split_source(session, canvas) or session)
        )
        canvas.pageRenderFailed.connect(
            lambda page, message: self.info_bar.show_message(message, "error")
            if session in self._sessions and self._session is session else None
        )
        from ui.editable_split import SessionOwnerRoute
        self = SessionOwnerRoute(session)
        canvas.pageChanged.connect(
            lambda page, s=session, c=canvas: self._canvas_page_changed(s, c, page)
        )
        canvas.zoomChanged.connect(
            lambda ratio, s=session, c=canvas: self._canvas_zoom_changed(s, c, ratio)
        )
        canvas.textCopied.connect(self._copy_text_to_clipboard)
        canvas.contextMenuRequested.connect(
            lambda pos, s=session, c=canvas: self._show_canvas_menu(pos, s, c)
        )
        canvas.annotationSelected.connect(
            lambda page, xref, s=session, c=canvas: self._canvas_annotation_selected_from(
                s, c, page, xref
            )
        )
        canvas.annotationContextRequested.connect(
            lambda page, xref, pos, s=session, c=canvas: self._show_annotation_menu_from(
                pos, s, c, page, xref
            )
        )
        canvas.annotationSelectionCleared.connect(
            lambda s=session, c=canvas: self._clear_canvas_annotation_selection(s, c)
        )
        canvas.annotationGeometryChanged.connect(
            lambda page, xref, payload, s=session, c=canvas: self._change_annotation_geometry_from(
                s, c, page, xref, payload
            )
        )
        canvas.annotationTextChanged.connect(
            lambda page, xref, text, s=session, c=canvas: self._inline_edit_annotation_from(
                s, c, page, xref, text
            )
        )
        canvas.annotationRequested.connect(
            lambda op, s=session, c=canvas: self._handle_annotation_from(s, c, op)
        )
        canvas.measurementContextRequested.connect(
            lambda page, index, pos, s=session, c=canvas:
                self._show_measurement_menu(pos, s, c, page, index)
        )
        canvas.savedMeasurementContextRequested.connect(
            lambda page, identifier, pos, s=session, c=canvas:
                self._show_saved_measurement_menu(pos, s, c, page, identifier)
        )
        canvas.savedMeasurementMoved.connect(
            lambda page, identifier, points, s=session, c=canvas:
                self._update_saved_measurement(s, c, page, identifier, points)
        )
        canvas.calibrationReferenceDrawn.connect(
            lambda page, points, s=session, c=canvas:
                self._calibrate_from_reference(s, c, page, points)
        )
        canvas.legacyMeasurementSelected.connect(
            lambda _page, _xref: self.info_bar.show_message(
                "Legacy measurement: endpoint editing is unavailable.", "info"
            )
        )
        canvas.noteRequested.connect(
            lambda page, point, s=session, c=canvas: self._handle_note_from(
                s, c, page, point
            )
        )
        canvas.fontInspectionRequested.connect(
            lambda page, point, s=session, c=canvas: self._handle_font_inspection(
                s, c, page, point
            )
        )
        if canvas is session.canvas:
            canvas.formFieldRequested.connect(
                lambda page, point, s=session: self._form_field_clicked(s, page, point)
            )

    @staticmethod
    def _external_split_source(session: DocumentSession, canvas):
        if canvas is session.split_canvas:
            return session.split_source_session
        return None

    def _canvas_page_changed(
        self, session: DocumentSession, canvas, page: int
    ) -> None:
        # Shared navigation belongs to the primary pane. A synchronized
        # secondary pane already forwards its page through the primary signal.
        if canvas is session.canvas:
            self._session_page_changed(session, page)

    def _canvas_zoom_changed(
        self, session: DocumentSession, canvas, ratio: float
    ) -> None:
        if self._external_split_source(session, canvas) is None:
            self._session_zoom_changed(session, ratio)

    def _comparison_read_only(self) -> None:
        self.info_bar.show_message(
            "The comparison document is read-only here. Switch to its tab to edit it.",
            "info",
        )

    def _canvas_annotation_selected_from(
        self, session: DocumentSession, canvas, page: int, xref: int
    ) -> None:
        if self._external_split_source(session, canvas) is not None:
            self._comparison_read_only()
            return
        self._canvas_annotation_selected(session, page, xref)

    def _show_annotation_menu_from(
        self,
        global_pos,
        session: DocumentSession,
        canvas,
        page: int,
        xref: int,
    ) -> None:
        if self._external_split_source(session, canvas) is not None:
            self._show_canvas_menu(global_pos, session, canvas)
            return
        self._show_annotation_menu(global_pos, session, page, xref)

    def _change_annotation_geometry_from(
        self,
        session: DocumentSession,
        canvas,
        page: int,
        xref: int,
        payload: dict,
    ) -> None:
        if self._external_split_source(session, canvas) is not None:
            self._comparison_read_only()
            return
        self._change_annotation_geometry(session, page, xref, payload)

    def _inline_edit_annotation_from(
        self,
        session: DocumentSession,
        canvas,
        page: int,
        xref: int,
        text: str,
    ) -> None:
        if self._external_split_source(session, canvas) is not None:
            self._comparison_read_only()
            return
        self._inline_edit_annotation(session, page, xref, text)

    def _handle_annotation_from(
        self, session: DocumentSession, canvas, op: AnnotationOp
    ) -> None:
        if self._external_split_source(session, canvas) is not None:
            self._comparison_read_only()
            return
        self._handle_annotation(op, session)

    def _handle_note_from(
        self, session: DocumentSession, canvas, page: int, point
    ) -> None:
        if self._external_split_source(session, canvas) is not None:
            self._comparison_read_only()
            return
        self._handle_note_request(page, point, session)

    @staticmethod
    def _session_canvases(session: DocumentSession | None) -> tuple:
        if session is None:
            return ()
        if session.split_canvas is None or session.split_source_session is not None:
            return (session.canvas,)
        return (session.canvas, session.split_canvas)

    def _document_canvases(self, session: DocumentSession) -> tuple:
        canvases = list(self._session_canvases(session))
        for host in self._sessions:
            if (
                host is not session
                and host.split_canvas is not None
                and host.split_source_session is session
            ):
                canvases.append(host.split_canvas)
        return tuple(canvases)

    def _refresh_session_canvases(
        self, session: DocumentSession, pages: set[int] | None = None
    ) -> None:
        for canvas in self._document_canvases(session):
            if pages is None:
                canvas.refresh()
            else:
                canvas.invalidate_pages(pages)

    def _wire_navigation(self, session: DocumentSession) -> None:
        from ui.editable_split import SessionOwnerRoute
        self = SessionOwnerRoute(session)
        nav = session.nav_panel
        nav.thumbnails.pageSelected.connect(
            lambda page, s=session: self._session_goto(s, page)
        )
        nav.thumbnails.reorderRequested.connect(
            lambda order, s=session: self._handle_thumbnail_reorder(s, order)
        )
        nav.thumbnails.contextActionRequested.connect(
            lambda key, s=session: self._handle_thumbnail_action(s, key)
        )
        nav.closed.connect(lambda s=session: self._session_hide_nav(s))
        nav.tabChanged.connect(
            lambda key, s=session: self._session_nav_tab_changed(s, key)
        )
        nav.outline.jumpRequested.connect(
            lambda page, s=session: self._session_goto(s, page)
        )
        nav.outline.labelJumpRequested.connect(lambda s=session: self._goto_page_label(s))
        nav.bookmarks.jumpRequested.connect(
            lambda page, s=session: self._session_goto(s, page)
        )
        nav.bookmarks.addRequested.connect(lambda s=session: self._add_bookmark(s))
        nav.bookmarks.removeRequested.connect(
            lambda row, s=session: self._remove_bookmark(row, s)
        )
        nav.search.searchRequested.connect(
            lambda query, pages, s=session: self._run_search(query, s, pages)
        )
        nav.search.jumpRequested.connect(
            lambda page, rects, s=session: self._goto_search_hit(page, rects, s)
        )
        nav.search.pagesActionRequested.connect(
            lambda action, pages, s=session: self._search_pages_action(action, pages, s)
        )
        nav.search.closed.connect(lambda s=session: self._hide_search_panel(s))
        nav.search.ocrRequested.connect(lambda s=session: self._run_ocr_from_search(s))

        analysis = session.analysis_panel
        analysis.runRequested.connect(
            lambda request, s=session: self._run_analysis_request(s, request)
        )
        analysis.jumpRequested.connect(
            lambda page, s=session: self._session_goto(s, page)
        )
        analysis.organizeRequested.connect(
            lambda findings, s=session: self._organize_findings(s, findings)
        )
        analysis.extractRequested.connect(
            lambda pages, s=session: self._extract_analysis_pages(s, pages)
        )
        analysis.closed.connect(lambda s=session: s.analysis_panel.hide())

    def _canvas_call(self, method: str):
        def call() -> None:
            canvas = self.workspace.canvas
            if canvas is not None:
                getattr(canvas, method)()

        return call

    def _canvas_zoom_set(self, ratio: float) -> None:
        canvas = self.workspace.canvas
        if canvas is not None:
            canvas.set_zoom(ratio)

    def _zoom_slider_set(self, percent: int) -> None:
        self._canvas_zoom_set(percent / 100.0)

    def _session_page_changed(self, session: DocumentSession, page: int) -> None:
        if session is not self._session:
            session.page = page
            return
        page_changed = session.page != page
        session.page = page
        if page_changed:
            # Selection handles are page-local editing affordances. Keeping
            # them across navigation makes an old annotation appear active
            # again when the user returns to its page.
            for canvas in self._session_canvases(session):
                canvas.clear_annotation_selection()
        self._update_page_state()
        session.nav_panel.thumbnails.set_current_page(page)
        session.nav_panel.bookmarks.set_current_page(page)
        if session.nav_panel.layers.isVisible():
            session.nav_panel.layers.follow(session.engine, page)
        self._refresh_annotate_list()
        if str(session.canvas.tool_mode) == "measure":
            self._show_measure_status(session, session.canvas)

    def _session_nav_tab_changed(self, session: DocumentSession, key: str) -> None:
        if session.engine.is_loaded():
            if key == "outline" and session.nav_panel.outline.isVisible():
                session.nav_panel.outline.follow(session.engine)
            elif key == "layers" and session.nav_panel.layers.isVisible():
                session.nav_panel.layers.follow(session.engine, session.page)
        if key != "thumbnails":
            return

        def synchronize() -> None:
            if session not in self._sessions or not session.engine.is_loaded():
                return
            if session.nav_panel.active_key() != "thumbnails":
                return
            page = min(
                max(0, session.canvas.current_page), session.engine.page_count - 1
            )
            session.page = page
            session.nav_panel.thumbnails.set_current_page(page)

        QTimer.singleShot(0, synchronize)

    def _session_zoom_changed(self, session: DocumentSession, ratio: float) -> None:
        if session is not self._session:
            return
        self.settings.set_zoom_ratio(ratio)
        self.bottom_bar.set_zoom_percent(round(ratio * 100))

    def _session_goto(self, session: DocumentSession, page: int) -> None:
        self.workspace.set_current_session(session)
        self._session = session
        self.goto_page(page)

    def _session_hide_nav(self, session: DocumentSession) -> None:
        if session is self._session:
            self.workspace.show_thumbnails(False)

    def _handle_thumbnail_reorder(
        self, session: DocumentSession, order: list[int]
    ) -> None:
        self._session = session
        if not session.engine.is_loaded():
            return
        if order == list(range(session.engine.page_count)) or sorted(order) != list(
            range(session.engine.page_count)
        ):
            self._reload_thumbnails(session)
            return
        try:
            with self._page_transaction("Reorder Pages") as allowed:
                if not allowed:
                    self._reload_thumbnails(session)
                    return
                session.engine.reorder_pages(order)
        except Exception as exc:
            log_failure('viewer._handle_thumbnail_reorder: fallback after failure', 10)
            self.info_bar.show_message(f"Reorder failed: {exc}", "error", 0)
            self._reload_thumbnails(session)
            return
        self._refresh_session_canvases(session)
        self._reload_thumbnails(session)
        self._after_page_count_change()
        self.info_bar.show_message(
            "🔀 Pages reordered. Save the document to keep the change.", "success"
        )

    def _reload_thumbnails(self, session: DocumentSession) -> None:
        # The open-time temp copy never reflects in-memory edits, so snapshot
        # the live document into a fresh file the render tasks can read. The
        # previous snapshot is deleted after loading: stale render tasks then
        # fail silently and are dropped by the thumbnail panel's generation
        # guard.
        handle, temp_name = tempfile.mkstemp(prefix="thumbnails-", suffix=".pdf")
        os.close(handle)
        Path(temp_name).unlink(missing_ok=True)
        try:
            session.engine.snapshot(temp_name)
        except Exception:
            log_failure('viewer._reload_thumbnails: fallback after failure', 10)
            fallback = session.engine.temp_path
            if fallback:
                temp_name = str(fallback)
            else:
                return
        previous = getattr(session, "_thumbnail_snapshot", None)
        session.nav_panel.thumbnails.load_document(
            temp_name, session.engine.page_count, session.engine.password
        )
        session.nav_panel.thumbnails.set_current_page(session.page)
        session._thumbnail_snapshot = temp_name
        if previous and previous != temp_name:
            Path(previous).unlink(missing_ok=True)

    def _on_tab_changed(self, session: DocumentSession) -> None:
        previous = self._session
        if previous is not None and previous is not session:
            self._suspend_form_preview(previous)
        self._session = session
        self._last_context_key = None
        self._set_canvas_tool(session.canvas.tool_mode.value)
        self.split_action.setChecked(session.has_split)
        self._sync_split_actions(session)
        for action in self._layout_actions:
            if action.data() == session.canvas.layout_mode.value:
                action.setChecked(True)
                break
        if not session.engine.is_loaded():
            self.bottom_bar.set_page_size(0, 0)
            return
        self._update_undo_actions()
        self._sync_modified_state()
        session_path = session.display_path or session.engine.original_path
        self.bottom_bar.set_document_info(
            session.document_name,
            session.engine.page_count,
            str(session_path) if session_path else "",
        )
        self._update_page_state()
        self.bottom_bar.set_layout_mode(str(session.canvas.layout_mode.value))
        self.context_panel.set_page_count(session.engine.page_count)
        session.nav_panel.search.set_page_count(session.engine.page_count)
        session.nav_panel.search.set_current_page(session.page)
        self._set_document_available(True)
        self._refresh_annotate_list()
        self._session_nav_tab_changed(session, session.nav_panel.active_key())
        self._refresh_all_split_source_choices()
        if not self._printing and session.form_mode_active and session.form_draft is not None:
            session.canvas.set_form_fields(session.form_draft.fields)
            self._form_panel_sync(session)
            self._show_context("form")
            self.side_panel.set_active_tool("fill_form")
            if session.form_draft.changed and not self._form_is_stale(session):
                self._refresh_form_preview()
        self._enforce_print_readonly()

    def _on_tab_close_requested(self, session: DocumentSession) -> None:
        self.close_document(session)

    def can_accept_open_requests(self) -> bool:
        """A retired/closing window must never be resurrected by shell routing."""
        lifecycle = getattr(self, "_close_lifecycle", None)
        manager = getattr(self, "document_windows", None)
        from ui.close_lifecycle import ClosePhase
        return not (self._closing or self._window_closed
                    or (lifecycle is not None and (lifecycle.handling_close or
                        lifecycle.phase not in (ClosePhase.IDLE, ClosePhase.FAILED)))
                    or (manager is not None and manager.pending_exit))

    def open_in_new_tab(self, path: str, *, on_open=None) -> DocumentSession | None:
        if self._printing or not self.can_accept_open_requests():
            return None
        controller = getattr(self, "_mode_controller", None)
        if controller:
            controller.request_mode("pdf")
        session = self._create_session()
        session._after_open = on_open
        self._queued_open_paths.append((path, None, session, perf_counter()))
        self._schedule_queued_open()
        return session

    def load_file(self, path: str, *, on_open=None) -> None:
        if self._printing or not self.can_accept_open_requests():
            return
        existing = self.document_windows.find_path(path)
        if existing is not None and existing[1].engine.is_loaded():
            controller = getattr(self, "_mode_controller", None)
            if controller:
                controller.request_mode("pdf")
            target = existing[1] if existing[0] is self else None
            if target is not None:
                target._after_open = on_open
            self._queued_open_paths.append((path, None, target, perf_counter()))
            self._schedule_queued_open()
            return
        if self._session is not None and self._session.engine.is_loaded():
            if not self._confirm_discard_changes():
                return
        controller = getattr(self, "_mode_controller", None)
        if controller:
            controller.request_mode("pdf")
        session = self._session or self._create_session()
        session._after_open = on_open
        self._queued_open_paths.append((path, None, session, perf_counter()))
        self._schedule_queued_open()

    def _open_in_new_tab_sync(self, path: str) -> DocumentSession | None:
        if self._printing:
            return
        session = self._create_session()
        try:
            loaded = self._load_path(session, path)
        except Exception as exc:
            log_failure('viewer.open_in_new_tab: fallback after failure', 10)
            loaded = False
            self._error("Open failed", str(exc))
        if not loaded and not session.engine.is_loaded():
            # Remove the placeholder tab a failed open left behind.
            self.close_document(session)
            return None
        return session

    def open_files(self, paths: list[str]) -> None:
        """Prepare each requested document off the GUI thread."""
        self.queue_open_files(paths)

    def queue_open_files(self, paths: list[str]) -> None:
        """Open shell/file-association requests after the window can paint.

        Large PDFs are copied to an editable working file by PdfEngine.open.
        Running that work inside the constructor kept the splash on screen and
        made Windows report the app as loading. The zero-delay handoff lets
        the native main window and loading status become visible first.
        """
        if not self.can_accept_open_requests():
            return
        controller = getattr(self, "_mode_controller", None)
        if paths and controller:
            controller.request_mode("pdf")
        self._queued_open_paths.extend((path, None, None, perf_counter()) for path in paths if path)
        self._schedule_queued_open()

    def _schedule_queued_open(self) -> None:
        """Ensure queued shell/file-association paths have an active drain."""
        if not self._queued_open_paths or self._open_queue_scheduled:
            return
        self._open_queue_scheduled = True
        self._queued_open_status = "Ready"
        self._show_queued_open_activity()
        QTimer.singleShot(0, self._drain_open_queue)

    def _show_queued_open_activity(self, *, completed_owner=None) -> None:
        if self._tasks or self._printing or self._mutation_controller.active or (self.task_bar.active and not self.task_bar.owns(self._open_activity_owner)
                                             and not (completed_owner is not None and self.task_bar.owns(completed_owner))):
            return
        self.task_bar.start("Opening document", cancellable=False, owner=self._open_activity_owner)
        self.command_bar.set_work_status("Opening document")
        self.bottom_bar.set_status("Opening document")

    def _drain_open_queue(self) -> None:
        try:
            self._drain_open_queue_checked()
        except Exception as exc:
            log_failure("Queued open dispatch failed")
            self._queued_open_status = "Error"
            self._error("Open failed", f"Open callback failed ({type(exc).__name__}). See diagnostics.")
            self._queued_open_finished()

    def _drain_open_queue_checked(self) -> None:
        if self._closing or self.document_windows.pending_exit:
            self._queued_open_paths.clear()
            self._queued_open_finished()
            return
        if not self._queued_open_paths:
            self._queued_open_finished()
            return
        if self._tasks or self._printing or self._mutation_controller.active or (self.task_bar.active and not self.task_bar.owns(self._open_activity_owner)):
            QTimer.singleShot(100, self._drain_open_queue)
            return
        self._show_queued_open_activity()
        path, password, target, requested_at = self._queued_open_paths.pop(0)
        if target is not None and target not in self._sessions:
            self._queued_open_finished()
            return
        source = Path(os.path.abspath(os.path.expanduser(path)))
        existing = self.document_windows.find_path(source)
        if existing is not None and existing[1].engine.is_loaded():
            window, opened = existing
            callback = getattr(target, "_after_open", None) if target is not None else None
            if target is not None:
                target._after_open = None
                if not target.engine.is_loaded():
                    self.close_document(target)
            self.document_windows.focus(window, opened)
            if callback and window is self:
                callback(opened)
            self._queued_open_finished()
            return
        current = target or self._session
        session = (
            target if target is not None else
            current if current is not None and not current.engine.is_loaded() and not current.engine.is_modified
            else self._create_session()
        )
        self.workspace.set_current_session(session)
        self._session = session
        self._start_queued_pdf_open(session, str(source), password, requested_at=requested_at)

    def _start_queued_pdf_open(
        self,
        session: DocumentSession,
        path: str,
        password: str | None,
        *,
        requested_at: float | None = None,
    ) -> None:
        display_path = Path(path)
        self._open_request_sequence = getattr(self, "_open_request_sequence", 0) + 1
        session._open_request_id = self._open_request_sequence
        log_lifecycle("open.request", request=session._open_request_id, session=id(session),
                      queue=len(self._queued_open_paths), tasks=len(self._tasks))
        session._open_requested_at = perf_counter() if requested_at is None else requested_at
        options = {}
        if display_path.suffix.casefold() in {".ps", ".eps"}:
            from core.postscript_cache import application_cache_config
            options.update(progress_argument="progress", cancel_argument="is_cancelled",
                           cache_config=application_cache_config(self.settings))
        task = self._run_task(
            "Opening document",
            _prepare_pdf_engine,
            path,
            password,
            on_result=lambda result: self._queued_pdf_prepared(
                session,
                display_path,
                result,
            ),
            on_finished=self._queued_open_finished,
            on_discard=_dispose_prepared_pdf,
            **options,
        )
        if task is not None:
            task.signals.cancelled.connect(self._queued_pdf_cancelled)

    def _queued_pdf_cancelled(self):
        self._queued_open_status = "Cancelled"

    def _queued_pdf_prepared(
        self,
        session: DocumentSession,
        display_path: Path,
        result: tuple[str, PdfEngine | str | None],
    ) -> None:
        status, value = result
        if self._closing or session not in self._sessions:
            if isinstance(value, PdfEngine):
                after_readers([], value.close)
            return
        if status in {"password_required", "invalid_password"}:
            if status == "invalid_password":
                self.info_bar.show_message("The password is not valid.", "error")
            password, accepted = ask_password(
                self,
                "Encrypted PDF",
                "Password (ASCII characters only)",
            )
            if not accepted:
                self._queued_open_status = "Cancelled"
            if accepted:
                self._queued_open_paths.insert(
                    0,
                    (str(display_path), password, session, session._open_requested_at),
                )
                # QInputDialog.exec() runs a nested event loop. The worker's
                # finished signal may therefore have cleared the queue state
                # while the user was entering the password. Explicitly ensure
                # the authenticated retry has a live drain.
                self._schedule_queued_open()
            return
        if status == "error":
            self._queued_open_status = "Error"
            self._error("Open failed", str(value))
            if session in self._sessions and not session.engine.is_loaded():
                self.close_document(session)
            return
        opened = value
        if not isinstance(opened, PdfEngine):
            self._queued_open_status = "Error"
            self._error("Open failed", "The PDF engine did not return a document.")
            if not session.engine.is_loaded():
                self.close_document(session)
            return
        if self._closing or session not in self._sessions:
            opened.close()
            return
        self.workspace.set_current_session(session)
        self._session = session
        if hasattr(opened, "open_trace"):
            trace = opened.open_trace
            requested = getattr(session, "_open_requested_at", trace.started)
            trace.values["queue_wait"] = round((trace.started - requested) * 1000, 3)
            trace.started = requested
        previous = session.engine
        previous_path = session.display_path
        view_state = self._capture_session_view_state(session) if previous.is_loaded() else None
        draft, form_mode = session.form_draft, session.form_mode_active
        # Retain the old preview and history until all synchronous bootstrap
        # steps succeed. Engine replacement normally retires both immediately.
        session.form_draft = None
        session.form_mode_active = False
        log_lifecycle("open.bootstrap", session=id(session), document=id(opened.document),
                      revision=opened.revision, queue=len(self._queued_open_paths), tasks=len(self._tasks))
        try:
            self._replace_session_engine(session, opened, close_previous=False)
            if not self._complete_pdf_open(session, display_path, reset_history=False):
                raise RuntimeError("PDF display could not be initialized.")
        except BaseException:
            self._queued_open_status = "Error"
            session._after_open = None
            if session.engine is opened:
                # Retirement uses the failed engine's reader leases; a running
                # render is never closed merely because initialization failed.
                self._replace_session_engine(session, previous)
            else:
                after_readers([], opened.close)
            session.form_draft, session.form_mode_active = draft, form_mode
            if previous.is_loaded():
                self._complete_pdf_open(session, previous_path or previous.original_path,
                                        reset_history=False, announce=False)
                if view_state is not None:
                    self._restore_session_view_state(session, view_state)
                if draft is not None and form_mode:
                    canvas = session.canvas
                    if draft.preview is not None:
                        canvas.clear(wait=False)
                        canvas.load_doc(draft.preview, float(view_state["primary"]["zoom"]))
                        self._restore_session_view_state(session, view_state)
                    canvas.set_form_fields(draft.fields)
                    canvas.set_tool_mode("form")
                    self._form_panel_sync(session)
            else:
                self.close_document(session)
            log_lifecycle("open.rollback", session=id(session), loaded=previous.is_loaded(),
                          queue=len(self._queued_open_paths), tasks=len(self._tasks))
            raise
        session.undo_stack.clear()
        self._update_undo_actions()
        if draft is not None and draft.preview is not None:
            after_readers([], draft.preview.close)
            draft.preview = None
        after_readers([], previous.close)
        log_lifecycle("open.installed", session=id(session), document=id(opened.document),
                      revision=opened.revision, queue=len(self._queued_open_paths), tasks=len(self._tasks))
        callback = getattr(session, "_after_open", None)
        session._after_open = None
        if callback:
            callback(session)
        key = getattr(self, "_pending_welcome_tool", None)
        self._pending_welcome_tool = None
        if key:
            action = {"organize": self._organize_pages, "ocr": self._ocr,
                      "preflight": self._welcome_preflight}.get(key)
            if action:
                QTimer.singleShot(0, action)

    def _queued_open_finished(self) -> None:
        if self._queued_open_paths and not self._closing:
            self._show_queued_open_activity()
            QTimer.singleShot(0, self._drain_open_queue)
            return
        self._open_queue_scheduled = False
        if not self._tasks and self.task_bar.clear(owner=self._open_activity_owner):
            self.command_bar.set_work_status("Ready")
            self.bottom_bar.set_status(self._queued_open_status)

    def _split_documents(self, first, second):
        if first not in self._sessions or second not in self._sessions:
            return False
        if not first.engine.is_loaded() or not second.engine.is_loaded():
            return False
        self.workspace.pair_sessions(first, second)
        self.info_bar.show_message("Both documents are editable. Click a pane to choose the active document.", "success")
        return True

    def _toggle_split_view(self) -> None:
        session = self._session
        if not session or not session.engine.is_loaded():
            self.info_bar.show_message(
                "Open a PDF before splitting the view.", "warning"
            )
            return
        if session.editable_split is not None:
            self.workspace.end_pair()
            return
        session.set_split(not session.has_split)
        if session.split_canvas is not None:
            split = session.split_canvas
            split.set_tool_mode(session.canvas.tool_mode)
            split.set_annotation_options(**session.canvas.annotation_options())
            self._wire_canvas(session, split)
            self._refresh_split_source_choices(session)
        self.split_action.setChecked(session.has_split)
        self._sync_split_actions(session)
        if session.has_split:
            QTimer.singleShot(0, session.reset_split_sizes)
        self.info_bar.show_message(
            (
                "Split view enabled. Choose another open document or Open PDF "
                "in the comparison header."
                if session.has_split
                else "Split view closed."
            ),
            "success",
        )

    def _close_split_view(self, session: DocumentSession) -> None:
        if session.editable_split is not None:
            self.workspace.end_pair()
            return
        if not session.has_split:
            return
        session.set_split(False)
        if session is self._session:
            self.split_action.setChecked(False)
            self._sync_split_actions(session)
        self.info_bar.show_message("Split view closed.", "success")

    def _set_split_source(
        self,
        host: DocumentSession,
        source: DocumentSession | None,
    ) -> None:
        if host not in self._sessions or not host.has_split:
            return
        if source is not None and source is not host and source in self._sessions:
            self._split_documents(host, source)
            return
        if source is host or source not in self._sessions:
            source = None
        if not host.set_split_source(source):
            self.info_bar.show_message(
                "The selected comparison document is no longer available.",
                "warning",
            )
            source = None
            host.set_split_source(None)
        if host.split_canvas is not None:
            if source is None:
                host.split_canvas.set_tool_mode(host.canvas.tool_mode)
                host.split_canvas.set_annotation_options(
                    **host.canvas.annotation_options()
                )
            else:
                host.split_canvas.set_tool_mode("browse")
        self._refresh_split_source_choices(host)
        name = host.document_name if source is None else source.document_name
        mode = "same-document view" if source is None else "read-only comparison"
        self.info_bar.show_message(f"Split pane: {name} ({mode}).", "success")

    def _refresh_split_source_choices(self, host: DocumentSession) -> None:
        pane = host.split_pane
        if pane is None:
            return
        sources: list[tuple[str, object | None]] = [
            (f"Same document — {host.document_name}", None)
        ]
        sources.extend(
            (candidate.document_name, candidate)
            for candidate in self._sessions
            if candidate is not host and candidate.engine.is_loaded()
        )
        pane.set_sources(sources, host.split_source_session)

    def _refresh_all_split_source_choices(self) -> None:
        for session in self._sessions:
            self._refresh_split_source_choices(session)

    def _open_split_document(self, host: DocumentSession) -> None:
        if host not in self._sessions or not host.engine.is_loaded():
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open comparison PDF",
            self.settings.get_last_directory(),
            "PDF (*.pdf)",
        )
        if not path:
            return
        def attach(source):
            if host not in self._sessions or not host.engine.is_loaded():
                return
            self.workspace.set_current_session(host)
            self._session = host
            if not host.has_split:
                host.set_split(True)
                if host.split_canvas is not None:
                    self._wire_canvas(host, host.split_canvas)
            self._set_split_source(host, source)
            self.split_action.setChecked(True)
            self._sync_split_actions(host)
        self.open_in_new_tab(path, on_open=attach)

    def _set_split_orientation(self, orientation: str) -> None:
        value = "vertical" if orientation == "vertical" else "horizontal"
        self.settings.set("split_orientation", value)
        if self._session is not None:
            pair = self._session.editable_split
            if pair is not None:
                pair.set_orientation(value)
            self._session.set_split_orientation(value)
            self._sync_split_actions(self._session)

    def _set_split_sync_page(self, checked: bool) -> None:
        self.settings.set("split_sync_page", bool(checked))
        if self._session is not None:
            if self._session.editable_split is not None:
                self._session.editable_split.sync_page = bool(checked)
            self._session.set_split_sync(page=bool(checked))
            self._sync_split_actions(self._session)

    def _set_split_sync_zoom(self, checked: bool) -> None:
        self.settings.set("split_sync_zoom", bool(checked))
        if self._session is not None:
            if self._session.editable_split is not None:
                self._session.editable_split.sync_zoom = bool(checked)
            self._session.set_split_sync(zoom=bool(checked))
            self._sync_split_actions(self._session)

    def _reset_split_sizes(self) -> None:
        if self._session is not None:
            if self._session.editable_split is not None:
                self._session.editable_split.reset_sizes()
            self._session.reset_split_sizes()

    def _sync_split_actions(self, session: DocumentSession) -> None:
        for action in self._split_orientation_actions:
            action.setChecked(action.data() == session.split_orientation)
        pair = session.editable_split
        self.split_sync_page_action.setChecked(pair.sync_page if pair else session.split_sync_page)
        self.split_sync_zoom_action.setChecked(pair.sync_zoom if pair else session.split_sync_zoom)
        self.split_reset_action.setEnabled(session.has_split)
        self.split_open_document_action.setEnabled(session.has_split and pair is None)

    # --- Theme and window state -----------------------------------------
    def apply_theme(self, value: str) -> None:
        """Apply a theme through the supported public viewer API."""
        self._apply_theme(value)

    def _apply_theme(self, value: str) -> None:
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            return
        apply_theme(app, ThemeMode(value))
        stylesheet = global_style()
        # Reapplying identical QSS repolishes every open/closed widget. A new
        # PDF window only needs its own controls refreshed; actual theme
        # changes still install the new shared application stylesheet.
        if app.styleSheet() != stylesheet:
            set_application_stylesheet(app, stylesheet)
        clear_icon_cache()
        self.command_bar.refresh_icons()
        self.side_panel.refresh_icons()
        self.bottom_bar.refresh_icons()
        self.info_bar.refresh_icons()
        self.context_panel.refresh_icons()
        self.workspace.refresh_icons()
        mode_controller = getattr(self, "_mode_controller", None)
        if mode_controller and mode_controller.afp_host:
            mode_controller.afp_host.refresh_icons()
        manager = getattr(self, "document_windows", None)
        if manager:
            manager.sync_theme(self, value)
        merge = getattr(self, "_merge_workspace", None)
        if merge:
            merge.refresh_theme()
        self._update_title_bar()

    def _update_title_bar(self) -> None:
        """Match the Windows title bar (non-client frame) to the theme."""
        import sys as _sys

        if _sys.platform != "win32" or self._integrated_chrome:
            return
        try:
            import ctypes

            from styles.theme import get_colors

            hwnd = int(self.winId())
            if not hwnd:
                return
            base = get_colors().get("bg_base", "#1c1c1e")
            dark = QColor(base).lightness() < 128
            value = ctypes.c_int(1 if dark else 0)
            dwmapi = ctypes.windll.dwmapi
            # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (1903+), 19 (1809 fallback)
            for attribute in (20, 19):
                result = dwmapi.DwmSetWindowAttribute(
                    hwnd,
                    attribute,
                    ctypes.byref(value),
                    ctypes.sizeof(value),
                )
                if result == 0:
                    break

            def set_color(attribute: int, color: QColor) -> None:
                color_ref = (color.blue() << 16) | (color.green() << 8) | color.red()
                dwmapi.DwmSetWindowAttribute(
                    hwnd, attribute, ctypes.byref(ctypes.c_int(color_ref)), 4
                )

            background = QColor(base)
            if dark:
                # Windows 11 "show accent colour on title bars" overrides the
                # dark flag with the accent colour (blue), so pin the caption,
                # text and border colours explicitly to the app palette.
                # DWMWA_BORDER_COLOR = 34, CAPTION_COLOR = 35, TEXT_COLOR = 36.
                set_color(34, background)
                set_color(35, background)
                set_color(36, QColor(get_colors().get("text_primary", "#f2f2f4")))
            else:
                none = 0xFFFFFFFE  # DWMWA_COLOR_NONE
                for attribute in (34, 35, 36):
                    dwmapi.DwmSetWindowAttribute(
                        hwnd, attribute, ctypes.byref(ctypes.c_int(none)), 4
                    )
        except Exception:
            log_failure('viewer._update_title_bar: fallback after failure', 10)
            pass

    def _theme_changed(self, value: str) -> None:
        self.settings.set_theme(value)
        self._apply_theme(value)

    def _set_motion_enabled(self, enabled: bool) -> None:
        controller = getattr(self, "_mode_controller", None)
        if controller:
            controller.set_animations_enabled(enabled)
        self.command_bar.set_animations_enabled(enabled)
        self.side_panel.set_animations_enabled(enabled)
        self.bottom_bar.set_animations_enabled(enabled)
        self.context_panel.set_animations_enabled(enabled)
        self.info_bar.set_animations_enabled(enabled)
        self.workspace.set_animations_enabled(enabled)

    def _restore_window_state(self) -> None:
        width, height = self.settings.get_window_size()
        position = self.settings.get_window_position()
        screen = QGuiApplication.screenAt(QPoint(*position)) if position else None
        screen = screen or QGuiApplication.primaryScreen()
        if screen:
            area = screen.availableGeometry()
            self.resize(min(width, area.width()), min(height, area.height()))
            if position:
                x = max(area.left(), min(position[0], area.right() - self.width() + 1))
                y = max(area.top(), min(position[1], area.bottom() - self.height() + 1))
                self.move(x, y)
            else:
                self.move(area.center() - self.rect().center())
        else:
            self.resize(width, height)
        if self.settings.get("window_maximized", False) and not self._pdf_only_window:
            self.showMaximized()

    def _side_panel_state_changed(self, value):
        self._auto_collapsed_sidebar = False
        self.settings.set("left_panel_collapsed", value)

    def _make_document_panel_room(self):
        if self.width() < 1050 and not self.side_panel.is_collapsed():
            blocked = self.side_panel.blockSignals(True)
            try:
                self.side_panel.set_collapsed(True, animate=False)
            finally:
                self.side_panel.blockSignals(blocked)
            self._auto_collapsed_sidebar = True

    def _toggle_side_panel(self) -> None:
        self.side_panel.set_collapsed(not self.side_panel.is_collapsed())

    def _toggle_maximize_restore(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()
        self.command_bar.set_maximized(self.isMaximized())

    def _toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _close_other_tabs(self, session: DocumentSession) -> None:
        for candidate in list(self._sessions):
            if candidate is not session:
                self.close_document(candidate)

    def _close_all_tabs(self) -> None:
        for candidate in list(self._sessions):
            self.close_document(candidate)

    def _recover_recent_file(self, old_path: str) -> None:
        prompt = QMessageBox(self)
        prompt.setWindowTitle("Recent file unavailable")
        prompt.setText(f"This file is unavailable:\n{old_path}")
        prompt.setInformativeText("Locate the PDF in its new location or remove this recent entry.")
        locate = prompt.addButton("Locate…", QMessageBox.ButtonRole.AcceptRole)
        remove = prompt.addButton("Remove from recent", QMessageBox.ButtonRole.DestructiveRole)
        prompt.addButton(QMessageBox.StandardButton.Cancel)
        prompt.exec()
        if prompt.clickedButton() is remove:
            self.settings.remove_recent_file(old_path)
            self.workspace.set_recent_files(
                self.settings.recent_files(), self.settings.get("recent_file_info", {})
            )
            return
        if prompt.clickedButton() is not locate:
            return
        replacement, _ = QFileDialog.getOpenFileName(
            self, "Locate PDF", str(Path(old_path).parent), "PDF (*.pdf)"
        )
        if not replacement:
            return

        def opened(_session) -> None:
            self.settings.remove_recent_file(old_path)
            self.workspace.set_recent_files(
                self.settings.recent_files(), self.settings.get("recent_file_info", {})
            )

        self.open_in_new_tab(replacement, on_open=opened)

    def _file_dropped(self, path: str) -> None:
        """A dropped file opens in a new tab when a document is already open.

        Replacing the current document on drop was legacy behaviour; with
        tabs available, drops must never destroy the open work.
        """
        self.queue_open_files([path])

    def _add_extra_dropped_files(self, paths: list) -> None:
        self.queue_open_files(paths)

    def _toggle_context_panel(self) -> None:
        if self.context_panel.isVisible():
            self._hide_context()
        elif self._last_context_key:
            self._show_context(self._last_context_key)

    def _toggle_thumbnails(self) -> None:
        session = self._session
        if session is None:
            return
        right_panel_visible = (
            session.search_panel.isVisible() or session.analysis_panel.isVisible()
        )
        if (
            session.nav_panel.isVisible()
            and session.nav_panel.active_key() == "thumbnails"
            and not right_panel_visible
        ):
            session.nav_panel.hide()
            total = max(1, session.tab_widget.width())
            session.tab_widget.setSizes([0, total, 0, 0])
            return
        self._show_nav_tab("thumbnails")

    def _goto_first_page(self) -> None:
        self.goto_page(0)

    def _goto_last_page(self) -> None:
        engine = self.engine
        if engine is not None:
            self.goto_page(engine.page_count - 1)

    def _set_layout_mode(self, mode: str) -> None:
        canvas = self.workspace.canvas
        if canvas is not None:
            canvas.set_layout_mode(mode)
        self.bottom_bar.set_layout_mode(mode)

    def _set_canvas_tool(self, mode: str) -> None:
        session = self._session
        if self._printing:
            for canvas in self._session_canvases(session):
                canvas.set_tool_mode("hand")
            return
        if session is not None and session.form_mode_active and mode != "form":
            self._suspend_form_preview(session)
            session.form_mode_active = False
        canvases = list(self._session_canvases(session))
        if (
            session is not None
            and session.split_canvas is not None
            and session.split_source_session is not None
        ):
            if mode == "font_inspect":
                canvases.append(session.split_canvas)
            else:
                session.split_canvas.set_tool_mode("browse")
        for canvas in canvases:
            canvas.set_tool_mode(mode)
        for action in self._tool_actions:
            action.setChecked(action.data() == mode)
        self.command_bar.set_canvas_tool(mode)
        self.bottom_bar.set_status(f"Tool: {mode.replace('_', ' ').title()}")
        if mode == "measure" and session is not None:
            self._show_measure_status(session, session.canvas)

    def _escape_to_browse(self) -> None:
        canvas = self.workspace.canvas
        if canvas is None or str(canvas.tool_mode) == "browse":
            return
        if str(canvas.tool_mode) == "measure":
            if canvas._calibration_pending_page is not None:
                canvas.cancel_calibration()
            pending = False
            for view in canvas._page_views.values():
                overlay = view.overlay
                if overlay._measure_origin is not None or overlay._measure_drag is not None:
                    overlay.cancel_measurement()
                    pending = True
            if pending:
                return
        self._set_canvas_tool("browse")
        self.side_panel.set_active_tool(None)

    def _command_bar_requested(self, key: str) -> None:
        if key == "toggle_thumbnails":
            self._toggle_thumbnails()
        elif key == "view_split":
            self._toggle_split_view()
        else:
            self._tool_requested(key)

    def _set_captions(self, checked: bool) -> None:
        session = self._session
        if session is None:
            return
        session.canvas.set_show_captions(bool(checked))
        if session.split_canvas is not None:
            session.split_canvas.set_show_captions(bool(checked))

    def _toggle_page_labels(self) -> None:
        session = self._session
        if session is None:
            return
        show = not session.canvas.show_captions
        self._set_captions(show)
        self.show_labels_action.setChecked(show)

    def _next_tab(self) -> None:
        self.workspace.activate_next()

    def _previous_tab(self) -> None:
        self.workspace.activate_previous()

    def _copy_text_to_clipboard(self, text: str) -> None:
        QApplication.clipboard().setText(text)

    def _shortcut_sequence(self, command_id):
        command = next((c for c in self._commands if c.id == command_id), None)
        return QKeySequence(command.shortcut if command is not None else "")

    def _show_canvas_menu(
        self, global_pos, session: DocumentSession, canvas=None
    ) -> None:
        """Right-click menu for the PDF canvas."""
        if self._printing:
            return
        canvas = canvas or session.canvas
        source = self._external_split_source(session, canvas)
        if source is not None:
            self._show_comparison_canvas_menu(global_pos, session, source, canvas)
            return
        menu = QMenu(self)
        loaded = session.engine.is_loaded()

        def activate() -> None:
            self.workspace.set_current_session(session)
            self._session = session

        copy_action = menu.addAction("Copy Text", canvas.copy_selection)
        copy_action.setShortcut(self._shortcut_sequence("copy_selection"))
        copy_action.setEnabled(loaded and bool(canvas.selected_text()))
        menu.addSeparator()

        def activate_then(handler):
            def run() -> None:
                activate()
                handler()

            return run

        previous = menu.addAction(
            "Previous Page",
            activate_then(lambda: canvas.set_page(canvas.current_page - 1)),
        )
        previous.setShortcut(self._shortcut_sequence("prev_page"))
        previous.setEnabled(loaded)
        next_page = menu.addAction(
            "Next Page",
            activate_then(lambda: canvas.set_page(canvas.current_page + 1)),
        )
        next_page.setShortcut(self._shortcut_sequence("next_page"))
        next_page.setEnabled(loaded)
        first = menu.addAction(
            "First Page", activate_then(lambda: canvas.set_page(0))
        )
        first.setShortcut(self._shortcut_sequence("first_page"))
        first.setEnabled(loaded)
        last = menu.addAction(
            "Last Page",
            activate_then(lambda: canvas.set_page(session.engine.page_count - 1)),
        )
        last.setShortcut(self._shortcut_sequence("last_page"))
        last.setEnabled(loaded)
        menu.addSeparator()

        zoom_in = menu.addAction("Zoom In", activate_then(canvas.zoom_in))
        zoom_in.setShortcut(self._shortcut_sequence("zoom_in"))
        zoom_in.setEnabled(loaded)
        zoom_out = menu.addAction(
            "Zoom Out", activate_then(canvas.zoom_out)
        )
        zoom_out.setShortcut(self._shortcut_sequence("zoom_out"))
        zoom_out.setEnabled(loaded)
        fit_width = menu.addAction(
            "Fit Page Width", activate_then(canvas.fit_width)
        )
        fit_width.setShortcut(self._shortcut_sequence("fit_width"))
        fit_width.setEnabled(loaded)
        fit_page = menu.addAction(
            "Fit Whole Page", activate_then(canvas.fit_page)
        )
        fit_page.setShortcut(self._shortcut_sequence("fit_page"))
        fit_page.setEnabled(loaded)
        actual = menu.addAction(
            "Actual Size", activate_then(canvas.actual_size)
        )
        actual.setShortcut(self._shortcut_sequence("actual_size"))
        actual.setEnabled(loaded)

        layout_menu = menu.addMenu("Page Layout")
        layout_menu.setEnabled(loaded)
        for label, mode in (
            ("Single Page", "single"),
            ("Continuous Pages", "continuous"),
            ("Facing Pages", "facing"),
        ):
            action = layout_menu.addAction(
                label, activate_then(lambda v=mode: canvas.set_layout_mode(v))
            )
            action.setCheckable(True)
            action.setChecked(canvas.layout_mode.value == mode)
        menu.addSeparator()

        rotate_left = menu.addAction(
            "Rotate Left", activate_then(lambda: self._rotate_current(-90))
        )
        rotate_left.setShortcut(self._shortcut_sequence("rotate_left"))
        rotate_left.setEnabled(loaded)
        rotate_right = menu.addAction(
            "Rotate Right", activate_then(lambda: self._rotate_current(90))
        )
        rotate_right.setShortcut(self._shortcut_sequence("rotate_right"))
        rotate_right.setEnabled(loaded)
        extract = menu.addAction(
            "Extract Current Page…",
            lambda: self._handle_thumbnail_action(session, "extract_current"),
        )
        extract.setEnabled(loaded)
        insert = menu.addAction(
            "Insert Pages…", activate_then(self._insert_pages_dialog)
        )
        insert.setShortcut(self._shortcut_sequence("insert"))
        insert.setEnabled(loaded)
        delete = menu.addAction(
            "Delete Pages…", activate_then(self._delete_pages_dialog)
        )
        delete.setShortcut(self._shortcut_sequence("delete"))
        delete.setEnabled(loaded)
        menu.addSeparator()

        bookmark = menu.addAction("Add Bookmark", lambda: self._add_bookmark(session))
        bookmark.setShortcut(self._shortcut_sequence("add_bookmark"))
        bookmark.setEnabled(loaded)
        print_action = menu.addAction("Print…", activate_then(self.print_pdf))
        print_action.setShortcut(self._shortcut_sequence("print"))
        print_action.setEnabled(loaded)
        info = menu.addAction(
            "Document Info",
            self.show_document_info,
        )
        info.setEnabled(loaded)

        measure_menu = menu.addMenu("Measure Distance")
        measure_menu.setEnabled(loaded)
        measure_menu.addAction(
            "Start measuring", activate_then(lambda: self._set_canvas_tool("measure"))
        )
        measure_menu.addAction(
            "Calibrate this page using known length…",
            activate_then(lambda: self._begin_page_calibration(session, canvas)),
        )
        measure_menu.addAction(
            "Set this page's scale (1:N)…",
            activate_then(lambda: self._prompt_page_scale(session, canvas)),
        )
        reset_scale = measure_menu.addAction(
            "Reset this page to paper size",
            activate_then(lambda: self._apply_page_scale(session, canvas,
                                                         canvas.current_page, None)),
        )
        reset_scale.setEnabled(canvas.page_measure_scale(canvas.current_page).state != "paper")
        unit_menu = measure_menu.addMenu("Unit")
        for unit in ("mm", "cm"):
            action = unit_menu.addAction(
                unit, lambda checked=False, value=unit: canvas.set_measure_unit(value)
            )
            action.setCheckable(True)
            action.setChecked(canvas.measure_unit == unit)
        selection = canvas.selected_measurement()
        on_page = selection is not None and selection[0] == canvas.current_page
        save_measurement = measure_menu.addAction(
            "Save selected measurement to PDF",
            activate_then(lambda: self._store_selected_measurement(session, canvas)),
        )
        save_measurement.setEnabled(on_page)
        remove_measurement = measure_menu.addAction(
            "Delete selected temporary measurement",
            lambda: canvas.remove_measurement(selection[0], selection[1]) if on_page else None,
        )
        remove_measurement.setEnabled(on_page)
        measure_menu.addAction(
            "Clear temporary measurements on this page",
            lambda: canvas.clear_page_measurements(canvas.current_page),
        )

        menu.exec(global_pos)

    def _show_comparison_canvas_menu(
        self,
        global_pos,
        host: DocumentSession,
        source: DocumentSession,
        canvas,
    ) -> None:
        """Safe navigation menu for an external, read-only comparison pane."""

        menu = QMenu(self)
        heading = menu.addAction(f"Comparing: {source.document_name}")
        heading.setEnabled(False)
        switch = menu.addAction("Switch to editable document tab")
        switch.triggered.connect(
            lambda: self.workspace.set_current_session(source)
        )
        menu.addSeparator()
        copy_action = menu.addAction("Copy Text", canvas.copy_selection)
        copy_action.setShortcut(self._shortcut_sequence("copy_selection"))
        copy_action.setEnabled(bool(canvas.selected_text()))
        previous = menu.addAction(
            "Previous Page", lambda: canvas.set_page(canvas.current_page - 1)
        )
        previous.setEnabled(canvas.current_page > 0)
        next_page = menu.addAction(
            "Next Page", lambda: canvas.set_page(canvas.current_page + 1)
        )
        next_page.setEnabled(canvas.current_page + 1 < source.engine.page_count)
        menu.addSeparator()
        measure_menu = menu.addMenu("Measure Distance (read-only)")
        measure_menu.addAction("Inspect saved measurements",
                               lambda: canvas.set_tool_mode("measure"))
        unit_menu = measure_menu.addMenu("Display unit")
        for unit in ("mm", "cm"):
            action = unit_menu.addAction(
                unit, lambda checked=False, value=unit: canvas.set_measure_unit(value)
            )
            action.setCheckable(True)
            action.setChecked(canvas.measure_unit == unit)
        menu.addSeparator()
        menu.addAction("Zoom In", canvas.zoom_in)
        menu.addAction("Zoom Out", canvas.zoom_out)
        menu.addAction("Fit Page Width", canvas.fit_width)
        menu.addAction("Fit Whole Page", canvas.fit_page)
        layout_menu = menu.addMenu("Page Layout")
        for label, mode in (
            ("Single Page", "single"),
            ("Continuous Pages", "continuous"),
            ("Facing Pages", "facing"),
        ):
            action = layout_menu.addAction(
                label, lambda _checked=False, value=mode: canvas.set_layout_mode(value)
            )
            action.setCheckable(True)
            action.setChecked(canvas.layout_mode.value == mode)
        menu.addSeparator()
        menu.addAction(
            "Use same document in both panes",
            lambda: self._set_split_source(host, None),
        )
        menu.addAction("Close split view", lambda: self._close_split_view(host))
        menu.exec(global_pos)

    def _show_annotation_menu(
        self, global_pos, session: DocumentSession, page: int, xref: int
    ) -> None:
        if self._printing:
            return
        self.workspace.set_current_session(session)
        self._session = session
        session.canvas.select_annotation(page, xref)
        from core.page_images import list_page_images
        is_image = any(entry["xref"] == xref for entry in list_page_images(session.engine.document.load_page(page)))
        menu = QMenu(self)
        menu.addAction(
            "Edit Properties…",
            lambda: self._focus_annotation_properties(page, xref),
        )
        menu.addAction(
            "Delete Image" if is_image else "Delete Annotation",
            lambda: self._handle_remove_annotation(page, xref),
        )
        menu.exec(global_pos)

    def _show_measurement_menu(
        self, global_pos, session: DocumentSession, canvas, page: int, index: int
    ) -> None:
        if self._printing:
            return
        self.workspace.set_current_session(session)
        self._session = session
        menu = QMenu(self)
        menu.addAction(
            "Save this measurement to PDF",
            lambda: self._store_selected_measurement(session, canvas),
        )
        menu.addAction(
            "Delete temporary measurement",
            lambda: canvas.remove_measurement(page, index),
        )
        unit_menu = menu.addMenu("Unit")
        for unit in ("mm", "cm"):
            action = unit_menu.addAction(
                unit, lambda checked=False, value=unit: canvas.set_measure_unit(value)
            )
            action.setCheckable(True)
            action.setChecked(canvas.measure_unit == unit)
        menu.exec(global_pos)

    def _show_saved_measurement_menu(
        self, global_pos, session: DocumentSession, canvas, page: int,
        identifier: str,
    ) -> None:
        if self._printing:
            return
        self.workspace.set_current_session(session)
        self._session = session
        record = canvas.selected_saved_measurement()
        if record is None or record.identifier != identifier:
            return
        menu = QMenu(self)
        readonly = self._external_split_source(session, canvas) is not None
        readout = format_distance(
            distance_mm(*record.points)
            * canvas.page_measure_scale(page).real_per_paper,
            canvas.measure_unit,
        )
        info = menu.addAction(f"Current length: {readout}")
        info.setEnabled(False)
        if readonly:
            for unit in ("mm", "cm"):
                menu.addAction(
                    f"View in {unit}",
                    lambda checked=False, value=unit: canvas.set_measure_unit(value),
                )
            menu.exec(global_pos)
            return
        unit_menu = menu.addMenu("Saved measurement unit")
        for unit in ("mm", "cm"):
            action = unit_menu.addAction(
                unit, lambda checked=False, value=unit:
                    self._update_saved_measurement(session, canvas, page,
                                                   identifier, record.points, value)
            )
            action.setCheckable(True)
            action.setChecked(record.unit == unit)
        menu.exec(global_pos)

    def _store_selected_measurement(self, session: DocumentSession, canvas) -> None:
        selected = canvas.selected_measurement()
        if selected is None:
            return
        page, index, (start, end) = selected
        factor = canvas.page_measure_scale(page).real_per_paper
        label = format_distance(distance_mm(start, end) * factor, canvas.measure_unit)
        op = AnnotationOp(
            kind="measurement", page=page, points=(start, end), text=label
        )
        if self._handle_annotation(op, session):
            canvas.remove_measurement(page, index)
            self.info_bar.show_message(
                "Measurement added as a PDF annotation. Save the document to keep it.",
                "success",
            )

    def _show_measure_status(self, session: DocumentSession, canvas) -> None:
        if not session.engine.is_loaded():
            return
        page = canvas.current_page
        scale = canvas.page_measure_scale(page)
        if scale.state == "calibrated":
            status = f"Measure: actual size (1:{scale.real_per_paper:g})"
        elif scale.state == "invalid":
            status = "Measure: paper size — calibration data invalid"
        else:
            status = "Measure: paper size (uncalibrated)"
        if scale.state != "calibrated":
            with DOCUMENT_LOCK:
                records = saved_measurements(session.engine.document[page])
            if any(record.saved_scale != 1 for record in records):
                status += " — previous calibration missing"
        self.bottom_bar.set_status(status)

    def _begin_page_calibration(self, session: DocumentSession, canvas) -> None:
        if self._external_split_source(session, canvas) is not None:
            self._comparison_read_only()
            return
        self._set_canvas_tool("measure")
        canvas.begin_calibration(canvas.current_page)
        self.info_bar.show_message(
            "Drag a reference line or click two points of a known length on this page.", "info"
        )

    def _calibrate_from_reference(self, session: DocumentSession, canvas,
                                  page: int, points) -> None:
        if self._external_split_source(session, canvas) is not None:
            return
        length, accepted = QInputDialog.getDouble(
            self, "Calibrate page", "Known actual length (mm):", 100.0,
            0.000001, 1e12, 6,
        )
        if not accepted:
            return
        try:
            factor = calibrated_factor(*points, length)
        except ValueError as exc:
            self.info_bar.show_message(str(exc), "warning")
            return
        self._apply_page_scale(session, canvas, page, factor)

    def _prompt_page_scale(self, session: DocumentSession, canvas) -> None:
        if self._external_split_source(session, canvas) is not None:
            self._comparison_read_only()
            return
        current = canvas.page_measure_scale(canvas.current_page).real_per_paper
        factor, accepted = QInputDialog.getDouble(
            self, "Set page scale", "Drawing 1 : actual N", current,
            0.000001, 1e12, 6,
        )
        if accepted:
            self._apply_page_scale(session, canvas, canvas.current_page, factor)

    def _apply_page_scale(self, session: DocumentSession, canvas,
                          page: int, factor: float | None) -> None:
        if self._external_split_source(session, canvas) is not None:
            self._comparison_read_only()
            return
        try:
            if factor is not None:
                valid_factor(factor)
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                with self._mutation_transaction("Calibrate Measurement Page") as allowed:
                    if not allowed:
                        return
                    recalibrate_measurements(session.engine.document, page, factor)
                    session.engine.mark_modified()
            finally:
                QApplication.restoreOverrideCursor()
        except Exception as exc:
            self.info_bar.show_message(f"Calibration failed: {exc}", "error", 0)
            return
        self._refresh_session_canvases(session, {page})
        self._sync_modified_state()
        self._show_measure_status(session, canvas)

    def _update_saved_measurement(
        self, session: DocumentSession, canvas, page: int, identifier: str,
        points, unit: str | None = None,
    ) -> None:
        if self._external_split_source(session, canvas) is not None:
            self._comparison_read_only()
            return
        try:
            with self._mutation_transaction("Edit Measurement") as allowed:
                if not allowed:
                    return
                if not update_saved_measurement(session.engine.document, page,
                                                identifier, points, unit):
                    raise ValueError("The saved measurement is missing or incomplete")
                session.engine.mark_modified()
        except Exception as exc:
            self.info_bar.show_message(f"Measurement edit failed: {exc}", "error", 0)
            return
        self._refresh_session_canvases(session, {page})
        self._sync_modified_state()

    def _focus_annotation_properties(self, page: int, xref: int) -> None:
        from core.watermarks import list_watermarks
        if any(entry["xref"] == xref for entry in list_watermarks(self.engine.document[page])):
            self._show_watermark_dialog(page, xref)
            return
        self._select_annotation(page, xref)
        self._show_context("annotate", "Annotation Options")

    def _clear_canvas_annotation_selection(self, session: DocumentSession, canvas) -> None:
        if session is not self._session or self._external_split_source(session, canvas) is not None:
            return
        for target in self._session_canvases(session):
            target.clear_annotation_selection()
        self.context_panel.clear_annotation_selection()

    @staticmethod
    def _image_failure_detail(error: Exception) -> str:
        from core.page_images import PageImageError
        cause = error
        seen = set()
        while cause is not None and id(cause) not in seen:
            seen.add(id(cause))
            if isinstance(cause, (PageImageError, AnnotationValidationError)):
                return f"{cause} Original document state was restored."
            cause = cause.__cause__
        return str(error)

    def _canvas_annotation_selected(
        self, session: DocumentSession, page: int, xref: int
    ) -> None:
        self.workspace.set_current_session(session)
        self._session = session
        for canvas in self._session_canvases(session):
            canvas.select_annotation(page, xref)
        if session.page != page:
            self.goto_page(page)
        self.context_panel.select_annotation(page, xref)
        from core.page_images import list_page_images
        if any(entry["xref"] == xref for entry in list_page_images(session.engine.document.load_page(page))):
            self._show_context("annotate", "Image Position & Size")

    def _change_annotation_geometry(
        self,
        session: DocumentSession,
        page: int,
        xref: int,
        payload: dict,
    ) -> None:
        self.workspace.set_current_session(session)
        self._session = session
        try:
            with self._mutation_transaction("Move/Resize Annotation") as allowed:
                if not allowed:
                    return
                new_xref = update_annotation_geometry(
                    session.engine.document.load_page(page),
                    xref,
                    rect=payload.get("rect"),
                    points=tuple(payload.get("points") or ()),
                    keep_aspect=payload.get("keep_aspect"),
                    rotation=payload.get("rotation"),
                    image_size=payload.get("image_size"),
                )
                if new_xref is None:
                    raise ValueError("This annotation cannot be moved or resized.")
                session.engine.mark_modified()
        except Exception as exc:
            log_failure('viewer._change_annotation_geometry: fallback after failure', 10)
            self.info_bar.show_message(f"Move/resize failed: {self._image_failure_detail(exc)}", "error", 0)
            return
        self._refresh_session_canvases(session, {page})
        for canvas in self._session_canvases(session):
            canvas.select_annotation(page, new_xref)
        self._sync_modified_state()
        self._refresh_annotate_list()

        from core.page_images import list_page_images
        if any(entry["xref"] == new_xref for entry in list_page_images(session.engine.document.load_page(page))):
            self.context_panel.select_annotation(page, new_xref)

    def _inline_edit_annotation(
        self,
        session: DocumentSession,
        page: int,
        xref: int,
        text: str,
    ) -> None:
        self.workspace.set_current_session(session)
        self._session = session
        try:
            with self._mutation_transaction("Edit Annotation Text") as allowed:
                if not allowed:
                    return
                if not update_annotation_text(
                    session.engine.document.load_page(page), xref, text
                ):
                    raise ValueError("The annotation no longer exists or is not editable.")
                session.engine.mark_modified()
        except Exception as exc:
            log_failure('viewer._inline_edit_annotation: fallback after failure', 10)
            self.info_bar.show_message(f"Inline edit failed: {exc}", "error", 0)
            return
        self._refresh_session_canvases(session, {page})
        self._sync_modified_state()
        self._refresh_annotate_list()

    # --- Document lifecycle ---------------------------------------------
    def showEvent(self, event):
        from ui.responsive import available_area, fit_window
        fit_window(self)
        area = available_area(self)
        self.setMinimumSize(min(640, area.width() - 12), min(400, area.height() - 40))
        super().showEvent(event)
        if self._integrated_chrome:
            hwnd = int(self.winId())
            if hwnd != self._rounded_corner_hwnd and request_system_rounded_corners(self):
                self._rounded_corner_hwnd = hwnd
        if not getattr(self, "_startup_reported", False):
            self._startup_reported = True
            self._startup_trace.mark("main_window_visible")
            QTimer.singleShot(0, self._startup_interactive)

    def _startup_interactive(self):
        self._startup_trace.mark("time_to_interactive")
        self._startup_trace.report("interactive")

    def _welcome_preflight(self):
        self.show_smart_detection()
        if self._session:
            self._session.analysis_panel.tabs.setCurrentIndex(1)

    def _welcome_tool(self, key):
        if key == "composition":
            self._open_composition()
            return
        if key == "merge":
            self._merge_pdfs()
            return
        self._pending_welcome_tool = key
        self._open_dialog()
        if not self._queued_open_paths and not self._open_queue_scheduled:
            self._pending_welcome_tool = None

    def _open_composition(self):
        if self._pdf_only_window:
            primary = self.document_windows.primary
            self.document_windows.focus(primary)
            primary._open_composition()
            return
        from composition.enabled import is_enabled
        if not is_enabled():
            return
        controller = getattr(self, "_mode_controller", None)
        if controller:
            controller.request_mode("designer")

    def _open_dialog(self) -> None:
        # Multi-select: every chosen file opens in its own tab.
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "Open documents",
            self.settings.get_last_directory(),
            "Supported documents (*.pdf *.ps *.eps);;PDF (*.pdf);;PostScript (*.ps *.eps)",
        )
        if paths:
            self.open_files(paths)

    def _open_postscript(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open PostScript",
            self.settings.get_last_directory(),
            "PostScript (*.ps *.eps)",
        )
        if path:
            self.load_file(path)

    def _search_and_open(self) -> None:
        dialog = SearchOpenDialog(self.settings.get_last_directory(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.selected_path:
            return
        if dialog.open_in_new_tab:
            self.open_in_new_tab(dialog.selected_path)
        else:
            self.load_file(dialog.selected_path)

    def _load_file_sync(self, path: str) -> None:
        if self._printing:
            return
        if self._session is not None and self._session.engine.is_loaded():
            if not self._confirm_discard_changes():
                return
        created = self._session is None
        session = self._session or self._create_session()
        try:
            loaded = self._load_path(session, path)
        except Exception as exc:
            # Never let an unexpected open failure escape the slot (qFatal).
            log_failure('viewer.load_file: fallback after failure', 10)
            loaded = False
            self._error("Open failed", str(exc))
        if not loaded and created and not session.engine.is_loaded():
            # Remove the placeholder tab a failed open left behind so the
            # user is not stuck with an unclosable empty tab.
            self.close_document(session)

    def _load_path(self, session: DocumentSession, path: str) -> bool:
        source = Path(path).expanduser().resolve()
        if not source.is_file():
            self._error("Open failed", f"The file does not exist:\n{source}")
            return False
        if source.suffix.casefold() not in {".pdf", ".ps", ".eps"}:
            self._error("Open failed", "Choose a PDF, PostScript, or EPS file.")
            return False
        self.workspace.set_current_session(session)
        self._session = session
        if source.suffix.lower() in {".ps", ".eps"}:
            handle, temp_name = tempfile.mkstemp(suffix=".pdf")
            os.close(handle)
            try:
                convert_postscript(source, temp_name)
                return self._open_pdf(session, temp_name, display_path=source)
            except Exception as exc:
                log_failure('viewer._load_path: fallback after failure', 10)
                self._error("PostScript conversion failed", str(exc))
                return False
            finally:
                Path(temp_name).unlink(missing_ok=True)
        return self._open_pdf(session, str(source), display_path=source)

    def _open_pdf(
        self,
        session: DocumentSession,
        path: str,
        display_path: Path,
        *,
        reset_history: bool = True,
        announce: bool = True,
        preserve_save_context: bool = False,
        restored_modified: bool = True,
    ) -> bool:
        # Background canvas renders hold the live document; wait for them
        # before replacing it.
        opened = PdfEngine()
        password: str | None = None
        while True:
            try:
                opened.open(path, password)
                break
            except PdfPasswordRequired:
                password, accepted = ask_password(
                    self,
                    "Encrypted PDF",
                    "Password (ASCII characters only)",
                )
                if not accepted:
                    opened.close()
                    return False
            except PdfInvalidPassword:
                self.info_bar.show_message("The password is not valid.", "error")
                password = None
            except Exception as exc:
                log_failure('viewer._open_pdf: fallback after failure', 10)
                opened.close()
                self._error("Open failed", str(exc))
                return False
        if preserve_save_context:
            opened.inherit_save_context(
                session.engine, modified=restored_modified
            )
        self._replace_session_engine(session, opened)
        return self._complete_pdf_open(
            session,
            display_path,
            reset_history=reset_history,
            announce=announce,
        )

    def _replace_session_engine(
        self,
        session: DocumentSession,
        opened: PdfEngine,
        *,
        close_previous: bool = True,
    ) -> None:
        from core.reader_lifetime import pause_readers
        canvases = self._document_canvases(session)
        with pause_readers((*canvases, session.nav_panel.thumbnails)):
            self._replace_session_engine_paused(session, opened, close_previous=close_previous)

    def _replace_session_engine_paused(self, session, opened, *, close_previous=True):
        """Release all old-document readers before deleting its temp copy."""
        dependent_hosts = [
            host
            for host in self._sessions
            if host is not session and host.split_source_session is session
        ]
        if not close_previous:
            # Undo/rollback callers retain ownership and may close the previous
            # engine themselves; finish its readers before handing it back.
            for canvas in self._document_canvases(session):
                canvas.wait_for_renders()
            session.nav_panel.thumbnails.quiesce_renders()
        readers = session.canvas.reader_events() + session.nav_panel.thumbnails.reader_events()
        for host in dependent_hosts:
            if host.split_canvas is not None:
                readers += host.split_canvas.reader_events()
                host.split_canvas.clear(wait=False)
        session.canvas.clear(wait=False)
        if (
            session.split_canvas is not None
            and session.split_source_session is None
        ):
            readers += session.split_canvas.reader_events()
            session.split_canvas.clear(wait=False)
        session.nav_panel.thumbnails.quiesce_renders(wait=False)
        previous = session.engine
        if session.form_draft is not None:
            preview = session.form_draft.preview
            session.form_draft.preview = None
            if preview is not None:
                after_readers(readers, preview.close)
            session.form_draft = None
            session.form_mode_active = False
        opened.set_mutation_recorder(session.undo_stack.push_bytes)
        session.engine = opened
        if close_previous:
            after_readers(readers, previous.close)
        for host in dependent_hosts:
            host.set_split_source(session)

    def _complete_pdf_open(
        self,
        session: DocumentSession,
        display_path: Path,
        *,
        reset_history: bool = True,
        announce: bool = True,
    ) -> bool:
        trace = getattr(session.engine, "open_trace", PerformanceTrace("open_document"))
        session.large_document = session.engine.page_count > LARGE_DOCUMENT_PAGES
        session._open_trace = trace
        trace.values["large_document"] = session.large_document
        ui_started = perf_counter()
        self.workspace.set_current_session(session)
        self._session = session
        # Keep the user-facing source path when a PostScript temp PDF was used.
        if display_path.suffix.lower() == ".pdf":
            self.settings.add_recent_file(display_path)
        else:
            self.engine.detach_save_target()
        self._display_path = display_path
        self.settings.set_last_directory(display_path.parent)
        if reset_history:
            self._undo_stack.clear()
        self._update_undo_actions()
        self.workspace.set_recent_files(self.settings.recent_files(), self.settings.get("recent_file_info", {}))
        zoom = self.settings.get_zoom_ratio()
        old_callback = getattr(session, "_first_page_callback", None)
        if old_callback is not None:
            session.canvas.pageRendered.disconnect(old_callback)
            session._first_page_callback = None
        render_started = perf_counter()
        def first_page(page):
            if (page != session.canvas.current_page or session.engine is not opened_engine
                    or session not in self._sessions or self._closing):
                return
            session.canvas.pageRendered.disconnect(first_page)
            session._first_page_callback = None
            trace.values["first_page_render"] = round(session.canvas.last_render_ms, 3)
            trace.values["first_page_delivery"] = round((perf_counter() - render_started) * 1000, 3)
            trace.mark("time_to_first_page")
            trace.values["first_visible_page"] = page + 1
            trace.report("first_page")
            log_lifecycle("open.first_page", request=getattr(session, "_open_request_id", 0),
                          session=id(session), generation=session.canvas._generation, page=page)
            session.nav_panel.thumbnails.enable_rendering()
            if announce:
                self.info_bar.show_message(f"✅ Loaded: {display_path.name}", "success", 2500)
            QTimer.singleShot(0, lambda: self._cache_recent_preview(session, opened_engine))
        opened_engine = session.engine
        session._first_page_callback = first_page
        session.canvas.pageRendered.connect(first_page)
        with trace.span("page_model"):
            session.canvas.load_doc(self.engine.document, zoom)
        if (
            session.split_canvas is not None
            and session.split_source_session is None
        ):
            session.split_canvas.load_doc(self.engine.document, zoom)
            session.split_canvas.set_page(0, emit=False)
        temp_path = self.engine.temp_path
        with trace.span("thumbnail_panel"):
            if temp_path:
                self.workspace.nav_panel.load_document(
                    str(temp_path), self.engine.page_count, self.engine.password, defer_render=True
                )
        with trace.span("navigation"):
            self._load_navigation()
        self.workspace.show_document(True)
        self._page = 0
        self._set_document_available(True)
        self._sync_modified_state()
        self.bottom_bar.set_document_info(
            display_path.name, self.engine.page_count, str(display_path)
        )
        with trace.span("inspector"):
            self.context_panel.set_page_count(self.engine.page_count)
        with trace.span("search_text"):
            self._update_page_state()
        self.context_panel.refresh_annotation_list([])
        self._refresh_all_split_source_choices()
        trace.values["page_analysis"] = "on_demand"
        trace.values["ui_refresh"] = round((perf_counter() - ui_started) * 1000, 3)
        def interactive():
            if session in self._sessions and session.engine is opened_engine and not self._closing:
                trace.mark("time_to_interactive")
                trace.report("interactive")
        QTimer.singleShot(0, interactive)
        return True

    def _cache_recent_preview(self, session, engine):
        if self._closing or session not in self._sessions or session.engine is not engine:
            return
        path = str(session.display_path)
        details = dict(self.settings.get("recent_file_info", {}) or {})
        view = session.canvas._page_views.get(0)
        if path not in details or view is None or view.overlay._pixmap is None:
            return
        image = view.overlay._pixmap.toImage().scaled(32, 44, Qt.AspectRatioMode.KeepAspectRatio,
                                                    Qt.TransformationMode.SmoothTransformation)
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if image.save(buffer, "PNG"):
            details[path] = dict(details[path], thumbnail=base64.b64encode(bytes(data)).decode("ascii"))
            self.settings.set("recent_file_info", details)
            self.workspace._empty._on_recent_thumb(path, image)
        buffer.close()

    def save_file(self) -> None:
        if not self.engine.is_loaded():
            return
        if not self.engine.original_path:
            self.save_as_file()
            return
        if not self._confirm_form_draft_for_save():
            return
        try:
            target = self.engine.save()
            self._display_path = target
            self._sync_modified_state()
            self.info_bar.show_message(f"💾 Saved: {target.name}", "success")
        except Exception as exc:
            log_failure('viewer.save_file: fallback after failure', 10)
            self._error("Save failed", str(exc))

    def save_as_file(self) -> None:
        if not self.engine.is_loaded():
            return
        if not self._confirm_form_draft_for_save():
            return
        original = self.engine.original_path
        initial = start_in_save_directory(
            self,
            original.name if original else "document.pdf",
            original.parent if original else None,
        )
        path, _ = QFileDialog.getSaveFileName(
            self, "Save PDF As", initial, "PDF (*.pdf)"
        )
        if not path:
            return
        remember_save_directory(self, path)
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            target = self.engine.save_as(path)
            self.settings.add_recent_file(target)
            self.bottom_bar.set_document_info(
                target.name, self.engine.page_count, str(target)
            )
            self._display_path = target
            self._sync_modified_state()
            self.info_bar.show_message(f"💾 Saved as: {target.name}", "success")
        except Exception as exc:
            log_failure('viewer.save_as_file: fallback after failure', 10)
            self._error("Save failed", str(exc))

    def close_document(self, session: DocumentSession | None = None) -> None:
        if self._mutation_controller.active:
            self.info_bar.show_message("Wait for the PDF operation before closing this tab.", "warning")
            return
        if self._printing:
            return
        target = session or self._session
        if target is None:
            return
        previous = self._session
        self._session = target
        if not self._confirm_discard_changes():
            # A cancelled background-tab close must not leave the active
            # session pointing at a tab that is not the visible one.
            self._session = previous
            return
        if target.editable_split is not None:
            self.workspace.end_pair()
        for host in self._sessions:
            if host is not target and host.split_source_session is target:
                host.set_split_source(None)
        self._pending_searches.pop(id(target), None)
        search_task = self._search_tasks.get(id(target))
        if search_task is not None:
            search_task.cancel()
        self._sessions = [item for item in self._sessions if item is not target]
        self.workspace.close_tab(target)
        target.close()
        self._refresh_all_split_source_choices()
        remaining = self.workspace.current_session()
        if remaining is not None:
            self._session = remaining
            self._on_tab_changed(remaining)
        else:
            self._session = None
            self._hide_context()
            self._set_document_available(False)
            self.bottom_bar.set_document_info("No document", 0)
            self.bottom_bar.set_page_size(0, 0)
            self._sync_modified_state()
        self._update_undo_actions()

    def _confirm_discard_changes(self) -> bool:
        if not self._confirm_form_draft_for_close():
            return False
        if not self.engine.is_modified:
            return True
        answer = QMessageBox.question(
            self,
            "Unsaved changes",
            "Save changes before closing this document?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if answer == QMessageBox.StandardButton.Save:
            self.save_file()
            return not self.engine.is_modified
        return answer == QMessageBox.StandardButton.Discard

    def _set_document_available(self, available: bool) -> None:
        self.command_bar.set_document_available(available)
        engine = self.engine
        encrypted = engine.is_encrypted() if available and engine else False
        self.side_panel.set_document_available(
            available,
            encrypted=encrypted,
        )
        nav = self.workspace.nav_panel
        if nav is not None:
            nav.set_document_available(available)
        for action in (
            self.save_action,
            self.save_as_action,
            self.save_all_action,
            self.print_action,
            self.close_action,
            self.encrypt_action,
            self.find_action,
            self.rotate_action,
            self.insert_action,
            self.delete_action,
            self.extract_action,
            self.split_pages_action,
            self.undo_history_action,
            self.show_labels_action,
            self.split_action,
            self.split_sync_page_action,
            self.split_sync_zoom_action,
            self.split_open_document_action,
            *self._split_orientation_actions,
            self.fit_width_action,
            self.fit_page_action,
            self.actual_size_action,
            self.zoom_in_action,
            self.zoom_out_action,
            *self._layout_actions,
            *self._tool_actions,
        ):
            action.setEnabled(available)
        self.decrypt_action.setEnabled(available and encrypted)
        self.split_reset_action.setEnabled(
            available and self._session is not None and self._session.has_split
        )
        self.split_open_document_action.setEnabled(
            available and self._session is not None and self._session.has_split
            and self._session.editable_split is None
        )
        if not available:
            self.split_action.setChecked(False)

    def _sync_modified_state(self) -> None:
        session = self._session
        if session is None or not session.engine.is_loaded():
            self.setWindowModified(False)
            self.setWindowTitle("PDFDocuEdit Pro")
            self.command_bar.set_window_title("PDFDocuEdit Pro")
            return
        if session.nav_panel.outline.isVisible():
            session.nav_panel.outline.follow(session.engine)
        if session.nav_panel.layers.isVisible():
            session.nav_panel.layers.follow(session.engine, session.page)
        finding_set = session.analysis_panel.finding_set()
        if finding_set and finding_set.is_stale(
            session.engine.document_id, session.engine.revision
        ):
            session.analysis_panel.mark_stale()

        if session.search_panel.result_identity() not in {
            None, (session.engine.document_id, session.engine.revision)
        }:
            session.search_panel.invalidate_results()

        if session.form_draft is not None and session.form_mode_active:
            self._form_panel_sync(session)
        modified = session.engine.is_modified
        self.setWindowModified(modified)
        path = session.display_path or session.engine.original_path
        title = f"PDFDocuEdit Pro — {path.name}" if path else "PDFDocuEdit Pro"
        self.setWindowTitle(f"{title}[*]")
        self.command_bar.set_window_title(title, modified)
        self.workspace.update_tab_title(session)

    # --- Navigation and page operations ---------------------------------
    def previous_page(self) -> None:
        self.goto_page(self._page - 1)

    def next_page(self) -> None:
        self.goto_page(self._page + 1)

    def goto_page(self, page: int) -> None:
        engine = self.engine
        canvas = self.workspace.canvas
        if engine is not None and canvas is not None and 0 <= page < engine.page_count:
            canvas.set_page(page)

    def _update_page_state(self) -> None:
        engine = self.engine
        canvas = self.workspace.canvas
        if engine is None or not engine.is_loaded() or canvas is None:
            return
        self.bottom_bar.set_current_page(self._page)
        width, height = engine.get_page_size(self._page)
        self.bottom_bar.set_page_size(width, height)
        panel = self.workspace.nav_panel
        if panel is not None:
            panel.search.set_page_count(engine.page_count)
            panel.search.set_current_page(self._page)
        self.bottom_bar.set_zoom_percent(round(canvas.zoom_ratio * 100))

    def _show_context(self, key: str, title: str | None = None) -> None:
        if self._printing:
            return
        if key != "form" and self._session is not None and self._session.form_mode_active:
            self._set_canvas_tool("browse")
        if not self.engine.is_loaded():
            self.info_bar.show_message("Open a PDF before using page tools.", "warning")
            return
        if self._session is not None:
            self._hide_search_panel(self._session)
        titles = {
            "rotate": "Rotate Pages",
            "insert": "Insert Pages",
            "delete": "Delete Pages",
            "extract": "Extract Pages",
            "sort": "Order Pages",
            "split": "Split PDF",
            "annotate": "Annotation Options",
            "font_inspect": "Font Inspector",
        }
        if self.context_panel.show_tool(key, title or titles.get(key, "Options")):
            self._last_context_key = key
            self.side_panel.set_active_tool(key)
            self.settings.set("right_panel_visible", True)
            if key == "annotate":
                self._refresh_annotate_list()

    def _hide_context(self) -> None:
        if self._session is not None and self._session.form_mode_active:
            self._set_canvas_tool("browse")
        self.context_panel.close_animated()
        self.side_panel.set_active_tool(None)
        self.settings.set("right_panel_visible", False)

    def _pages_from_text(self, value: str) -> list[int]:
        normalized = value.strip().casefold()
        if normalized in {"", "current"}:
            return [self._page]
        if normalized == "all":
            return list(range(self.engine.page_count))
        return parse_page_range(value, self.engine.page_count)

    def _confirm_signature_invalidation(self) -> bool:
        if not self.engine.is_loaded() or not self.engine.has_digital_signatures():
            return True
        answer = QMessageBox.warning(
            self,
            "Signed PDF",
            "This PDF contains a digital signature. Editing or reorganizing pages "
            "will invalidate that signature. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _page_transaction(self, description: str):
        """Compatibility name for page-action callers."""
        return self._mutation_transaction(description)

    def _mutation_transaction(self, description: str):
        return self._mutation_controller.transaction(description)

    def _snapshot_before(self, description: str) -> bool:
        """Save a snapshot of the current *in-memory* document before a change.

        The engine's temp file only reflects the last saved state, so the live
        document must be serialized for undo to capture every pending edit.
        """
        if self.engine is None or not self.engine.is_loaded():
            return False
        if not self._confirm_signature_invalidation():
            return False
        stack = self._undo_stack
        if stack is None:
            return False
        handle, temp_name = tempfile.mkstemp(prefix=".snapshot-", suffix=".pdf")
        os.close(handle)
        try:
            self.engine.snapshot(temp_name)
            stack.push(
                temp_name,
                description,
                modified=self.engine.is_modified,
            )
        finally:
            Path(temp_name).unlink(missing_ok=True)
        self._update_undo_actions()
        return True

    def _update_undo_actions(self) -> None:
        stack = self._undo_stack
        if stack is None:
            self.undo_action.setEnabled(False)
            self.redo_action.setEnabled(False)
            self.undo_action.setText("Undo")
            self.redo_action.setText("Redo")
            self.command_bar.set_undo_redo_enabled(False, False)
            return
        can_undo = stack.can_undo
        can_redo = stack.can_redo
        self.undo_action.setEnabled(can_undo)
        self.redo_action.setEnabled(can_redo)
        self.undo_action.setText(
            f"Undo {stack.undo_description}" if can_undo else "Undo"
        )
        self.redo_action.setText(
            f"Redo {stack.redo_description}" if can_redo else "Redo"
        )
        self.command_bar.set_undo_redo_enabled(can_undo, can_redo)

    def _undo(self) -> bool:
        return self._move_history("undo")

    def _redo(self) -> bool:
        return self._move_history("redo")

    def _move_history(self, direction: str) -> bool:
        return self._mutation_controller.move_history(direction)

    def _restore_history_snapshot(
        self, session: DocumentSession, snapshot_path: Path, *, modified: bool
    ) -> bool:
        return self._mutation_controller.restore_history_snapshot(
            session, snapshot_path, modified=modified
        )

    @staticmethod
    def _capture_canvas_view_state(canvas) -> dict[str, object]:
        return {
            "page": canvas.current_page,
            "zoom": canvas.zoom_ratio,
            "layout": canvas.layout_mode.value,
            "horizontal_scroll": canvas.horizontalScrollBar().value(),
            "vertical_scroll": canvas.verticalScrollBar().value(),
        }

    def _capture_session_view_state(
        self, session: DocumentSession
    ) -> dict[str, object]:
        return {
            "page": session.page,
            "primary": self._capture_canvas_view_state(session.canvas),
            "secondary": (
                self._capture_canvas_view_state(session.split_canvas)
                if session.split_canvas is not None
                else None
            ),
        }

    @staticmethod
    def _restore_canvas_view_state(canvas, state: dict[str, object]) -> None:
        canvas.set_layout_mode(str(state["layout"]), emit=False)
        canvas.set_zoom(float(state["zoom"]), emit=False)
        canvas.set_page(int(state["page"]), emit=False)
        canvas.horizontalScrollBar().setValue(int(state["horizontal_scroll"]))
        canvas.verticalScrollBar().setValue(int(state["vertical_scroll"]))

    def _restore_session_view_state(
        self, session: DocumentSession, state: dict[str, object]
    ) -> None:
        primary = state.get("primary")
        if isinstance(primary, dict):
            self._restore_canvas_view_state(session.canvas, primary)
        secondary = state.get("secondary")
        if session.split_canvas is not None and isinstance(secondary, dict):
            self._restore_canvas_view_state(session.split_canvas, secondary)
        session.page = max(
            0, min(int(state.get("page", 0)), session.engine.page_count - 1)
        )
        session.nav_panel.thumbnails.set_current_page(session.page)
        session.nav_panel.bookmarks.set_current_page(session.page)
        self._update_page_state()
        self._refresh_annotate_list()

    def _rotate_pages(self, pages: str, angle: int) -> None:
        try:
            selected = self._pages_from_text(pages)
            with self._page_transaction("Rotate Pages") as allowed:
                if not allowed:
                    return
                self.engine.rotate_pages(selected, angle)
            self.workspace.canvas.refresh()
            self._sync_modified_state()
            self.info_bar.show_message(
                f"🔄 Rotated {len(selected)} page(s). Save the document to keep the change.",
                "success",
            )
            self._hide_context()
        except Exception as exc:
            log_failure('viewer._rotate_pages: fallback after failure', 10)
            self._error("Rotate failed", str(exc))

    def _delete_pages(self, value: str, *, show_pages: bool = False) -> None:
        try:
            pages = self._pages_from_text(value)
            if not pages:
                raise ValueError("Enter at least one valid page.")
            answer = QMessageBox.question(
                self,
                "Delete pages",
                (f"Delete page(s) {', '.join(str(page + 1) for page in pages)}?"
                 if show_pages else f"Delete {len(pages)} selected page(s)?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            with self._page_transaction("Delete Pages") as allowed:
                if not allowed:
                    return
                self.engine.delete_pages(pages)
            self._after_page_count_change()
            self.info_bar.show_message(
                f"🗑 Deleted {len(pages)} page(s). Save the document to keep the change.",
                "success",
            )
            self._hide_context()
        except Exception as exc:
            log_failure('viewer._delete_pages: fallback after failure', 10)
            self._error("Delete failed", str(exc))

    def _extract_pages(self, value: str) -> None:
        try:
            pages = self._pages_from_text(value)
            if not pages:
                raise ValueError("Enter at least one valid page.")
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Extract Pages",
                start_in_save_directory(
                    self,
                    "extracted-pages.pdf",
                    (
                        self.engine.original_path.parent
                        if self.engine.original_path
                        else None
                    ),
                ),
                "PDF (*.pdf)",
            )
            if path:
                remember_save_directory(self, path)
                if not path.casefold().endswith(".pdf"):
                    path += ".pdf"
                if (
                    self.engine.original_path
                    and Path(path).resolve() == self.engine.original_path
                ):
                    raise ValueError(
                        "Choose a new output file instead of the open PDF."
                    )
                target = self.engine.extract_pages(pages, path)
                self.info_bar.show_message(f"📄 Created {target.name}", "success")
                self._hide_context()
        except Exception as exc:
            log_failure('viewer._extract_pages: fallback after failure', 10)
            self._error("Extract failed", str(exc))

    def _split_pdf(self, every: int) -> None:
        folder = QFileDialog.getExistingDirectory(
            self,
            "Split PDF output folder",
            self.settings.get_last_save_directory(self.settings.get_last_directory()),
        )
        if not folder:
            return
        ranges = [
            (start, min(start + every - 1, self.engine.page_count - 1))
            for start in range(0, self.engine.page_count, every)
        ]
        try:
            outputs = self.engine.split_pdf(ranges, folder)
            self.settings.set_last_save_directory(folder)
            self.info_bar.show_message(f"Created {len(outputs)} PDF files.", "success")
            self._hide_context()
        except Exception as exc:
            log_failure('viewer._split_pdf: fallback after failure', 10)
            self._error("Split failed", str(exc))

    def _insert_pages(self, mode: str, source: str, position: int) -> None:
        if mode == "browse":
            path, _ = QFileDialog.getOpenFileName(
                self,
                "Insert pages from PDF",
                self.settings.get_last_directory(),
                "PDF (*.pdf)",
            )
            if path:
                self.context_panel.set_insert_source(path)
            return
        if not source:
            self.info_bar.show_message("Choose a source PDF first.", "warning")
            return
        try:
            with fitz.open(source) as document:
                pages = list(range(document.page_count))
            with self._page_transaction("Insert Pages") as allowed:
                if not allowed:
                    return
                self.engine.insert_pages(source, pages, position - 1)
            self._after_page_count_change()
            self.info_bar.show_message(
                "Pages inserted. Save the document to keep the change.", "success"
            )
            self._hide_context()
        except Exception as exc:
            log_failure('viewer._insert_pages: fallback after failure', 10)
            self._error("Insert failed", str(exc))

    def _order_pages(self, value: str) -> None:
        try:
            if value == "reverse":
                order = list(reversed(range(self.engine.page_count)))
            else:
                order = [
                    int(part.strip()) - 1 for part in value.split(",") if part.strip()
                ]
            with self._page_transaction("Reorder Pages") as allowed:
                if not allowed:
                    return
                self.engine.reorder_pages(order)
            self.workspace.canvas.set_page(0)
            self._reload_thumbnails(self._session)
            self._sync_modified_state()
            self.info_bar.show_message(
                "🔀 Page order changed. Save the document to keep the change.",
                "success",
            )
            self._hide_context()
        except Exception as exc:
            log_failure('viewer._order_pages: fallback after failure', 10)
            self._error("Reorder failed", str(exc))

    def _after_page_count_change(self) -> None:
        session = self._session
        if session is None or not session.engine.is_loaded():
            return
        session.page = min(session.page, session.engine.page_count - 1)
        canvas = session.canvas
        # The cached page renders are keyed by page index, which is now
        # stale, so the canvas must re-render before scrolling.
        # Rebuild every pane before primary navigation emits synchronization
        # signals; a secondary layout may still reference pages just deleted.
        self._refresh_session_canvases(session)
        canvas.set_page(max(0, session.page))
        name = session.document_name
        path = session.display_path or session.engine.original_path
        self.bottom_bar.set_document_info(
            name, session.engine.page_count, str(path) if path else ""
        )
        self.context_panel.set_page_count(session.engine.page_count)
        session.nav_panel.search.set_page_count(session.engine.page_count)
        session.nav_panel.search.invalidate_results()
        self._reload_thumbnails(session)
        # set_page() does not emit when the page index stays unchanged (the
        # common case when deleting from an Outlook attachment on page 1), so
        # explicitly refresh every page-dependent status control.
        self._update_page_state()
        self._sync_modified_state()

    # --- Search, information and printing -------------------------------
    def search_document(self) -> None:
        if not self.engine.is_loaded():
            self.info_bar.show_message("Open a PDF before searching.", "warning")
            return
        self._show_nav_tab("search")
        self.workspace.nav_panel.search.focus_query()

    def show_document_info(self) -> None:
        session = self._session
        if session is None or not session.engine.is_loaded():
            return
        self._make_document_panel_room()
        self._hide_context()
        self._hide_search_panel(session)
        session.analysis_panel.show()
        sizes = session.tab_widget.sizes()
        total = max(1, session.tab_widget.width())
        if total < 900:
            session.nav_panel.hide()
        nav_width = sizes[0] if sizes and session.nav_panel.isVisible() else 0
        session.tab_widget.setSizes(
            [nav_width, max(120, total - nav_width - 430), 0, 430]
        )
        self._run_analysis_request(session, AnalysisRequest())

    def show_smart_detection(self) -> None:
        session = self._session
        if session is None or not session.engine.is_loaded():
            self.info_bar.show_message(
                "Open a PDF before running detection.", "warning"
            )
            return
        self._make_document_panel_room()
        self._hide_context()
        self._hide_search_panel(session)
        session.analysis_panel.show()
        session.analysis_panel.tabs.setCurrentIndex(2)
        sizes = session.tab_widget.sizes()
        total = max(1, session.tab_widget.width())
        if total < 900:
            session.nav_panel.hide()
        nav_width = sizes[0] if sizes and session.nav_panel.isVisible() else 0
        session.tab_widget.setSizes(
            [nav_width, max(120, total - nav_width - 430), 0, 430]
        )

    def _run_analysis_request(
        self, session: DocumentSession, request: AnalysisRequest
    ) -> None:
        if session not in self._sessions or not session.engine.is_loaded():
            return
        source = session.engine.original_path
        snapshot: tempfile.TemporaryDirectory[str] | None = None
        if source is None or session.engine.is_modified or session.engine.password:
            try:
                fallback = source or Path("document.pdf")
                directory = tempfile.TemporaryDirectory(prefix="pdfdocuedit-analysis-")
                analysis_path = Path(directory.name) / fallback.name
                session.engine.snapshot(analysis_path)
                snapshot = directory
                source = analysis_path
            except Exception as exc:
                log_failure('viewer._run_analysis_request: fallback after failure', 10)
                if snapshot:
                    snapshot.cleanup()
                self._error("Analysis failed", str(exc))
                return
        document_id = session.engine.document_id
        revision = session.engine.revision
        configured_verapdf = self.settings.get("verapdf_path")
        request = replace(
            request,
            original_encrypted=bool(session.engine.password),
            verapdf_path=(
                str(configured_verapdf).strip() if configured_verapdf else None
            ),
        )
        session.analysis_panel.set_running(True)

        def received(report: InspectionReport) -> None:
            if session not in self._sessions:
                return
            session.analysis_panel.set_report(report)
            if report.finding_set.is_stale(
                session.engine.document_id, session.engine.revision
            ):
                session.analysis_panel.mark_stale()

        task = self._run_task(
            "Analyzing PDF",
            _perform_document_analysis,
            str(source),
            document_id,
            revision,
            request,
            on_result=received,
            progress_argument="progress",
            cancel_argument="is_cancelled",
            on_finished=self._safe_cleanup(snapshot) if snapshot else None,
        )
        if task is None:
            session.analysis_panel.status.setText(
                "Another background operation is active. Try again when it finishes."
            )

    def _extract_analysis_pages(
        self, session: DocumentSession, pages: tuple[int, ...]
    ) -> None:
        if session not in self._sessions or not pages:
            return
        self.workspace.set_current_session(session)
        self._session = session
        value = ",".join(str(page + 1) for page in pages)
        self._extract_pages(value)

    def _organize_findings(self, session: DocumentSession, finding_set) -> None:
        if session not in self._sessions:
            return
        if finding_set.is_stale(session.engine.document_id, session.engine.revision):
            session.analysis_panel.mark_stale()
            self.info_bar.show_message(
                "Analysis results are stale. Run the scan again before organizing pages.",
                "warning",
            )
            return
        self.workspace.set_current_session(session)
        self._session = session
        self._organize_pages(preselected_pages=finding_set.pages())

    def print_pdf(self) -> None:
        if self._printing or self._tasks:
            return
        doc = self.engine.document
        if not doc:
            return
        options = PrintOptionsDialog(doc.page_count, self._page, self)
        if options.exec() != QDialog.DialogCode.Accepted or not options.details:
            return
        details = options.details
        self.settings.set_print_profile(details)
        printer = self._create_printer(details)
        name = self._session.document_name if details.get("banner_sheet") else Path(doc.name).name
        # Name the print job after the document (visible in the print queue),
        # matching the legacy version.
        printer.setDocName(name)
        try:
            with DOCUMENT_LOCK:
                snapshot = doc.tobytes()
            self._start_print_jobs(
                [PrintJob(snapshot, name, name, tuple(details["pages"]))], details, printer=printer,
            )
        except Exception as exc:
            log_failure('viewer.print_pdf: fallback after failure', 10)
            self._error("Print failed", str(exc))

    @staticmethod
    def _create_printer(details: dict[str, object]) -> QPrinter:
        name = str(details.get("printer", ""))
        info = QPrinterInfo.printerInfo(name) if name else QPrinterInfo()
        if details.get("require_printer") and info.isNull():
            raise ValueError("The selected printer is no longer available. Choose a printer and try again.")
        printer = (
            QPrinter(info, QPrinter.PrinterMode.HighResolution)
            if not info.isNull()
            else QPrinter(QPrinter.PrinterMode.HighResolution)
        )
        # QPrinter's HighResolution mode follows the driver default, which is
        # not necessarily the quality selected in our dialog. Set the desired
        # raster/output resolution before the painter or page layout starts.
        from dialogs.print_profile import apply_printer_settings
        apply_printer_settings(printer, {**details, "dpi": details.get("dpi", 300)})
        return printer

    @contextmanager
    def _suspend_print_actions(self, allow_browse=True):
        """Hold application commands and editing widgets while an async job owns the UI."""
        printing = self._printing
        actions = [(action, action.isEnabled()) for action in self._registered_shortcut_actions]
        widgets = [(widget, widget.isEnabled())
                   for widget in (self.command_bar, self.side_panel, self.context_panel,
                                  *(() if allow_browse else (self.workspace,)))]
        canvases = [(canvas, canvas.annotations_editable, canvas.tool_mode)
                    for session in self._sessions
                    for canvas in (session.canvas, session.split_canvas) if canvas is not None]
        self._print_readonly_actions = actions
        self._print_allow_browse = allow_browse
        self._printing = True
        try:
            for action, _ in actions:
                action.setEnabled(False)
            for widget, _ in widgets:
                widget.setEnabled(False)
            for canvas, _, _ in canvases:
                canvas.set_annotations_editable(False)
                canvas.set_tool_mode("hand")
            self._enforce_print_readonly()
            yield
        finally:
            for widget, was_enabled in widgets:
                widget.setEnabled(was_enabled)
            for action, was_enabled in actions:
                action.setEnabled(was_enabled)
            for canvas, editable, tool in canvases:
                canvas.set_annotations_editable(editable)
                canvas.set_tool_mode(tool)
            self._print_readonly_actions = []
            self._printing = printing

    def _enforce_print_readonly(self):
        if not self._printing:
            return
        safe = {"zoom_in", "zoom_out", "fit_width", "fit_page", "actual_size",
                "next_page", "prev_page", "first_page", "last_page", "tab_next", "tab_prev",
                "view_single", "view_continuous", "view_facing", "copy_selection"}
        if not getattr(self, "_print_allow_browse", True):
            safe = set()
        for action, enabled in getattr(self, "_print_readonly_actions", []):
            action.setEnabled(enabled and action.property("commandId") in safe)

    @contextmanager
    def _print_operation(self):
        """Compatibility path for synchronous native painting; never pump GUI events."""
        with self._suspend_print_actions(allow_browse=False), DOCUMENT_LOCK:
            yield

    @staticmethod
    def _print_render_settings(printer, details, painter=None):
        from ui.print_layout import effective_render_settings
        base = PrintRenderSettings(
            printer.resolution(), 1, 1, 0, 0,
            int(details["scale_mode"]), float(details["scale"]), bool(details["center"]),
            float(details["offset_x"]), float(details["offset_y"]),
        )
        return effective_render_settings(printer, base, painter)

    def _start_print_jobs(self, jobs, details, *, printer=None, dialog=None):
        if self._printing or self._tasks:
            return
        details = dict(details)
        banner_enabled = bool(details.get("banner_sheet"))
        details["banner_batch"] = dialog is not None
        guard = ExitStack()
        guard.enter_context(self._suspend_print_actions())
        from ui.print_layout import PrintLayoutPolicy
        layout_policy = PrintLayoutPolicy(self, batch=dialog is not None)
        confirmed = False
        native_layout = None
        batch_printer = getattr(dialog, "selected_printer", None)
        if batch_printer is not None:
            from dialogs.print_profile import apply_printer_settings
            apply_printer_settings(batch_printer, details, dialog.selected_printer_profile)

        def paper_log(message):
            if dialog is not None and hasattr(dialog, "log_message"):
                dialog.log_message(message)
            else:
                self.bottom_bar.set_status(message)

        def make_printer(job, prepared):
            nonlocal confirmed, native_layout, batch_printer
            if batch_printer is None:
                batch_printer = printer if printer is not None else self._create_printer(details)
            result = batch_printer
            result.setDocName(job.name)
            page = fitz.Rect(0, 0, *prepared.first_size)
            effective = details
            if native_layout is not None:
                if result.setPageLayout(native_layout) is False:
                    raise ValueError("The printer did not accept the confirmed batch layout.")
                # The native dialog's explicit orientation applies to every
                # file, even when the app originally requested Automatic.
                from PyQt6.QtGui import QPageLayout
                orientation = (2 if native_layout.orientation() == QPageLayout.Orientation.Landscape else 1)
                effective = {**details, "paper": "Printer settings", "orientation": orientation}
            layout_policy.configure(result, page, effective, log=paper_log)
            if not confirmed and details.get("confirm_system_dialog"):
                original_layout = result.pageLayout()
                native = QPrintDialog(result, self)
                native.setWindowTitle("Confirm Batch Print" if dialog is not None else "System Print")
                if hasattr(native, "setOption"):
                    for option in (QPrintDialog.PrintDialogOption.PrintPageRange,
                                   QPrintDialog.PrintDialogOption.PrintSelection,
                                   QPrintDialog.PrintDialogOption.PrintCurrentPage):
                        native.setOption(option, False)
                if native.exec() != QDialog.DialogCode.Accepted:
                    raise TaskCancelled
                # Carry user-confirmed device settings to every file in the batch.
                from dialogs.print_profile import printer_profile
                accepted = printer_profile(result)
                details.update({key: value for key, value in accepted.items()
                                if key not in {"paper", "orientation"}})
                if result.pageLayout() != original_layout:
                    native_layout = result.pageLayout()
                layout_policy.invalidate(result)
                layout_policy.configure(result, page, {**details, **accepted}, log=paper_log)
                if isinstance(dialog, BatchPrintDialog):
                    from dialogs.print_profile import restore_print_profile
                    restore_print_profile(dialog, {**details, **accepted})
                    dialog.selected_printer = result
                    dialog.selected_printer_profile = accepted
            confirmed = True
            return result

        def progress(key, current, total):
            unit = "side" if banner_enabled else "page"
            message = (f"Printing {Path(key).name}: {unit} {current} of {total}"
                       if total else f"Preparing {Path(key).name}…")
            self.task_bar.update_progress(current, total, message)
            self.bottom_bar.set_status(message)
            if dialog is not None:
                dialog.set_file_status(key, message)

        def file_finished(key, status, message):
            if dialog is not None:
                if status == "sent":
                    dialog.mark_file_printed(key)
                elif status == "cancelled":
                    dialog.set_file_status(key, "Cancelled")
                    dialog.log_message("Batch print cancelled.")
                else:
                    if status == "skipped":
                        dialog.set_file_status(key, "Skipped")
                    else:
                        dialog.mark_file_error(key)
                    label = "Skipped" if status == "skipped" else "Failed"
                    dialog.log_message(f"{label} {Path(key).name}: {message}")
            elif status in {"failed", "skipped"}:
                self._error("Print failed", message)

        def finished(sent, failed, skipped, cancelled):
            self._print_controller = None
            try:
                if dialog is not None:
                    if isinstance(dialog, BatchPrintDialog):
                        dialog.cancelRequested.disconnect(self._cancel_tasks)
                    dialog.set_printing(False)
                self.task_bar.clear()
                self.bottom_bar.set_status("Ready")
                self.command_bar.set_work_status("Ready")
            finally:
                guard.close()
                controller.deleteLater()
            summary = f"Sent {sent} PDF file(s); {failed} failed; {skipped} skipped"
            if cancelled:
                summary += ", cancelled before completion"
            if dialog is not None:
                dialog.log_message(summary + ".")
            self.info_bar.show_message(summary + ".", "warning" if cancelled or failed or skipped else "success")

        try:
            controller = PrintController(
                jobs, make_printer, lambda value: self._print_render_settings(value, details),
                parent=self, thread_pool=self._thread_pool,
                should_cancel=dialog.cancel_requested if dialog is not None else None,
                confirm_layout=layout_policy.confirm_effective,
                banner_options=details if banner_enabled else None,
            )
            self._print_controller = controller
            controller.progress.connect(progress)
            controller.file_finished.connect(file_finished)
            controller.finished.connect(finished)
            if dialog is not None:
                dialog.set_printing(True)
                if isinstance(dialog, BatchPrintDialog):
                    dialog.cancelRequested.connect(self._cancel_tasks)
            self.task_bar.start("Printing", cancellable=True)
            self.command_bar.set_work_status("Printing")
            controller.start()
            return controller
        except Exception:
            self._print_controller = None
            guard.close()
            self.task_bar.clear()
            if dialog is not None:
                dialog.set_printing(False)
            raise

    def _paint_documents(
        self,
        printer: QPrinter,
        documents: list[tuple[fitz.Document, list[int], str]],
        details: dict[str, object],
        log=None,
        progress=None,
        should_cancel=None,
    ) -> None:
        """Paint each page of each document onto the printer.

        ``log`` receives progress lines. ``progress`` receives
        ``(document_index, page_number, page_count)`` before each page is
        drawn. ``should_cancel`` is polled between pages; returning True
        stops the job after the current page.
        """
        with self._print_operation():
            painter = QPainter(printer)
            if not painter.isActive():
                raise RuntimeError("The selected printer could not start a print job.")
            try:
                output_index = 0
                for document_index, (document, pages, name) in enumerate(documents):
                    if log:
                        log(f"Printing {name} ({len(pages)} page(s))…")
                    for page_number in pages:
                        if should_cancel is not None and should_cancel():
                            return
                        page = document.load_page(page_number)
                        if progress:
                            progress(document_index, page_number, len(pages))
                        # Qt applies one page layout per print job; the caller
                        # configures it before the first page, so mid-job changes
                        # would be ignored anyway.
                        if output_index and not printer.newPage():
                            raise RuntimeError(
                                "The printer could not create the next page."
                            )
                        self._draw_print_page(painter, printer, page, details)
                        output_index += 1
                        if should_cancel is not None and should_cancel():
                            return
            finally:
                painter.end()

    @staticmethod
    def _draw_print_page(
        painter: QPainter,
        printer: QPrinter,
        page: fitz.Page,
        details: dict[str, object],
    ) -> None:
        settings = PDFViewer._print_render_settings(printer, details, painter)
        image, x, y = render_page_image(page, settings)
        painter.drawImage(x, y, image)

    @staticmethod
    def _configure_print_layout(
        printer: QPrinter, page: fitz.Page | fitz.Rect, details: dict[str, object]
    ) -> None:
        from ui.print_layout import apply_page_layout
        apply_page_layout(printer, page if isinstance(page, fitz.Rect) else page.rect, details)

    # --- Tools -----------------------------------------------------------
    ANNOTATION_TOOL_KEYS = {
        "highlight",
        "underline",
        "strikeout",
        "squiggly",
        "note",
        "ink",
        "rect",
        "line",
        "arrow",
        "ellipse",
        "polygon",
        "freetext_typewriter",
        "freetext_box",
        "freetext_callout",
        "redact",
        "stamp",
        "signature",
        "image",
        "watermark",
    }

    def _tool_requested(self, key: str) -> None:
        if self._printing:
            return
        if key != "fill_form" and self._session is not None and self._session.form_mode_active:
            self._set_canvas_tool("browse")
        if key in self.ANNOTATION_TOOL_KEYS:
            self._activate_annotation_tool(key)
            return
        handlers = {
            "search": self.search_document,
            "batch_redaction_review": self._batch_redaction_review,
            "font_inspect": self._activate_font_inspector,
            "rotate": lambda: self._show_context("rotate"),
            "insert": self._insert_pages_dialog,
            "delete": self._delete_pages_dialog,
            "extract": self._extract_pages_dialog,
            "order": lambda: self._show_context("sort"),
            "sort": self._organize_pages,
            "fill_form": self._fill_form,
            "compare_pdf": self._compare_pdf,
            "split": self._split_dialog,
            "info": self.show_document_info,
            "smart_detection": self.show_smart_detection,
            "pdf_to_word": self._pdf_to_word,
            "office_to_pdf": self._office_to_pdf,
            "txt_to_pdf": self._txt_to_pdf,
            "postscript": self._postscript_to_pdf,
            "page_report": self._page_report,
            "extract_text": self._extract_text,
            "merge": self._merge_pdfs,
            "overlay": self._overlay_pdf,
            "compress": self._compress_pdf,
            "flatten": self._flatten_annotations,
            "pdf_repair": lambda: self._open_pdf_operation("repair"),
            "font_preflight": self._open_font_preflight,
            "pdf_production": self._open_pdf_production,
            "deep_search": self._deep_search,
            "ocr": self._ocr,
            "merge_sheet": self._merge_sheets,
            "barcode": self._scan_barcodes,
            "barcode_batch": self._scan_barcodes_batch,
            "encrypt": self._encrypt_pdf,
            "decrypt": self._decrypt_pdf,
            "diagnostics": lambda: DiagnosticsDialog(self).exec(),
            "find_file": self._search_and_open,
            "batch_print": self._batch_print,
        }
        handler = handlers.get(key)
        if handler:
            try:
                handler()
            finally:
                if key not in {"rotate", "font_inspect", "fill_form"}:
                    self.side_panel.set_active_tool(None)

    # --- P3: annotations and content editing -----------------------------
    def _activate_font_inspector(self) -> None:
        if not self.engine.is_loaded():
            self.info_bar.show_message(
                "Open a PDF before inspecting text fonts.", "warning"
            )
            return
        self._set_canvas_tool("font_inspect")
        self.context_panel.set_font_inspection(None)
        self._show_context("font_inspect")
        self.side_panel.set_active_tool("font_inspect")
        self.bottom_bar.set_status(
            "Font Inspector: click text to identify its PDF font, size and color."
        )

    def _handle_font_inspection(
        self,
        host: DocumentSession,
        canvas,
        page_number: int,
        point: fitz.Point,
    ) -> None:
        source = self._external_split_source(host, canvas) or host
        if not source.engine.is_loaded() or not (
            0 <= int(page_number) < source.engine.page_count
        ):
            return
        with DOCUMENT_LOCK:
            page = source.engine.document.load_page(int(page_number))
            inspection = inspect_font_at(page, fitz.Point(point))
        for candidate in (host.canvas, host.split_canvas):
            if candidate is not None and candidate is not canvas:
                candidate.clear_font_inspection()
        if inspection is None:
            canvas.clear_font_inspection()
            self.context_panel.set_font_inspection(None, no_hit=True)
            self.bottom_bar.set_status(
                "Font Inspector: no selectable PDF text at that position."
            )
            return
        canvas.show_font_inspection(
            int(page_number), fitz.Rect(inspection["bbox"])
        )
        self.context_panel.set_font_inspection(inspection)
        self._show_context("font_inspect")
        self.side_panel.set_active_tool("font_inspect")
        self.bottom_bar.set_status(
            "Font Inspector: "
            f"{inspection['display_font']} · {float(inspection['size']):.2f} pt"
        )

    def _apply_inspected_font(
        self, tool: str, inspection: dict[str, object]
    ) -> None:
        if tool not in {"freetext_typewriter", "freetext_box"}:
            return
        if not inspection.get("usable_for_annotations"):
            self.info_bar.show_message(
                "That PDF font is not installed and cannot be reused for a new annotation.",
                "warning",
            )
            return
        defaults = self.settings.get("annotation_defaults", {}) or {}
        defaults = dict(defaults) if isinstance(defaults, dict) else {}
        current = defaults.get(tool, {})
        values = dict(current) if isinstance(current, dict) else {}
        values.update(
            {
                "font": str(inspection.get("suggested_font") or "Helv"),
                "font_size": max(1.0, float(inspection.get("size") or 11.0)),
                "stroke": str(inspection.get("color") or "#202124"),
            }
        )
        defaults[tool] = values
        self.settings.set("annotation_defaults", defaults)
        self._activate_annotation_tool(tool)
        self.info_bar.show_message(
            f"Using {values['font']} at {values['font_size']:.2f} pt for new text annotations.",
            "success",
        )

    def _copy_inspected_font_name(self, name: str) -> None:
        QApplication.clipboard().setText(name)
        self.info_bar.show_message(f"Copied font name: {name}", "success")

    def _activate_annotation_tool(self, key: str) -> None:
        if key == "watermark":
            self.side_panel.set_active_tool(None)
            self._show_watermark_dialog()
            return
        if not self.engine.is_loaded():
            self.info_bar.show_message("Open a PDF before annotating.", "warning")
            return
        defaults = self.settings.get("annotation_defaults", {}) or {}
        saved_values = defaults.get(key, {}) if isinstance(defaults, dict) else {}
        values = dict(saved_values) if isinstance(saved_values, dict) else {}
        text_defaults = key.startswith("freetext_") and not values
        values = {
            "stroke": values.get("stroke", "#202124" if text_defaults else "yellow"),
            "fill": values.get(
                "fill",
                "#fff4b8"
                if text_defaults and key != "freetext_typewriter"
                else "",
            ),
            "opacity": values.get("opacity", 1.0),
            "width": values.get("width", 1.5),
            "font": values.get("font", "Helv"),
            "font_size": values.get("font_size", 14.0 if text_defaults else 11.0),
            "alignment": values.get("alignment", 0),
            "rotation": values.get("rotation", 0),
            "keep_aspect": values.get("keep_aspect", True),
        }
        self._set_canvas_tool(key)
        self.context_panel.set_annotation_tool(key)
        self.context_panel.set_annotation_defaults(values)
        canvas_values = dict(values)
        canvas_values["color"] = canvas_values.pop("stroke")
        for canvas in self._session_canvases(self._session):
            canvas.set_annotation_options(**canvas_values)
        if key == "stamp":
            stamp_kind, stamp_image = self.context_panel.current_stamp()
            for canvas in self._session_canvases(self._session):
                canvas.set_annotation_options(
                    stamp_kind=stamp_kind,
                    stamp_image_path=stamp_image,
                )
        self._show_context("annotate")
        self.side_panel.set_active_tool(key)
        if key == "polygon":
            self.bottom_bar.set_status(
                "Polygon: click each vertex; double-click or right-click to finish."
            )
        elif key == "freetext_callout":
            self.bottom_bar.set_status(
                "Callout: drag the text box; an arrow leader is added automatically."
            )

    def _set_annot_color(self, value: str) -> None:
        for canvas in self._session_canvases(self._session):
            canvas.set_annotation_options(color=value)

    def _set_annot_width(self, value: float) -> None:
        for canvas in self._session_canvases(self._session):
            canvas.set_annotation_options(width=float(value))

    def _set_annot_style(self, values: dict[str, object]) -> None:
        session = self._session
        if session is None:
            return
        options = dict(values)
        options["color"] = options.pop("stroke", "yellow")
        for canvas in self._session_canvases(session):
            canvas.set_annotation_options(**options)
        tool = str(session.canvas.tool_mode)
        if tool not in self.ANNOTATION_TOOL_KEYS:
            return
        defaults = self.settings.get("annotation_defaults", {}) or {}
        defaults = dict(defaults) if isinstance(defaults, dict) else {}
        defaults[tool] = dict(values)
        self.settings.set("annotation_defaults", defaults)

    def _set_stamp_kind(self, value: str) -> None:
        for canvas in self._session_canvases(self._session):
            canvas.set_annotation_options(stamp_kind=value)

    def _set_stamp_image(self, value: str) -> None:
        for canvas in self._session_canvases(self._session):
            canvas.set_annotation_options(stamp_image_path=value)

    def _load_custom_stamps(self, selected: str = "") -> None:
        self.context_panel.set_custom_stamps(
            self.settings.get_custom_stamps(), selected=selected
        )

    def _add_custom_stamp(self) -> None:
        source_value, _ = QFileDialog.getOpenFileName(
            self,
            "Choose Custom Stamp Image",
            self.settings.get_last_directory(),
            "Images (*.png *.jpg *.jpeg)",
        )
        if not source_value:
            return
        source = Path(source_value).expanduser().resolve()
        image = QImage(str(source))
        if not source.is_file() or image.isNull():
            self._error("Custom stamp", "Choose a valid PNG or JPG image.")
            return
        name, accepted = QInputDialog.getText(
            self,
            "Custom Stamp Name",
            "Name",
            text=source.stem,
        )
        name = " ".join(name.split())[:60]
        if not accepted or not name:
            return
        stamps = self.settings.get_custom_stamps()
        if any(existing.casefold() == name.casefold() for existing in stamps):
            self._error("Custom stamp", f'A custom stamp named "{name}" already exists.')
            return
        stamp_dir = self.settings.path.parent / "stamps"
        stamp_dir.mkdir(parents=True, exist_ok=True)
        target = stamp_dir / f"{uuid.uuid4().hex}{source.suffix.casefold()}"
        try:
            shutil.copy2(source, target)
            stamps[name] = str(target.resolve())
            self.settings.set_custom_stamps(stamps)
        except OSError as exc:
            target.unlink(missing_ok=True)
            self._error("Custom stamp", f"Could not import the stamp image:\n{exc}")
            return
        self._load_custom_stamps(selected=name)
        kind, image_path = self.context_panel.current_stamp()
        self._set_stamp_kind(kind)
        self._set_stamp_image(image_path)
        self.info_bar.show_message(f"Custom stamp added: {name}", "success")

    def _add_custom_text_stamp(self) -> None:
        text, accepted = QInputDialog.getMultiLineText(
            self,
            "Custom Text Stamp",
            "Stamp text (up to 3 lines)",
        )
        text = "\n".join(line.strip() for line in text.strip().splitlines())
        if not accepted or not text:
            return
        wrapped: list[str] = []
        for line in text.splitlines():
            wrapped.extend(textwrap.wrap(line, width=24) or [""])
        display_lines = wrapped[:3]
        if len(wrapped) > 3:
            display_lines[-1] = display_lines[-1].rstrip("…") + "…"
        stamp_text = "\n".join(display_lines)
        default_name = " ".join(text.split())[:40]
        name, named = QInputDialog.getText(
            self,
            "Custom Stamp Name",
            "Name",
            text=default_name,
        )
        name = " ".join(name.split())[:60]
        if not named or not name:
            return
        stamps = self.settings.get_custom_stamps()
        if any(existing.casefold() == name.casefold() for existing in stamps):
            self._error("Custom stamp", f'A custom stamp named "{name}" already exists.')
            return
        stamp_dir = self.settings.path.parent / "stamps"
        stamp_dir.mkdir(parents=True, exist_ok=True)
        target = stamp_dir / f"{uuid.uuid4().hex}.png"
        try:
            self._render_text_stamp(stamp_text, target)
            stamps[name] = str(target.resolve())
            self.settings.set_custom_stamps(stamps)
        except OSError as exc:
            target.unlink(missing_ok=True)
            self._error("Custom stamp", f"Could not create the text stamp:\n{exc}")
            return
        self._load_custom_stamps(selected=name)
        kind, image_path = self.context_panel.current_stamp()
        self._set_stamp_kind(kind)
        self._set_stamp_image(image_path)
        self.info_bar.show_message(f"Custom text stamp added: {name}", "success")

    @staticmethod
    def _render_text_stamp(text: str, target: Path) -> None:
        """Render reusable stamp text to a transparent, high-resolution PNG."""
        font = QFont("Arial", 42, QFont.Weight.Bold)
        metrics = QFontMetrics(font)
        lines = text.splitlines() or [text]
        padding_x = 34
        padding_y = 24
        width = max(260, max(metrics.horizontalAdvance(line) for line in lines) + 68)
        height = max(110, metrics.height() * len(lines) + 48)
        image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            color = QColor("#c62828")
            painter.setPen(QPen(color, 5))
            painter.drawRoundedRect(QRectF(3, 3, width - 6, height - 6), 16, 16)
            painter.setFont(font)
            painter.setPen(color)
            painter.drawText(
                QRectF(
                    padding_x,
                    padding_y,
                    width - padding_x * 2,
                    height - padding_y * 2,
                ),
                Qt.AlignmentFlag.AlignCenter,
                text,
            )
        finally:
            painter.end()
        if not image.save(str(target), "PNG"):
            raise OSError("The generated PNG could not be saved.")

    def _remove_custom_stamp(self, name: str) -> None:
        stamps = self.settings.get_custom_stamps()
        path_value = stamps.get(name)
        if not path_value:
            self._load_custom_stamps()
            return
        answer = QMessageBox.question(
            self,
            "Remove custom stamp",
            f'Remove the custom stamp "{name}"?',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        stamps.pop(name, None)
        self.settings.set_custom_stamps(stamps)
        target = Path(path_value).resolve()
        managed_dir = (self.settings.path.parent / "stamps").resolve()
        if target.parent == managed_dir:
            target.unlink(missing_ok=True)
        self._load_custom_stamps()
        self._set_stamp_kind("Draft")
        self._set_stamp_image("")
        self.info_bar.show_message(f"Custom stamp removed: {name}", "success")

    def _set_annot_image(self, value: str) -> None:
        for canvas in self._session_canvases(self._session):
            canvas.set_annotation_options(image_path=value)

    def _handle_annotation(
        self, op: AnnotationOp, session: DocumentSession | None = None
    ) -> None:
        target = session or self._session
        if target is None:
            return
        session = target
        self._session = target
        if not session.engine.is_loaded():
            return
        if op.kind in {"signature", "signature_image", "image"} and not Path(
            op.image_path
        ).is_file():
            path, _ = QFileDialog.getOpenFileName(
                self, "Choose image", "", "Images (*.png *.jpg *.jpeg)"
            )
            if not path:
                return
            self._set_annot_image(path)
            self.context_panel.set_annotate_image(path)
            op = replace(op, image_path=path)
        if op.kind.startswith("freetext_") and not op.text.strip():
            text, accepted = QInputDialog.getMultiLineText(
                self,
                op.description(),
                "Text",
                op.text,
            )
            if not accepted or not text.strip():
                return
            op = replace(op, text=text)

        document = session.engine.document
        if document is None:
            return
        try:
            op = validate_annotation_op(document, op)
        except AnnotationValidationError as exc:
            self.info_bar.show_message(str(exc), "warning")
            return
        try:
            with self._mutation_transaction(op.description()) as allowed:
                if not allowed:
                    return
                apply_annotation(session.engine.document, op)
                session.engine.mark_modified()
        except Exception as exc:
            log_failure('viewer._handle_annotation: fallback after failure', 10)
            self.info_bar.show_message(f"{op.description()} failed: {self._image_failure_detail(exc)}", "error", 0)
            return
        self._refresh_session_canvases(session, {op.page})
        self._sync_modified_state()
        self._refresh_annotate_list()
        if op.kind in {"image", "signature_image"}:
            from core.page_images import list_page_images
            images = list_page_images(session.engine.document.load_page(op.page))
            if images:
                self._set_canvas_tool("browse")
                self._show_context("annotate", "Image Position & Size")
                self.context_panel.select_annotation(op.page, images[-1]["xref"])
                for canvas in self._session_canvases(session):
                    canvas.select_annotation(op.page, images[-1]["xref"])
        message = (
            "Redaction mark added for review. Content has not been removed."
            if op.kind == "redact"
            else f"{op.description()} added. Drag to move, drag a corner to resize, or edit Position & Size."
            if op.kind in {"image", "signature_image"}
            else f"{op.description()} added. Save the document to keep the change."
        )
        self.info_bar.show_message(message, "success")
        return True

    def _handle_note_request(
        self, page: int, point, session: DocumentSession | None = None
    ) -> None:
        target = session or self._session
        if target is None:
            return
        session = target
        self._session = target
        if not session.engine.is_loaded():
            return
        text, accepted = QInputDialog.getText(self, "Sticky Note", "Note text:")
        if not accepted:
            return
        op = AnnotationOp(
            kind="note",
            page=page,
            points=((point.x, point.y),),
            text=text.strip() or "Note",
        )
        self._handle_annotation(op, session)

    def _handle_remove_annotation(self, page_or_xref: int, xref: int | None = None) -> None:
        session = self._session
        if session is None or not session.engine.is_loaded():
            return
        page = session.page if xref is None else int(page_or_xref)
        target_xref = int(page_or_xref) if xref is None else int(xref)
        try:
            with self._mutation_transaction("Remove Annotation") as allowed:
                if not allowed:
                    return
                changed = remove_annotation(
                    session.engine.document.load_page(page), target_xref
                )
                if not changed:
                    raise ValueError("The annotation no longer exists.")
                session.engine.mark_modified()
        except Exception as exc:
            log_failure('viewer._handle_remove_annotation: fallback after failure', 10)
            self.info_bar.show_message(f"Remove annotation failed: {self._image_failure_detail(exc)}", "error", 0)
            return
        self._refresh_session_canvases(session, {page})
        self._sync_modified_state()
        self._refresh_annotate_list()

    def _batch_redaction_review(self) -> None:
        from auth.guard import worker_allowed
        from dialogs.batch_redaction_dialog import BatchRedactionDialog

        session = self._session
        if session is None or not session.engine.is_loaded() or self._tasks or self._printing or not worker_allowed():
            return
        engine = session.engine
        identity = (engine.document_id, engine.revision)

        def current():
            return (not self._closing and worker_allowed() and session in self._sessions and session.engine is engine
                    and identity == (engine.document_id, engine.revision))

        selection = ""
        if session.canvas is not None:
            selection = session.canvas.selected_text()
        if not selection and session.split_canvas is not None and self._external_split_source(session, session.split_canvas) is None:
            selection = session.split_canvas.selected_text()
        dialog = BatchRedactionDialog(engine, session.page, current, self, selected_text=selection)
        dialog.exec()
        dialog.deleteLater()

    def _apply_redactions(self) -> None:
        session = self._session
        if session is None or not session.engine.is_loaded():
            return
        try:
            with DOCUMENT_LOCK:
                mark_count = sum(
                    1
                    for entry in list_document_annotations(session.engine.document)
                    if str(entry.get("kind")) == "Redact"
                )
                spot_images = redaction_spot_image_count(session.engine.document) if mark_count else 0
        except Exception as exc:
            log_failure('viewer._apply_redactions: analysis failure', 10)
            self.info_bar.show_message(f"Cannot analyse redaction images: {exc}", "error", 0)
            return
        if mark_count == 0:
            self.info_bar.show_message("No redaction marks were found.", "warning")
            return
        colour_warning = (
            f"\n\n{spot_images} affected spot-colour image{'s' if spot_images != 1 else ''} "
            "must be converted to process colour at the original resolution for pixel removal. "
            "This changes spot-colour separation and may slightly change edge rendering. "
            "Unmarked images/pages are retained. Review the result before printing."
            if spot_images else ""
        )
        answer = QMessageBox.question(
            self,
            "Apply redaction marks",
            "Permanently remove content covered by every redaction mark?\n\n"
            "This step cannot be reversed after saving. A document snapshot "
            "will be kept for Undo during this session." + colour_warning,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        image_conversions = []
        try:
            with self._mutation_transaction("Apply Redactions") as allowed:
                if not allowed:
                    return
                count = apply_redaction_marks(session.engine.document, image_conversions=image_conversions)
                session.engine.mark_modified(requires_sanitized_save=True)
        except Exception as exc:
            log_failure('viewer._apply_redactions: fallback after failure', 10)
            self.info_bar.show_message(f"Apply redactions failed: {exc}", "error", 0)
            return
        self._refresh_session_canvases(session)
        self._sync_modified_state()
        self._refresh_annotate_list()
        colour_notice = (
            f" Converted {len(image_conversions)} affected spot-colour "
            f"image{'s' if len(image_conversions) != 1 else ''} to process colour for pixel removal."
            if image_conversions else ""
        )
        self.info_bar.show_message(
            f"Applied {count} redaction mark{'s' if count != 1 else ''}. "
            "Save to make the removal permanent." + colour_notice,
            "success",
        )

    def _edit_annotation(
        self, page: int, xref: int, values: dict[str, object]
    ) -> None:
        session = self._session
        if session is None or not session.engine.is_loaded():
            return
        if "rect" in values:
            self._change_annotation_geometry(session, page, xref, values)
            return
        style = AnnotationStyle(
            stroke=str(values.get("stroke") or "yellow"),
            fill=str(values.get("fill") or ""),
            opacity=float(values.get("opacity", 1.0)),
            width=float(values.get("width", 1.5)),
            font=str(values.get("font") or "Helv"),
            font_size=float(values.get("font_size", 11.0)),
            alignment=int(values.get("alignment", 0)),
        )
        try:
            with self._mutation_transaction("Edit Annotation Properties") as allowed:
                if not allowed:
                    return
                changed = update_annotation(
                    session.engine.document.load_page(page),
                    xref,
                    style,
                    text=str(values.get("text", "")),
                )
                if not changed:
                    raise ValueError("The annotation no longer exists.")
                session.engine.mark_modified()
        except Exception as exc:
            log_failure('viewer._edit_annotation: fallback after failure', 10)
            self.info_bar.show_message(f"Edit annotation failed: {exc}", "error", 0)
            return
        self._refresh_session_canvases(session, {page})
        self._sync_modified_state()
        self._refresh_annotate_list()
        self.info_bar.show_message(
            "Annotation properties updated. Save to keep the changes.", "success"
        )

    def _refresh_annotate_list(self) -> None:
        # Page changes, tab switches, and document opening must never scan the PDF.
        session = self._session
        cached = getattr(session, "_annotation_records", None) if session else None
        valid = cached and cached[0] == (session.engine.document_id, session.engine.revision)
        entries = cached[1] if valid else []
        if not valid and session:
            view = session.canvas._page_views.get(session.page)
            if view is not None:
                entries = [dict(entry, page=session.page) for entry in view.overlay._annotations]
        self.context_panel.refresh_annotation_list(entries)

    def _scan_annotations(self) -> None:
        session = self._session
        if session is None or not session.engine.is_loaded() or self._tasks:
            return
        engine = session.engine
        identity = (engine.document_id, engine.revision)
        cached = getattr(session, "_annotation_records", None)
        if cached and cached[0] == identity:
            self.context_panel.refresh_annotation_list(cached[1])
            return

        def scan(progress=None, is_cancelled=None):
            from core.annotations import list_annotations
            entries = []
            count = engine.page_count
            for page_number in range(count):
                if is_cancelled and is_cancelled():
                    return []
                with DOCUMENT_LOCK:
                    if not engine.is_loaded() or (engine.document_id, engine.revision) != identity:
                        return []
                    page = engine.document.load_page(page_number)
                    for entry in list_annotations(page):
                        entries.append(dict(entry, page=page_number))
                if progress and page_number % 100 == 0:
                    progress(page_number + 1, count, "Reading annotations")
            return entries

        def received(entries):
            if session not in self._sessions or session.engine is not engine:
                return
            if (engine.document_id, engine.revision) != identity:
                return
            session._annotation_records = (identity, entries)
            if session is self._session:
                self.context_panel.refresh_annotation_list(entries)

        self._run_task("Reading document annotations", scan, progress_argument="progress",
                       cancel_argument="is_cancelled", on_result=received)

    def _select_annotation(self, page: int, xref: int) -> None:
        session = self._session
        if session is None or not session.engine.is_loaded():
            return
        if session.page != page:
            self.goto_page(page)
        for canvas in self._session_canvases(session):
            canvas.select_annotation(page, xref)

    def _export_annotations(self) -> None:
        if not self.engine.is_loaded():
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export annotations", "annotations.json", "JSON (*.json)"
        )
        if not path:
            return
        try:
            target = export_annotations_json(self.engine.document, path)
            self.info_bar.show_message(f"Annotations exported: {target.name}", "success")
        except Exception as exc:
            log_failure('viewer._export_annotations: fallback after failure', 10)
            self.info_bar.show_message(f"Export annotations failed: {exc}", "error", 0)

    def _import_annotations(self) -> None:
        session = self._session
        if session is None or not session.engine.is_loaded():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Import annotations", "", "JSON (*.json)"
        )
        if not path:
            return
        try:
            with self._mutation_transaction("Import Annotations") as allowed:
                if not allowed:
                    return
                result = import_annotations_json(
                    session.engine.document, path, strict_mutations=True
                )
                imported = int(result["imported"])
                skipped = list(result["skipped"])
                if imported:
                    session.engine.mark_modified()
            if imported:
                self._refresh_session_canvases(session)
                self._sync_modified_state()
                self._refresh_annotate_list()
            self.info_bar.show_message(
                f"Imported {imported} annotation(s); skipped {len(skipped)}.",
                "success" if imported else "warning",
                0 if skipped else 3000,
            )
        except Exception as exc:
            log_failure('viewer._import_annotations: fallback after failure', 10)
            self.info_bar.show_message(f"Import annotations failed: {exc}", "error", 0)

    def _export_annotation_summary(self) -> None:
        if not self.engine.is_loaded():
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export annotation summary", "annotation-summary.md", "Markdown (*.md)"
        )
        if not path:
            return
        try:
            target = export_annotation_summary(self.engine.document, path)
            self.info_bar.show_message(f"Summary exported: {target.name}", "success")
        except Exception as exc:
            log_failure('viewer._export_annotation_summary: fallback after failure', 10)
            self.info_bar.show_message(f"Summary export failed: {exc}", "error", 0)

    def _flatten_annotations(self) -> None:
        self._open_pdf_operation("flatten")

    def _open_pdf_operation(self, operation: str) -> None:
        self._open_pdf_production(operation)

    def _open_font_preflight(self) -> None:
        self._open_pdf_production("fonts")

    def _open_pdf_production(self, section="overview") -> None:
        from ui.merge_controller import MergeController
        from ui.pdf_production_integration import open_production_workspace
        from ui.pdf_production_workspace import PdfProductionWorkspace
        if not getattr(self, "_merge_controller", None):
            self._merge_controller = MergeController(self)
        open_production_workspace(self, PdfProductionWorkspace, section)

    def _font_preflight_page(self, session, page):
        if session in self._sessions and session.engine.is_loaded():
            self._session_goto(session, page)

    def _show_watermark_dialog(self, selected_page: int | None = None, xref: int | None = None) -> None:
        if not self.engine.is_loaded():
            self.info_bar.show_message(
                "Open a PDF before adding a watermark.", "warning"
            )
            return
        from core.watermarks import (
            WatermarkError,
            WatermarkSpec,
            add_watermark,
            list_watermarks,
            remove_watermark,
            watermark_image,
            watermark_spec,
        )
        session, engine = self._session, self.engine
        revision = engine.revision
        current_page = self._page if selected_page is None else selected_page
        dialog = WatermarkDialog(engine.page_count, current_page, self)
        existing = None
        if xref is not None:
            try:
                page = engine.document[current_page]
                existing = next(entry for entry in list_watermarks(page) if entry["xref"] == xref)
                dialog.configure_existing(watermark_spec(page, xref), watermark_image(page, xref), existing["id"])
            except (ValueError, StopIteration) as exc:
                self.info_bar.show_message(str(exc) or "The watermark is no longer available.", "error")
                return
        if hasattr(dialog, "enable_preview"):
            dialog.enable_preview(engine.document, session.canvas)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.details:
            return
        if self._session is not session or self.engine is not engine or engine.revision != revision:
            self.info_bar.show_message("The document changed. Open Watermark again to review the current page.", "warning")
            return
        details = dialog.details
        pages = [current_page] if str(details["pages"]).casefold() == "current" else self._pages_from_text(str(details["pages"]))
        if not pages:
            self.info_bar.show_message("Choose a valid page range.", "warning")
            return
        try:
            with self._mutation_transaction("Watermark") as allowed:
                if not allowed:
                    return
                position = {key: details.get(key, default) for key, default in
                            (("scale", 1.), ("anchor", "centre"), ("x_mm", 0.), ("y_mm", 0.))}
                if existing is not None:
                    from core.watermarks import image_bytes
                    page = engine.document[current_page]
                    image = (image_bytes(details["image"]) if details.get("image") else details.get("image_data"))
                    spec = WatermarkSpec(mode=str(details["mode"]), text=str(details.get("text", "")),
                                         fontsize=float(details.get("fontsize", 64)),
                                         rotation=float(details["rotation"]), opacity=float(details["opacity"]),
                                         image_width_pt=details.get("image_width_pt"),
                                         color=tuple(details.get("color", (.5, .5, .5))), **position)
                    add_watermark(page, spec, image=image, identifier=existing["id"])
                    remove_watermark(page, xref)
                elif details["mode"] == "text":
                    add_watermark_text(
                        self.engine.document,
                        pages,
                        str(details["text"]),
                        fontsize=int(details["fontsize"]),
                        opacity=float(details["opacity"]),
                        rotation=float(details["rotation"]),
                        color=tuple(details.get("color", (.5, .5, .5))),
                        **position,
                    )
                else:
                    add_watermark_image(
                        self.engine.document,
                        pages,
                        str(details["image"]),
                        opacity=float(details["opacity"]),
                        rotation=float(details.get("rotation", 0)),
                        scale=float(position.pop("scale")) * .4,
                        image_data=details.get("image_data"),
                        image_width_pt=details.get("image_width_pt"),
                        **position,
                    )
                self.engine.mark_modified()
        except Exception as exc:
            log_failure('viewer._show_watermark_dialog: fallback after failure', 10)
            cause = exc.__cause__
            detail = f"{cause} {exc}" if isinstance(cause, WatermarkError) else str(exc)
            self._error("Watermark failed", detail)
            return
        self._refresh_session_canvases(self._session)
        self._sync_modified_state()
        self.info_bar.show_message(
            "Watermark applied. Save to keep the change.", "success"
        )

    # --- P1: navigation panels, bookmarks and search --------------------
    def _goto_page_label(self, session: DocumentSession | None = None) -> None:
        session = session or self._session
        if session is None or not session.engine.is_loaded():
            return
        engine = session.engine
        identity = (engine.document_id, engine.revision)
        def current():
            return session is self._session and session.engine is engine and identity == (engine.document_id, engine.revision)
        label, accepted = QInputDialog.getText(self, "Go to Page Label", "PDF page label")
        if not accepted or not label or not current():
            return

        def navigate(matches):
            if not current():
                return
            if not matches:
                self.info_bar.show_message("No page has that PDF label.", "warning")
                return
            if len(matches) == 1:
                self._session_goto(session, matches[0])
                return
            selected, accepted = QInputDialog.getItem(self, "Repeated Page Label", "Actual page number",
                                                      [str(page + 1) for page in matches], editable=False)
            if accepted and current():
                self._session_goto(session, int(selected) - 1)

        self._run_task("Finding PDF page label", engine.find_page_label, label, on_result=navigate)

    def _show_nav_tab(self, key: str) -> None:
        if not self.engine.is_loaded():
            self.info_bar.show_message("Open a PDF first.", "warning")
            return
        if key == "search":
            self._show_search_panel()
            return
        session = self._session
        if session is None:
            return
        self._make_document_panel_room()
        self._hide_search_panel(session)
        session.analysis_panel.hide()
        self.workspace.show_nav_tab(key)
        total = max(1, session.tab_widget.width())
        nav_width = max(1, session.nav_panel.width())
        session.tab_widget.setSizes([nav_width, max(120, total - nav_width), 0, 0])

    def _show_search_panel(self, session: DocumentSession | None = None) -> None:
        session = session or self._session
        if session is None:
            return
        self._make_document_panel_room()
        self._hide_context()
        session.analysis_panel.hide()
        session.search_panel.show()
        sizes = session.tab_widget.sizes()
        total = max(1, session.tab_widget.width())
        if total < 900:
            session.nav_panel.hide()
        nav_width = sizes[0] if sizes and session.nav_panel.isVisible() else 0
        search_width = 340
        session.tab_widget.setSizes(
            [nav_width, max(120, total - nav_width - search_width), search_width, 0]
        )
        session.search_panel.raise_()
        session.search_panel.focus_query()

    def _hide_search_panel(self, session: DocumentSession | None = None) -> None:
        session = session or self._session
        if session is None:
            return
        session.search_panel.hide()
        sizes = session.tab_widget.sizes()
        total = max(1, session.tab_widget.width())
        nav_width = sizes[0] if sizes and session.nav_panel.isVisible() else 0
        analysis_width = (
            sizes[3] if len(sizes) > 3 and session.analysis_panel.isVisible() else 0
        )
        session.tab_widget.setSizes(
            [nav_width, max(120, total - nav_width - analysis_width), 0, analysis_width]
        )

    def _load_navigation(self) -> None:
        session = self._session
        if session is None:
            return
        nav = session.nav_panel
        nav.outline.clear()
        nav.layers.clear()
        key = self._bookmark_key(session)
        nav.bookmarks.load_bookmarks(self.settings.get_bookmarks(key) if key else [])
        nav.bookmarks.set_current_page(session.page)
        nav.search.reset_query()

    def _clear_navigation(self) -> None:
        self.workspace.nav_panel.clear_document()

    def _bookmark_key(self, session: DocumentSession) -> str | None:
        path = session.engine.original_path or session.display_path
        return str(path) if path else None

    def _add_bookmark(self, session: DocumentSession | None = None) -> None:
        session = session or self._session
        if session is None:
            return
        if not session.engine.is_loaded():
            self.info_bar.show_message("Open a PDF before adding bookmarks.", "warning")
            return
        key = self._bookmark_key(session)
        if not key:
            self.info_bar.show_message(
                "Save the PDF before adding bookmarks.", "warning"
            )
            return
        default = f"Page {session.page + 1}"
        title, accepted = QInputDialog.getText(
            self, "Add Bookmark", "Bookmark title:", text=default
        )
        if not accepted:
            return
        items = self.settings.get_bookmarks(key)
        items.append({"page": session.page, "title": title.strip() or default})
        self.settings.set_bookmarks(key, items)
        session.nav_panel.bookmarks.load_bookmarks(items)
        self.info_bar.show_message("Bookmark added.", "success")

    def _remove_bookmark(
        self, row: int, session: DocumentSession | None = None
    ) -> None:
        session = session or self._session
        if session is None:
            return
        key = self._bookmark_key(session)
        if not key:
            return
        items = self.settings.get_bookmarks(key)
        if 0 <= row < len(items):
            del items[row]
            self.settings.set_bookmarks(key, items)
            session.nav_panel.bookmarks.load_bookmarks(items)
            self.info_bar.show_message("Bookmark removed.", "info")

    def _run_search(
        self,
        query: str,
        session: DocumentSession | None = None,
        pages: list[int] | None = None,
    ) -> None:
        target = session or self._session
        if target is None:
            return
        session = target
        panel = session.search_panel
        if not session.engine.is_loaded():
            return
        temp = session.engine.temp_path
        if not temp or not temp.is_file():
            return
        key = id(session)
        generation = self._search_generations.get(key, 0) + 1
        self._search_generations[key] = generation
        previous = self._search_tasks.get(key)
        identity = (session.engine.document_id, session.engine.revision)
        request = (session, query, list(pages) if pages is not None else None,
                   generation, identity, panel.case_sensitive(), panel.whole_word())
        if previous is not None:
            previous.cancel()
            self._pending_searches[key] = request
            panel.show_searching()
            panel.show_progress(0, 0, "Stopping previous search…")
            return
        self._start_search(*request)

    def _start_search(self, session, query, pages, generation, identity,
                      case_sensitive, whole_word) -> None:
        key = id(session)
        if self._closing or session not in self._sessions:
            return
        panel = session.search_panel
        if not session.engine.is_loaded() or identity != (
            session.engine.document_id, session.engine.revision
        ):
            panel.show_error("Document changed — search again for current page numbers.")
            return
        temp = session.engine.temp_path
        panel.show_searching()

        if session.engine.page_count <= 50:
            try:
                hits = session.engine.search_text_detailed(
                    query,
                    case_sensitive=case_sensitive,
                    whole_word=whole_word,
                    pages=pages,
                )
                self._finish_search(hits, session, query, generation, identity)
            except Exception as exc:
                log_failure('viewer._run_search: fallback after failure', 10)
                panel.show_error(str(exc))
            return
        if self._tasks:
            panel.show_error("Wait for the current background operation to finish.")
            return
        task = self._run_task(
            "Searching document",
            search_pdf_file,
            str(temp),
            query,
            case_sensitive=case_sensitive,
            whole_word=whole_word,
            password=session.engine.password,
            pages=pages,
            progress_argument="progress",
            cancel_argument="is_cancelled",
            on_result=lambda hits: self._finish_search(
                hits, session, query, generation, identity
            ),
            on_finished=lambda: self._finish_search_task(key, generation),
            callback_guard=lambda: (
                session in self._sessions
                and self._search_generations.get(key) == generation
                and session.engine.is_loaded()
                and identity == (session.engine.document_id, session.engine.revision)
            ),
        )
        if task is not None:
            self._search_tasks[key] = task
            task.signals.progress.connect(
                lambda *values: panel.show_progress(*values)
                if not self._closing and not task.is_cancelled()
                and session in self._sessions
                and self._search_generations.get(key) == generation
                and session.engine.is_loaded()
                and identity == (session.engine.document_id, session.engine.revision)
                else None
            )

    def _finish_search_task(self, key: int, generation: int) -> None:
        self._search_tasks.pop(key, None)
        request = self._pending_searches.pop(key, None)
        if request is not None and not self._closing:
            self._start_search(*request)

    def _finish_search(
        self,
        hits,
        session: DocumentSession | None = None,
        query: str | None = None,
        generation: int | None = None,
        identity=None,
    ) -> None:
        if self._closing or session is None or session not in self._sessions:
            return
        key = id(session)
        if generation is not None and self._search_generations.get(key) != generation:
            return
        if not session.engine.is_loaded() or identity != (
            session.engine.document_id, session.engine.revision
        ):
            session.search_panel.show_error("Document changed — search again for current page numbers.")
            return
        if session.search_panel.search_pending() or (
            query is not None
            and session.search_panel.query_text()
            and session.search_panel.query_text() != query.strip()
        ):
            return
        results = list(hits or [])
        total = sum(len(hit.rects) for hit in results)
        session.search_panel.set_results(results, total, identity)

    def _search_pages_action(
        self, action: str, pages: list[int], session: DocumentSession
    ) -> None:
        if session not in self._sessions or not session.engine.is_loaded():
            return
        identity = (session.engine.document_id, session.engine.revision)
        if session.search_panel.result_identity() != identity:
            session.search_panel.invalidate_results()
            self.info_bar.show_message("Document changed — search again.", "warning")
            return
        valid = sorted({page for page in pages if 0 <= page < session.engine.page_count})
        if len(valid) != len(set(pages)) or not valid:
            session.search_panel.invalidate_results()
            return
        self.workspace.set_current_session(session)
        self._session = session
        value = ",".join(str(page + 1) for page in valid)
        if action == "delete":
            self._delete_pages(value, show_pages=True)
        elif action == "extract":
            self._extract_pages(value)
        elif action == "designer":
            controller = getattr(self, "_mode_controller", None)
            if controller:
                controller.handoff.choose_project(session, pages=valid)

    def _goto_search_hit(
        self, page: int, rects, session: DocumentSession | None = None
    ) -> None:
        session = session or self._session
        if session is None:
            return
        self.workspace.set_current_session(session)
        self._session = session
        self.goto_page(page)
        session.canvas.show_search_hits(page, list(rects or []))

    # --- P1: command registry, palette, shortcuts and undo history -------
    def _tool_available(self, key: str) -> bool:
        loaded = self._session is not None and self._session.engine.is_loaded()
        if key in SidePanel.DOCUMENT_TOOLS and not loaded:
            return False
        if key == "decrypt" and not (loaded and self._session.engine.is_encrypted()):
            return False
        capabilities = detect_capabilities()
        for _section_key, _title, items in SidePanel.SECTIONS:
            for item in items:
                if item.key == key and item.capability is not None:
                    return capabilities[item.capability].available
        return True

    def _build_command_registry(self) -> None:
        commands: list[Command] = []
        overrides = self.settings.get_shortcut_overrides()

        def document() -> bool:
            return self._session is not None and self._session.engine.is_loaded()

        def make(
            key: str,
            label: str,
            shortcut: str,
            section: str,
            handler,
            enabled=None,
        ) -> None:
            default = QKeySequence(shortcut).toString(
                QKeySequence.SequenceFormat.PortableText
            )
            current = (
                QKeySequence(overrides[key]).toString(
                    QKeySequence.SequenceFormat.PortableText
                )
                if key in overrides
                else default
            )
            commands.append(
                Command(
                    key,
                    label,
                    current,
                    section,
                    handler,
                    enabled,
                    default_shortcut=default,
                    scope="canvas" if key in {"copy_selection", "quick_delete", "rotate_left", "rotate_right"} else "window",
                )
            )

        make("open", "Open…", "Ctrl+O", "File", self._open_dialog)
        make(
            "search_open",
            "Search and Open PDF…",
            "Ctrl+Shift+O",
            "File",
            self._search_and_open,
        )
        make("save", "Save", "Ctrl+S", "File", self.save_file, document)
        make("save_as", "Save As…", "Ctrl+Shift+S", "File", self.save_as_file, document)
        make("print", "Print…", "Ctrl+P", "File", self.print_pdf, document)
        make("close", "Close Document", "Ctrl+W", "File", self.close_document, document)
        make("open_postscript", "Open PostScript…", "", "File", self._open_postscript)

        make(
            "undo",
            "Undo",
            "Ctrl+Z",
            "Edit",
            self._undo,
            lambda: self._session is not None and self._session.undo_stack.can_undo,
        )
        make(
            "redo",
            "Redo",
            "Ctrl+Y",
            "Edit",
            self._redo,
            lambda: self._session is not None and self._session.undo_stack.can_redo,
        )
        make(
            "undo_history",
            "Undo History…",
            "",
            "Edit",
            self._show_undo_history,
            lambda: self._session is not None
            and (
                self._session.undo_stack.can_undo or self._session.undo_stack.can_redo
            ),
        )

        tool_shortcuts = {"search": "Ctrl+F", **SHORTCUT_HINTS}
        for _section_key, _title, items in SidePanel.SECTIONS:
            for item in items:
                make(
                    item.key,
                    item.label,
                    tool_shortcuts.get(item.key, ""),
                    "Annotate"
                    if item.key in self.ANNOTATION_TOOL_KEYS or item.key in {"font_inspect", "batch_redaction_review"}
                    else "Tools",
                    lambda key=item.key: self._tool_requested(key),
                    lambda key=item.key: self._tool_available(key),
                )
        make(
            "diagnostics",
            "External Tools & Diagnostics…",
            "",
            "Tools",
            lambda: self._tool_requested("diagnostics"),
        )
        make(
            "toggle_tools",
            "Toggle Tools Panel",
            "Ctrl+\\",
            "View",
            self._toggle_side_panel,
        )
        make(
            "toggle_context",
            "Toggle Context Panel",
            "Ctrl+.",
            "View",
            self._toggle_context_panel,
            document,
        )
        make(
            "toggle_thumbnails",
            "Toggle Page Thumbnails",
            "Ctrl+T",
            "View",
            self._toggle_thumbnails,
            document,
        )
        make(
            "nav_outline",
            "Show Outline Panel",
            "",
            "View",
            lambda: self._show_nav_tab("outline"),
            document,
        )
        make("goto_page_label", "Go to Page Label…", "", "View", self._goto_page_label, document)
        make("nav_layers", "Show Layers Panel", "", "View", lambda: self._show_nav_tab("layers"), document)
        make(
            "nav_bookmarks",
            "Show Bookmarks Panel",
            "",
            "View",
            lambda: self._show_nav_tab("bookmarks"),
            document,
        )
        make(
            "nav_search",
            "Show Search Panel",
            "",
            "View",
            lambda: self._show_nav_tab("search"),
            document,
        )
        make(
            "add_bookmark",
            "Add Bookmark",
            "Ctrl+D",
            "View",
            self._add_bookmark,
            document,
        )
        make(
            "view_single",
            "Single Page Layout",
            "Ctrl+1",
            "View",
            lambda: self._set_layout_mode("single"),
            document,
        )
        make(
            "view_continuous",
            "Continuous Page Layout",
            "Ctrl+2",
            "View",
            lambda: self._set_layout_mode("continuous"),
            document,
        )
        make(
            "view_facing",
            "Facing Page Layout",
            "Ctrl+3",
            "View",
            lambda: self._set_layout_mode("facing"),
            document,
        )
        make(
            "fit_width",
            "Fit Page Width",
            "Ctrl+0",
            "View",
            self._canvas_call("fit_width"),
            document,
        )
        make(
            "fit_page",
            "Fit Whole Page",
            "Ctrl+9",
            "View",
            self._canvas_call("fit_page"),
            document,
        )
        make(
            "actual_size",
            "Actual Size",
            "Ctrl+8",
            "View",
            self._canvas_call("actual_size"),
            document,
        )
        make(
            "tool_browse",
            "Browse Tool",
            "",
            "View",
            lambda: self._set_canvas_tool("browse"),
            document,
        )
        make(
            "tool_hand",
            "Hand Tool (pan)",
            "",
            "View",
            lambda: self._set_canvas_tool("hand"),
            document,
        )
        make(
            "tool_select",
            "Select Text Tool",
            "",
            "View",
            lambda: self._set_canvas_tool("select"),
            document,
        )
        make(
            "tool_magnifier",
            "Magnifier Tool",
            "",
            "View",
            lambda: self._set_canvas_tool("magnifier"),
            document,
        )
        make(
            "toggle_page_labels",
            "Show Page Labels",
            "",
            "View",
            self._toggle_page_labels,
            document,
        )
        make(
            "zoom_in",
            "Zoom In",
            "Ctrl+=",
            "View",
            self._canvas_call("zoom_in"),
            document,
        )
        make(
            "zoom_out",
            "Zoom Out",
            "Ctrl+-",
            "View",
            self._canvas_call("zoom_out"),
            document,
        )

        make("tab_next", "Next Tab", "Ctrl+Tab", "View", self._next_tab)
        make("tab_prev", "Previous Tab", "Ctrl+Shift+Tab", "View", self._previous_tab)
        make(
            "view_split",
            "Toggle Split View",
            "",
            "View",
            self._toggle_split_view,
            document,
        )
        make(
            "prev_page",
            "Previous Page",
            "Ctrl+Left",
            "Navigate",
            self.previous_page,
            document,
        )
        make(
            "next_page", "Next Page", "Ctrl+Right", "Navigate", self.next_page, document
        )
        make(
            "first_page",
            "First Page",
            "Home",
            "Navigate",
            self._goto_first_page,
            document,
        )
        make(
            "last_page", "Last Page", "End", "Navigate", self._goto_last_page, document
        )

        make(
            "rotate_left",
            "Rotate Current Page Left",
            "Ctrl+L",
            "Page",
            lambda: self._rotate_current(-90),
            document,
        )
        make(
            "rotate_right",
            "Rotate Current Page Right",
            "Ctrl+R",
            "Page",
            lambda: self._rotate_current(90),
            document,
        )
        make(
            "quick_extract",
            "Extract Pages",
            "Ctrl+E",
            "Page",
            self._extract_pages_dialog,
            document,
        )
        make(
            "quick_delete",
            "Delete Selected Pages",
            "Delete",
            "Page",
            self._delete_pages_shortcut,
            document,
        )
        make(
            "escape_browse",
            "Return to Browse Tool",
            "Escape",
            "View",
            self._escape_to_browse,
            document,
        )
        make("readme", "README", "", "Help", self._show_readme)
        make("preferences", "Preferences…", "", "Help", self.show_preferences)
        make("save_all", "Save All", "", "File", self.save_all_files, document)
        make("about", "About PDFDocuEdit Pro", "", "Help", self.show_about)
        make(
            "command_palette",
            "Command Palette…",
            "Ctrl+K",
            "Help",
            self._show_command_palette,
        )
        make("shortcuts", "Keyboard Shortcuts", "Ctrl+/", "Help", self._show_shortcuts)

        make("main_menu", "Open Application Menu", "Alt+M", "Window", self.command_bar.open_application_menu)
        make("copy_selection", "Copy Selected PDF Text", "Ctrl+C", "Canvas", self._canvas_call("copy_selection"), document)
        known = {command.id for command in commands}
        for action in self._registered_shortcut_actions:
            key = action.property("commandId")
            if key and key not in known:
                make(key, str(action.property("shortcutBaseLabel")), str(action.property("shortcutDefault") or ""),
                     "Window", action.trigger, action.isEnabled)
                known.add(key)
        from ui.shortcut_bindings import dialog_commands, organizer_commands
        scoped = organizer_commands(overrides) + dialog_commands(overrides)

        from core.commands import shortcut_conflict
        override_shortcuts = {
            QKeySequence(value).toString(QKeySequence.SequenceFormat.PortableText)
            for key, value in overrides.items()
            if any(command.id == key for command in commands)
            if value
        }
        used_shortcuts: set[str] = set()
        resolved_commands: list[Command] = []
        for command in commands:
            sequence = command.shortcut
            is_override = command.id in overrides
            if sequence and not is_override and any(shortcut_conflict(sequence, value) for value in override_shortcuts):
                sequence = ""
            elif sequence and any(shortcut_conflict(sequence, value) for value in used_shortcuts):
                fallback = command.default_shortcut
                sequence = (
                    fallback
                    if fallback
                    and not any(shortcut_conflict(fallback, value) for value in used_shortcuts | override_shortcuts)
                    else ""
                )
            if sequence:
                used_shortcuts.add(sequence)
            resolved_commands.append(replace(command, shortcut=sequence))
        # Restore the native-compatible redo alias only when the user
        # has not reassigned it (including a conflicting chord prefix).
        for index, command in enumerate(resolved_commands):
            if command.id == "redo" and command.shortcut and "redo" not in overrides and sys.platform in {"win32", "darwin"}:
                alias = "Ctrl+Shift+Z"
                if not any(shortcut_conflict(alias, value) for value in used_shortcuts):
                    resolved_commands[index] = replace(command, alternate_shortcuts=(alias,))
        self._commands = resolved_commands + scoped

    def _command_action(self, command: Command, claimed: set[QAction]) -> QAction | None:
        return next((action for action in self._registered_shortcut_actions
                     if action not in claimed and action.property("commandId") == command.id), None)

    def _run_shortcut_command(self, command_id: str) -> None:
        if self._printing and command_id not in {
            "zoom_in", "zoom_out", "fit_width", "fit_page", "actual_size",
            "next_page", "prev_page", "first_page", "last_page", "tab_next", "tab_prev",
            "view_single", "view_continuous", "view_facing", "copy_selection",
        }:
            return
        command = next((item for item in self._commands if item.id == command_id), None)
        if command is None or not command.is_enabled():
            return
        from ui.shortcut_bindings import shortcut_blocked_by_editing
        if command_id != "escape_browse" and shortcut_blocked_by_editing(command_id):
            return
        command.handler()

    def _apply_command_shortcuts(self) -> None:
        for action in self._registered_shortcut_actions:
            action.setShortcut(
                QKeySequence(str(action.property("shortcutDefault") or ""))
            )
        for shortcut in self._command_shortcuts:
            shortcut.setEnabled(False)
            shortcut.setParent(None)
            shortcut.deleteLater()
        self._command_shortcuts.clear()
        self._command_action_map.clear()

        for name in (
            "_shortcut_bookmark",
            "_shortcut_next_tab",
            "_shortcut_prev_tab",
            "_shortcut_browse",
            "_shortcut_rotate_left",
            "_shortcut_rotate_right",
            "_shortcut_extract",
            "_shortcut_delete",
        ):
            setattr(self, name, None)

        claimed: set[QAction] = set()
        named_shortcuts = {
            "add_bookmark": "_shortcut_bookmark",
            "tab_next": "_shortcut_next_tab",
            "tab_prev": "_shortcut_prev_tab",
            "escape_browse": "_shortcut_browse",
            "rotate_left": "_shortcut_rotate_left",
            "rotate_right": "_shortcut_rotate_right",
            "quick_extract": "_shortcut_extract",
            "quick_delete": "_shortcut_delete",
        }
        for command in self._commands:
            if command.scope not in {"window", "canvas"}:
                continue
            sequence = QKeySequence(command.shortcut)
            action = self._command_action(command, claimed)
            if action is not None:
                action.setShortcuts([sequence, *(QKeySequence(value) for value in command.alternate_shortcuts)])
                claimed.add(action)
                self._command_action_map[command.id] = action
                continue
            if sequence.isEmpty():
                continue
            shortcut = QShortcut(sequence, self.workspace if command.scope == "canvas" else self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut if command.scope == "canvas" else Qt.ShortcutContext.WindowShortcut)
            shortcut.activated.connect(
                lambda command_id=command.id: self._run_shortcut_command(command_id)
            )
            shortcut.setProperty("commandId", command.id)
            self._command_shortcuts.append(shortcut)
            attribute = named_shortcuts.get(command.id)
            if attribute:
                setattr(self, attribute, shortcut)

        self.side_panel.set_shortcut_hints(
            {
                command.id: command.shortcut
                for command in self._commands
                if command.shortcut
            }
        )
        self.command_bar.set_shortcut_hints(self._commands)

        controller = getattr(self, "_mode_controller", None)
        if controller:
            controller.capture_pdf_bindings()
            controller.sync_bindings()
        merge = getattr(self, "_merge_controller", None)
        if merge:
            merge.set_active(merge.pdf_active() and self.workspace.current_tool() is not None)
            merge.sync_controls()

    def _install_shortcuts(self) -> None:
        self._apply_command_shortcuts()

    def _editing_focused(self) -> bool:
        from ui.shortcut_bindings import editing_focused
        return editing_focused()

    def _delete_pages_shortcut(self) -> None:
        """Delete a selected annotation first, otherwise open page deletion."""
        if self._editing_focused():
            return
        session = self._session
        if session is not None:
            for canvas in self._session_canvases(session):
                selected = canvas.selected_annotation()
                if selected is not None:
                    self._handle_remove_annotation(*selected)
                    for target in self._session_canvases(session):
                        target.clear_annotation_selection()
                    return
        self._delete_pages_dialog()

    def _commands_for_mode(self):
        controller = getattr(self, "_mode_controller", None)
        merge = getattr(self, "_merge_controller", None)
        tool = self.workspace.current_tool()
        if not controller and merge and tool:
            return [c for c in self._commands if c.id in merge.global_ids()] + merge.commands(tool)
        return controller.commands() if controller else self._commands

    def _show_command_palette(self) -> None:
        existing = getattr(self, "_command_palette", None)
        if existing is not None:
            existing._commands = self._commands_for_mode()
            existing.refresh()
            existing.move(
                self.mapToGlobal(self.rect().center() - existing.rect().center())
            )
            existing.show()
            existing.raise_()
            existing.activateWindow()
            existing.focus_input()
            return
        palette = CommandPalette(self._commands_for_mode(), self)
        palette.commandTriggered.connect(self._run_command)
        offset = self.rect().center() - palette.rect().center()
        palette.move(self.mapToGlobal(offset))
        self._command_palette = palette
        palette.destroyed.connect(lambda: setattr(self, "_command_palette", None))
        palette.show()
        palette.raise_()
        palette.activateWindow()
        palette.focus_input()

    def _run_command(self, command_id: str) -> None:
        # Palette rows are only a presentation snapshot. Resolve the exact ID
        # against the live workspace and check admission again at execution.
        try:
            command = next((item for item in self._commands_for_mode()
                            if item.id == command_id), None)
            enabled = command is not None and command.is_enabled()
        except Exception:
            # This boundary fails closed, while retaining diagnostic frames.
            # Handler exceptions below retain their existing error behavior.
            log_failure("Command availability check failed")
            self.info_bar.show_message("Cannot check this command. Reopen Command Palette or see diagnostics.", "error")
            return
        if command is None:
            self.info_bar.show_message("This command is no longer available in the current workspace. Reopen Command Palette.", "info")
            return
        if not enabled:
            self.info_bar.show_message("This command is currently unavailable. Check the active document or project.", "info")
            return
        command.handler()

    def _show_shortcuts(self) -> None:
        dialog = ShortcutsDialog(self._commands_for_mode(), self, allow_customization=True)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.show_preferences()

    def _show_undo_history(self) -> None:
        stack = self._undo_stack
        if stack is None:
            return
        dialog = UndoHistoryDialog(
            stack.undo_descriptions(),
            stack.redo_descriptions(),
            self,
        )
        dialog.undoToRequested.connect(self._undo_to)
        dialog.redoToRequested.connect(self._redo_to)
        dialog.exec()

    def _undo_to(self, steps: int) -> None:
        stack = self._undo_stack
        for _ in range(steps):
            if stack is None or not stack.can_undo:
                break
            if not self._undo():
                break

    def _redo_to(self, steps: int) -> None:
        stack = self._undo_stack
        for _ in range(steps):
            if stack is None or not stack.can_redo:
                break
            if not self._redo():
                break

    def _batch_print(self) -> None:
        existing = getattr(self, "_batch_print_dialog", None)
        if existing is not None:
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return
        dialog = BatchPrintDialog(self)
        dialog.printRequested.connect(
            lambda details: self._run_batch_print(dialog, details)
        )
        dialog.destroyed.connect(lambda: setattr(self, "_batch_print_dialog", None))
        self._batch_print_dialog = dialog
        dialog.show()

    def _run_batch_print(
        self, dialog: BatchPrintDialog, details: dict[str, object]
    ) -> None:
        if self._printing or self._tasks:
            return
        self.settings.set_print_profile(details)
        jobs = [PrintJob(str(path), Path(path).name, str(path)) for path in details["paths"]]
        self._start_print_jobs(jobs, details, dialog=dialog)

    def _extract_pages_dialog(self) -> None:
        if not self.engine.is_loaded():
            self.info_bar.show_message("Open a PDF before extracting pages.", "warning")
            return
        dialog = PageSelectionDialog("Extract", self.engine.page_count, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        source = self.engine.original_path
        suggested = f"{source.stem}_extracted.pdf" if source else "extracted-pages.pdf"
        output, _ = QFileDialog.getSaveFileName(
            self,
            "Save Extracted Pages",
            start_in_save_directory(self, suggested, source.parent if source else None),
            "PDF (*.pdf)",
        )
        if output:
            remember_save_directory(self, output)
            if not output.casefold().endswith(".pdf"):
                output += ".pdf"
            try:
                if (
                    self.engine.original_path
                    and Path(output).resolve() == self.engine.original_path
                ):
                    raise ValueError(
                        "Choose a new output file instead of the open PDF."
                    )
                target = self.engine.extract_pages(dialog.selected_pages, output)
                self.info_bar.show_message(
                    f"📄 Created {target.name} with {len(dialog.selected_pages)} selected page(s).",
                    "success",
                )
            except Exception as exc:
                log_failure('viewer._extract_pages_dialog: fallback after failure', 10)
                self._error("Extract failed", str(exc))

    def _delete_pages_dialog(self) -> None:
        if not self.engine.is_loaded():
            self.info_bar.show_message("Open a PDF before deleting pages.", "warning")
            return
        dialog = PageSelectionDialog("Delete", self.engine.page_count, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        pages = dialog.selected_pages
        answer = QMessageBox.question(
            self,
            "Delete pages",
            f"Delete {len(pages)} selected page(s)? This change is applied when you save the PDF.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            with self._page_transaction("Delete Pages") as allowed:
                if not allowed:
                    return
                self.engine.delete_pages(pages)
            self._after_page_count_change()
            self.info_bar.show_message(
                f"🗑 Deleted {len(pages)} page(s). Save the document to keep the change.",
                "success",
            )
        except Exception as exc:
            log_failure('viewer._delete_pages_dialog: fallback after failure', 10)
            self._error("Delete failed", str(exc))

    def _insert_pages_dialog(self) -> None:
        if not self.engine.is_loaded():
            self.info_bar.show_message("Open a PDF before inserting pages.", "warning")
            return
        dialog = InsertPagesDialog(self.engine.page_count, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.details:
            return
        details = dialog.details
        try:
            with self._page_transaction("Insert Pages") as allowed:
                if not allowed:
                    return
                if details["mode"] == "single":
                    self.engine.insert_pages(
                        str(details["source"]),
                        list(details["pages"]),
                        int(details["position"]),
                    )
                elif details["mode"] == "repeat":
                    self.engine.repeat_insert_pages(
                        str(details["source"]),
                        list(details["pages"]),
                        int(details["interval"]),
                    )
                else:
                    sizes = {
                        "A4": (595.0, 842.0),
                        "A3": (842.0, 1191.0),
                        "Letter": (612.0, 792.0),
                    }
                    if details["size"] == "Same as current page":
                        width, height = self.engine.get_page_size(self._page)
                    else:
                        width, height = sizes[str(details["size"])]
                    if details["orientation"] == "Landscape" and width < height:
                        width, height = height, width
                    elif details["orientation"] == "Portrait" and width > height:
                        width, height = height, width
                    self.engine.insert_blank_pages(
                        int(details["count"]),
                        int(details["position"]),
                        width,
                        height,
                    )
            self._after_page_count_change()
            self.info_bar.show_message(
                "Pages inserted. Save to keep the change.", "success"
            )
        except Exception as exc:
            log_failure('viewer._insert_pages_dialog: fallback after failure', 10)
            self._error("Insert failed", str(exc))

    def _split_dialog(self) -> None:
        if not self.engine.is_loaded():
            self.info_bar.show_message("Open a PDF before splitting it.", "warning")
            return
        source = self.engine.original_path
        dialog = SplitDialog(
            self.engine.page_count, source.stem if source else "document", self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.details:
            return
        details = dialog.details
        try:
            outputs = self.engine.split_pdf(
                list(details["ranges"]),
                str(details["folder"]),
                str(details["prefix"]),
                bool(details["overwrite"]),
            )
            self.info_bar.show_message(
                f"Created {len(outputs)} PDF file(s).", "success"
            )
        except Exception as exc:
            log_failure('viewer._split_dialog: fallback after failure', 10)
            self._error("Split failed", str(exc))

    def _organize_pages(self, preselected_pages: tuple[int, ...] = ()) -> None:
        document = self.engine.document
        if not document:
            self.info_bar.show_message("Open a PDF before organizing pages.", "warning")
            return
        if preselected_pages:
            dialog = VisualOrganizerDialog(
                document, self, preselected_pages=preselected_pages
            )
        else:
            dialog = VisualOrganizerDialog(document, self)
        try:
            if hasattr(dialog, "protected_paths"):
                dialog.protected_paths.update(
                    session.engine.original_path for session in self._sessions
                    if session.engine.original_path)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
            with self._page_transaction("Advanced Page Organizer") as allowed:
                if not allowed:
                    return
                plan = getattr(dialog, "page_plan", None)
                if plan:
                    self.engine.apply_page_plan(plan)
                else:
                    self.engine.organize_pages(dialog.order, dialog.rotations)
            self._after_page_count_change()
            self.info_bar.show_message(
                "The page plan was applied as one undoable transaction. "
                "Save to keep the changes.",
                "success",
            )
        except Exception as exc:
            log_failure('viewer._organize_pages: fallback after failure', 10)
            self._error("Advanced Page Organizer failed", str(exc))
        finally:
            release = getattr(dialog, "release_sources", None)
            if release:
                release()

    def _compare_pdf(self):
        from dialogs.comparison_dialog import ComparisonDialog

        if not self.engine.is_loaded():
            return
        def source(session):
            def snapshot():
                if not session.engine.is_loaded():
                    raise ValueError("The source document has been closed.")
                with DOCUMENT_LOCK:
                    return session.engine.document.tobytes(garbage=0, clean=False, no_new_id=True)
            def revision():
                engine = session.engine
                return (engine.document_id, engine.revision, engine.is_loaded())
            return (str(session.engine.original_path or "Unsaved PDF"), snapshot, revision)
        dialog = ComparisonDialog(source(self._session),
                                  [source(s) for s in self._sessions if s is not self._session and s.engine.is_loaded()], self)
        if not hasattr(self, "_comparison_dialogs"):
            self._comparison_dialogs = []
        self._comparison_dialogs.append(dialog)
        dialog.finished.connect(lambda: self._comparison_dialogs.remove(dialog) if dialog in self._comparison_dialogs else None)
        dialog.show()

    def _form_identity(self, session: DocumentSession) -> tuple[object, int]:
        return session.engine.document_id, session.engine.revision

    def _form_is_stale(self, session: DocumentSession) -> bool:
        draft = session.form_draft
        return draft is not None and draft.identity != self._form_identity(session)

    def _form_panel_sync(self, session: DocumentSession | None = None) -> None:
        target = session or self._session
        if target is not None and target is self._session:
            self.context_panel.form_panel.set_draft(
                target.form_draft, stale=self._form_is_stale(target)
            )

    def _suspend_form_preview(self, session: DocumentSession) -> None:
        draft = session.form_draft
        if draft is None or draft.preview is None:
            return
        canvas = session.canvas
        page, zoom = session.page, canvas.zoom_ratio
        canvas.clear()
        draft.release()
        if session.engine.is_loaded():
            canvas.load_doc(session.engine.document, zoom)
            canvas.set_page(min(page, session.engine.page_count - 1), emit=False)

    def _fill_form(self) -> None:
        if not self.engine.is_loaded() or self._session is None:
            return
        session = self._session
        if session.form_draft is None:
            try:
                with DOCUMENT_LOCK:
                    identity = self._form_identity(session)
                    snapshot = session.engine.document.tobytes(
                        garbage=0, clean=False, no_new_id=True
                    )
                session.form_draft = FormDraft.from_snapshot(identity, snapshot)
            except Exception as exc:
                self._error("Fill form unavailable", str(exc))
                return
        if not session.form_draft.fields:
            session.form_draft = None
            self.info_bar.show_message("This PDF has no AcroForm fields.", "info")
            return
        session.form_mode_active = True
        session.canvas.set_form_fields(session.form_draft.fields)
        self._set_canvas_tool("form")
        self._form_panel_sync(session)
        self._show_context("form")
        self.side_panel.set_active_tool("fill_form")
        if session.form_draft.changed and not self._form_is_stale(session):
            self._refresh_form_preview()

    def _form_select_field(self, name: str) -> None:
        session = self._session
        if session is None or session.form_draft is None:
            return
        item = next((field for field in session.form_draft.fields if field.name == name), None)
        if item is None or not item.widgets:
            return
        ref = item.widgets[0]
        if session.page != ref.page:
            self.goto_page(ref.page)
        session.canvas.show_search_hits(
            ref.page, [fitz.Rect(widget.rect) for widget in item.widgets if widget.page == ref.page]
        )

    def _form_stage(self, session: DocumentSession, item, value) -> None:
        if session.form_draft is None or self._form_is_stale(session):
            return
        session.form_draft.stage(item, value)
        self._form_panel_sync(session)
        if session is self._session and session.form_mode_active:
            self._refresh_form_preview()

    def _form_field_clicked(self, session: DocumentSession, page: int, point) -> None:
        if not session.form_mode_active or session.form_draft is None:
            return
        if self._form_is_stale(session):
            self._form_panel_sync(session)
            return
        found = session.form_draft.field_at(page, point)
        if found is None:
            return
        item, ref = found
        self._form_select_field(item.name)
        if item.readonly or item.calculation or item.signed or item.kind == fitz.PDF_WIDGET_TYPE_BUTTON:
            self.info_bar.show_message(f"{item.name} cannot be edited.", "info")
            return
        value = session.form_draft.current_value(item)
        if item.kind == fitz.PDF_WIDGET_TYPE_CHECKBOX:
            state = next((state for state in ref.states if state != "Off"), "Yes")
            self._form_stage(session, item, "Off" if value not in (None, "", "Off", False) else state)
            return
        if item.kind == fitz.PDF_WIDGET_TYPE_RADIOBUTTON:
            state = next((state for state in ref.states if state != "Off"), "Off")
            self._form_stage(session, item, state)
            return
        if item.kind == fitz.PDF_WIDGET_TYPE_SIGNATURE:
            self._form_signature(session, item, ref)
            return
        view = session.canvas._page_views.get(page)
        if view is None:
            return
        overlay = view.overlay
        rect = overlay.pdf_rect_to_widget(fitz.Rect(ref.rect)).toAlignedRect()
        rect.setWidth(max(165, rect.width()))
        rect.setHeight(max(28, rect.height()))
        rect.moveLeft(max(0, min(rect.left(), overlay.width() - rect.width())))
        rect.moveTop(max(0, min(rect.top(), overlay.height() - rect.height())))
        if item.kind in (fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX):
            multiple = item.kind == fitz.PDF_WIDGET_TYPE_LISTBOX and bool(item.flags & (1 << 21))
            editor = FormChoiceEditor(
                item.choices, value, multiple=multiple,
                editable=item.kind == fitz.PDF_WIDGET_TYPE_COMBOBOX and bool(item.flags & (1 << 18)),
                parent=overlay,
            )
            editor.setGeometry(rect.x(), rect.y(), min(280, overlay.width()), 180 if multiple else 76)
            editor.valueCommitted.connect(
                lambda selected, s=session, field=item, widget=editor: (
                    widget.hide(), widget.deleteLater(), self._form_stage(s, field, selected)
                )
            )
        elif item.kind == fitz.PDF_WIDGET_TYPE_TEXT and item.flags & (1 << 12):
            editor = FormMultilineEditor(overlay)
            editor.setPlainText(str(value or ""))
            editor.setGeometry(rect.x(), rect.y(), min(280, overlay.width()), max(90, rect.height()))
            editor.finishRequested.connect(
                lambda commit, s=session, field=item, widget=editor: self._finish_form_text(
                    s, field, widget, commit
                )
            )
        else:
            editor = InlineTextEditor(overlay)
            editor.setText(str(value or ""))
            editor.setGeometry(rect)
            editor.finishRequested.connect(
                lambda commit, s=session, field=item, widget=editor: self._finish_form_text(
                    s, field, widget, commit
                )
            )
        editor.setObjectName("inlineFormEditor")
        editor.show()
        editor.raise_()
        editor.setFocus(Qt.FocusReason.MouseFocusReason)

    def _finish_form_text(self, session, item, editor, commit: bool) -> None:
        if getattr(editor, "_form_finished", False):
            return
        editor._form_finished = True
        value = editor.toPlainText() if isinstance(editor, FormMultilineEditor) else editor.text()
        editor.hide()
        editor.deleteLater()
        if commit:
            self._form_stage(session, item, value)

    def _form_signature(self, session: DocumentSession, item, ref) -> None:
        from dialogs.signature_appearance import SignatureAppearanceDialog

        menu = QMenu(self)
        draw = menu.addAction("Draw signature appearance…")
        choose = menu.addAction("Choose signature image…")
        selected = menu.exec(QCursor.pos())
        data = None
        if selected is draw:
            dialog = SignatureAppearanceDialog(self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                data = dialog.image_bytes()
        elif selected is choose:
            path, _ = QFileDialog.getOpenFileName(
                self, "Signature appearance", "", "Images (*.png *.jpg *.jpeg)"
            )
            if path:
                try:
                    data = Path(path).read_bytes()
                    fitz.Pixmap(data)
                except Exception as exc:
                    self._error("Signature image unavailable", str(exc))
        if data is not None and session.form_draft is not None:
            session.form_draft.signatures[item.name] = data
            self._form_panel_sync(session)
            self._refresh_form_preview()

    def _refresh_form_preview(self) -> bool:
        session = self._session
        if session is None or session.form_draft is None or self._form_is_stale(session):
            return False
        draft = session.form_draft
        if not draft.changed:
            self._suspend_form_preview(session)
            self._form_panel_sync(session)
            return True
        try:
            candidate = draft.build_preview()
        except Exception as exc:
            self._suspend_form_preview(session)
            self.context_panel.form_panel.status.setText(f"Draft saved; preview needs attention: {exc}")
            return False
        if not session.form_mode_active:
            candidate.close()
            return True
        canvas = session.canvas
        page, zoom = session.page, canvas.zoom_ratio
        canvas.clear()
        draft.release()
        draft.preview = candidate
        canvas.load_doc(candidate, zoom)
        canvas.set_page(min(page, candidate.page_count - 1), emit=False)
        canvas.set_tool_mode("form")
        self._form_panel_sync(session)
        return True

    def _reload_form_draft(self) -> None:
        session = self._session
        if session is None or session.form_draft is None:
            return
        previous = session.form_draft
        self._suspend_form_preview(session)
        with DOCUMENT_LOCK:
            identity = self._form_identity(session)
            snapshot = session.engine.document.tobytes(garbage=0, clean=False, no_new_id=True)
        try:
            refreshed = FormDraft.from_snapshot(identity, snapshot)
            by_name = {item.name: item for item in refreshed.fields}
            refreshed.staged = {
                name: value for name, value in previous.staged.items()
                if name in by_name and by_name[name].kind == next(
                    item.kind for item in previous.fields if item.name == name
                )
            }
            refreshed.signatures = {
                name: data for name, data in previous.signatures.items()
                if name in by_name and by_name[name].kind == fitz.PDF_WIDGET_TYPE_SIGNATURE
            }
        except Exception as exc:
            self._error("Cannot reload form", str(exc))
            return
        session.form_draft = refreshed
        self._form_panel_sync(session)
        self._refresh_form_preview()

    def _discard_form_draft(self) -> None:
        session = self._session
        if session is None or session.form_draft is None:
            return
        self._suspend_form_preview(session)
        session.form_draft = None
        session.form_mode_active = False
        session.canvas.set_form_fields([])
        self._set_canvas_tool("browse")
        self._hide_context()

    def _apply_form_draft(self) -> bool:
        from core.forms import apply_values, validate_values

        session = self._session
        if session is None or session.form_draft is None or not session.form_draft.changed:
            return True
        draft = session.form_draft
        if self._form_is_stale(session):
            self._form_panel_sync(session)
            return False
        try:
            _, warnings = validate_values(draft.fields, draft.staged)
            if warnings and QMessageBox.question(
                self, "Scripts not executed",
                "\n".join(warnings) + "\n\nApply supported values anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return False
            self._suspend_form_preview(session)
            with self._page_transaction("Fill form") as allowed:
                if not allowed:
                    self._refresh_form_preview()
                    return False
                apply_values(
                    session.engine.document, draft.staged, draft.signatures,
                    acknowledge_scripts=bool(warnings),
                )
                session.engine.mark_modified()
            session.form_draft = None
            session.form_mode_active = False
            session.canvas.set_form_fields([])
            self._set_canvas_tool("browse")
            self._after_page_count_change()
            self._hide_context()
            self.info_bar.show_message("Form values applied. Save to keep the changes.", "success")
            return True
        except Exception as exc:
            self._error("Form editing failed", str(exc))
            self._refresh_form_preview()
            return False

    def _confirm_form_draft_for_save(self) -> bool:
        session = self._session
        if session is None or session.form_draft is None or not session.form_draft.changed:
            return True
        prompt = QMessageBox(self)
        prompt.setWindowTitle("Unapplied form draft")
        prompt.setText("This document has form values that have not been applied.")
        apply_button = prompt.addButton("Apply and save", QMessageBox.ButtonRole.AcceptRole)
        save_button = prompt.addButton("Save without draft", QMessageBox.ButtonRole.ActionRole)
        prompt.addButton(QMessageBox.StandardButton.Cancel)
        prompt.exec()
        if prompt.clickedButton() is apply_button:
            return self._apply_form_draft()
        return prompt.clickedButton() is save_button

    def _confirm_form_draft_for_close(self) -> bool:
        session = self._session
        if session is None or session.form_draft is None or not session.form_draft.changed:
            return True
        prompt = QMessageBox(self)
        prompt.setWindowTitle("Unapplied form draft")
        prompt.setText("Apply or discard this form draft before closing the document.")
        apply_button = prompt.addButton("Apply", QMessageBox.ButtonRole.AcceptRole)
        discard_button = prompt.addButton("Discard draft", QMessageBox.ButtonRole.DestructiveRole)
        prompt.addButton(QMessageBox.StandardButton.Cancel)
        prompt.exec()
        if prompt.clickedButton() is apply_button:
            return self._apply_form_draft()
        if prompt.clickedButton() is discard_button:
            if getattr(self, "_mode_exit_preflight", False):
                return True
            self._suspend_form_preview(session)
            session.form_draft = None
            session.form_mode_active = False
            session.canvas.set_tool_mode("browse")
            return True
        return False

    def _require_source(self) -> Path | None:
        if not self.engine.is_loaded() or not self.engine.original_path:
            self.info_bar.show_message("Open a PDF before using this tool.", "warning")
            return None
        return self.engine.original_path

    @staticmethod
    def _safe_cleanup(
        directory: tempfile.TemporaryDirectory[str],
    ) -> Callable[[], None]:
        """Wrap TemporaryDirectory.cleanup so a failed cleanup never escapes
        into the Qt slot that calls it."""

        def cleanup() -> None:
            try:
                directory.cleanup()
            except Exception:
                log_failure('viewer.cleanup: fallback after failure', 10)
                pass

        return cleanup

    def _working_snapshot(
        self, source: Path
    ) -> tuple[tempfile.TemporaryDirectory[str], Path]:
        directory = tempfile.TemporaryDirectory(prefix="pdfdocuedit-working-")
        path = Path(directory.name) / source.name
        try:
            self.engine.snapshot(path)
        except Exception:
            directory.cleanup()
            raise
        return directory, path

    def _reload_session_if_replaced(
        self, session: DocumentSession, values: list[Path]
    ) -> None:
        """Reload the session that started the task if its file was rewritten.

        The task may finish after the user switched tabs; the completion must
        target the originating session, not whichever one is now active.
        """
        if session is None or session not in self._sessions:
            return
        current = session.engine.original_path
        if current and any(Path(value).resolve() == current for value in values):
            self.workspace.set_current_session(session)
            self._session = session
            self.load_file(str(current))

    def _batch_completed(
        self, session: DocumentSession, values: list[Path], message: str
    ) -> None:
        self._reload_session_if_replaced(session, values)
        self.info_bar.show_message(message.format(count=len(values)), "success")

    def _run_ocr_from_search(self, session: DocumentSession) -> None:
        if session not in self._sessions:
            return
        self.workspace.set_current_session(session)
        self._session = session
        self._ocr()

    def _ocr(self) -> None:
        source = self._require_source()
        if source is None:
            return
        capability = detect_capabilities().get(CapabilityId.OCR)
        if capability is None or not capability.available:
            reason = (
                capability.reason if capability else "OCR capability is unavailable."
            )
            self.info_bar.show_message(f"OCR unavailable: {reason}", "warning", 0)
            return
        session = self._session
        if session is None:
            return
        dialog = OCRDialog(
            source,
            session.engine.page_count,
            session.page,
            session.engine.password,
            self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.request is None:
            return
        request = dialog.request
        snapshot = None
        if session.engine.is_modified:
            try:
                snapshot, working = self._working_snapshot(source)
                request = replace(request, source_path=str(working))
            except Exception as exc:
                log_failure('viewer._ocr: fallback after failure', 10)
                self._error("OCR failed", str(exc))
                return
        self._run_task(
            "Running OCR",
            run_ocr,
            request,
            progress_argument="progress",
            cancel_argument="is_cancelled",
            on_result=self._ocr_finished,
            on_finished=self._safe_cleanup(snapshot) if snapshot else None,
        )

    def _ocr_finished(self, result: OCRResult) -> None:
        if result.mode == OCRMode.EXTRACT_TEXT:
            OCRTextResultDialog(result, self).exec()
            if result.output_path:
                self.info_bar.show_message(
                    f"OCR text saved: {Path(result.output_path).name}", "success"
                )
            return
        if not result.output_path:
            return
        target = Path(result.output_path)
        message = QMessageBox(self)
        message.setWindowTitle("OCR complete")
        message.setIcon(QMessageBox.Icon.Information)
        message.setText(f"Created searchable PDF: {target.name}")
        skipped = len(result.skipped_pages)
        message.setInformativeText(f"Pages processed by OCR: {len(result.pages) - skipped:,} · Skipped: {skipped:,}")
        open_button = message.addButton(
            "Open in new tab", QMessageBox.ButtonRole.ActionRole
        )
        folder_button = message.addButton(
            "Show in folder", QMessageBox.ButtonRole.ActionRole
        )
        message.addButton(QMessageBox.StandardButton.Close)
        message.exec()
        clicked = message.clickedButton()
        if clicked is open_button:
            self.open_in_new_tab(str(target))
        elif clicked is folder_button:
            PlatformService.reveal_file(target)
        self.info_bar.show_message(f"Created searchable PDF: {target.name}", "success")

    def _pdf_to_word(self) -> None:
        source = self._require_source()
        if not source:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Convert PDF to Word",
            start_in_save_directory(self, f"{source.stem}.docx", source.parent),
            "Word (*.docx)",
        )
        if path:
            remember_save_directory(self, path)
            if not path.casefold().endswith(".docx"):
                path += ".docx"
            snapshot = None
            input_source = source
            if self.engine.is_modified:
                try:
                    snapshot, input_source = self._working_snapshot(source)
                except Exception as exc:
                    log_failure('viewer._pdf_to_word: fallback after failure', 10)
                    self._error("PDF to Word failed", str(exc))
                    return
            self._run_task(
                "Converting to Word",
                convert_pdf_to_word,
                input_source,
                path,
                on_finished=self._safe_cleanup(snapshot) if snapshot else None,
            )

    def _office_to_pdf(self) -> None:
        dialog = OfficeConversionDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.details:
            return
        details = dialog.details
        self._run_task(
            "Converting Office documents",
            convert_office_files,
            details["paths"],
            details["output_folder"],
            details["overwrite"],
            details["source_folder"],
            details["keep_structure"],
            progress_argument="progress",
            cancel_argument="is_cancelled",
            on_result=lambda values: self.info_bar.show_message(
                f"Created {len(values)} PDF file(s).", "success"
            ),
        )

    def _txt_to_pdf(self) -> None:
        dialog = TextConversionDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.details:
            return
        details = dialog.details
        self._run_task(
            "Creating PDF from text",
            text_files_to_pdfs,
            details["paths"],
            details["output_folder"],
            details["filename"],
            details["single"],
            details["encoding"],
            details["overwrite"],
            progress_argument="progress",
            cancel_argument="is_cancelled",
            on_result=lambda values: self.info_bar.show_message(
                f"Created {len(values)} PDF file(s).", "success"
            ),
        )

    def _postscript_to_pdf(self) -> None:
        dialog = PostScriptConversionDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.details:
            return
        details = dialog.details
        self._run_task(
            "Converting PostScript",
            convert_postscript_files,
            details["paths"],
            details["output_folder"],
            details["prefix"],
            details["overwrite"],
            progress_argument="progress",
            cancel_argument="is_cancelled",
            on_result=lambda values: self.info_bar.show_message(
                f"Created {len(values)} PDF file(s).", "success"
            ),
        )

    def _page_report(self) -> None:
        dialog = PageCountReportDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.details:
            return
        details = dialog.details
        self._run_task(
            "Creating page report",
            create_page_count_report,
            details["folder"],
            details["output"],
            details["recursive"],
            progress_argument="progress",
            cancel_argument="is_cancelled",
        )

    def _extract_text(self) -> None:
        from ui.text_extraction_controller import TextExtractionController
        if not getattr(self, "_text_extraction_controller", None):
            self._text_extraction_controller = TextExtractionController(self)
        self._text_extraction_controller.open()

    def _merge_pdfs(self) -> None:
        from ui.merge_controller import MergeController
        if not getattr(self, "_merge_controller", None):
            self._merge_controller = MergeController(self)
        self._merge_controller.open()

    def _workspace_command(self, key, fallback):
        controller = getattr(self, "_merge_controller", None)
        if controller:
            controller.route(key, fallback)
        else:
            fallback()

    def _overlay_pdf(self) -> None:
        current = self.engine.original_path
        snapshot = None
        working = None
        if current and self.engine.is_modified:
            try:
                snapshot, working = self._working_snapshot(current)
            except Exception as exc:
                log_failure("viewer._overlay_pdf: cannot make preview snapshot", 10)
                self._error("PDF overlay preview failed", str(exc))
                return
        dialog = OverlayDialog(
            current, self, current_preview_path=working,
            current_modified=bool(snapshot),
        )
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.details:
            if snapshot:
                self._safe_cleanup(snapshot)()
            return
        details = dialog.details
        session = self._session
        original_targets = [Path(value).resolve() for value in details["targets"]]
        overrides = {current: working} if current and working else None
        records: list[OverlayFileResult] = []
        started = False
        result_seen = False

        def received(item: OverlayFileResult) -> None:
            records.append(item)

        def finished() -> None:
            if snapshot:
                self._safe_cleanup(snapshot)()
            if not started or self._closing:
                return
            if not result_seen:
                committed = [item.output for item in records if item.status == "completed"]
                self._reload_session_if_replaced(session, committed)
            reported = {item.source for item in records}
            output_folder = Path(str(details["output_folder"]))
            suffix = str(details["suffix"])
            overwrite = bool(details["overwrite"])
            for source in original_targets:
                if source not in reported:
                    output = source if overwrite and not suffix else output_folder / f"{source.stem}{suffix}.pdf"
                    records.append(OverlayFileResult(source, output, "skipped", "Not processed"))
            OverlayResultsDialog(records, output_folder, self).exec()

        def completed(values: list[Path]) -> None:
            nonlocal result_seen
            result_seen = True
            if values:
                self._batch_completed(session, values, "Overlay completed for {count} PDF file(s).")

        task = self._run_task(
            "Applying PDF overlay",
            overlay_pdfs,
            details["template"],
            original_targets,
            details["output_folder"],
            details["suffix"],
            details["overwrite"],
            options=details["options"],
            source_overrides=overrides,
            continue_on_error=True,
            progress_argument="progress",
            cancel_argument="is_cancelled",
            batch_argument="on_item",
            on_batch=received,
            on_result=completed,
            on_finished=finished,
        )
        started = task is not None

    def _compress_pdf(self) -> None:
        dialog = CompressionDialog(self.engine.original_path, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.details:
            return
        details = dialog.details
        paths = [Path(value).resolve() for value in details["paths"]]
        output_folder = details["output_folder"]
        current = self.engine.original_path
        session = self._session
        snapshot = None
        if current and self.engine.is_modified and current in paths:
            if not details["suffix"] and details["overwrite"]:
                self.info_bar.show_message(
                    "Save the current PDF before compressing it in place.",
                    "warning",
                    0,
                )
                return
            try:
                snapshot, working = self._working_snapshot(current)
            except Exception as exc:
                log_failure('viewer._compress_pdf: fallback after failure', 10)
                self._error("Compression failed", str(exc))
                return
            paths = [working if value == current else value for value in paths]
            # Only the single-current-file case needs the fallback folder
            # (the working snapshot lives in a temp dir); folder batches
            # must keep "use each source folder" semantics.
            if output_folder is None and len(paths) == 1:
                output_folder = str(current.parent)
        self._run_task(
            "Compressing PDF files",
            compress_pdfs,
            paths,
            output_folder,
            details["suffix"],
            details["overwrite"],
            details["garbage"],
            details["clean"],
            details["deflate"],
            details["deflate_images"],
            details["deflate_fonts"],
            details["linear"],
            progress_argument="progress",
            cancel_argument="is_cancelled",
            on_result=lambda values: self._batch_completed(
                session, values, "Compressed {count} PDF file(s)."
            ),
            on_finished=self._safe_cleanup(snapshot) if snapshot else None,
        )

    def _deep_search(self) -> None:
        existing = getattr(self, "_deep_search_dialog", None)
        if existing is not None:
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return
        dialog = DeepSearchDialog(self.settings.get_last_directory(), self)
        dialog.openRequested.connect(self._open_deep_search_result)
        dialog.hitOpenRequested.connect(self._open_deep_search_hit)
        dialog.destroyed.connect(lambda: setattr(self, "_deep_search_dialog", None))
        self._deep_search_dialog = dialog
        dialog.show()

    def _open_deep_search_result(self, path: str, method: str) -> None:
        if method == OPEN_NEW_TAB:
            self.open_in_new_tab(path)
        elif method == OPEN_CURRENT:
            self.load_file(path)
        else:
            from core.platform_service import PlatformService

            PlatformService.open_path(path)

    def _open_deep_search_hit(self, path: str, method: str, page: int) -> None:
        if method == OPEN_NEW_TAB:
            self.open_in_new_tab(path, on_open=lambda session: self._session_goto(session, page - 1))
        elif method == OPEN_CURRENT:
            self.load_file(path, on_open=lambda session: self._session_goto(session, page - 1))
        else:
            self._open_deep_search_result(path, method)

    def _merge_sheets(self) -> None:
        dialog = SpreadsheetMergeDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.details:
            return
        details = dialog.details
        self._run_task(
            "Merging spreadsheets",
            merge_spreadsheets,
            details["paths"],
            details["output"],
            details["skip_rows"],
            details["exclude_keywords"],
            details["first_cell_only"],
            details["encoding"],
            overwrite=details["overwrite"],
            progress_argument="progress",
            cancel_argument="is_cancelled",
        )

    def _scan_barcodes(self, *, preload_current: bool = True) -> None:
        dialog = BarcodeScanDialog(
            self.engine.original_path if preload_current else None, self
        )
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.details:
            return
        details = dialog.details
        paths = [Path(value).resolve() for value in details["paths"]]
        current = self.engine.original_path
        snapshot = None
        remap: dict[Path, Path] = {}
        if current and self.engine.is_modified and current in paths:
            try:
                snapshot, working = self._working_snapshot(current)
            except Exception as exc:
                log_failure('viewer._scan_barcodes: fallback after failure', 10)
                self._error("Barcode scan failed", str(exc))
                return
            paths = [working if value == current else value for value in paths]
            remap[working] = current
        self._run_task(
            "Scanning barcodes",
            scan_barcodes_batch,
            paths,
            details["page_range"],
            details["dpi"],
            on_result=lambda results: self._show_barcode_results(results, remap),
            barcode_types=details["barcode_types"],
            progress_argument="progress",
            cancel_argument="is_cancelled",
            on_finished=self._safe_cleanup(snapshot) if snapshot else None,
        )

    def _show_barcode_results(
        self,
        results: list[dict[str, object]],
        remap: dict[Path, Path] | None = None,
    ) -> None:
        for result in results:
            value = Path(str(result.get("path", ""))).resolve()
            if remap and value in remap:
                result["path"] = str(remap[value])
        BarcodeResultsDialog(results, self).exec()

    def _encrypt_pdf(self) -> None:
        source = self._require_source()
        if not source:
            return
        dialog = EncryptDialog(source, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.details:
            return
        details = dialog.details
        if Path(str(details["output"])).resolve() == source:
            self.info_bar.show_message(
                "Choose a new output file instead of the open PDF.", "error", 0
            )
            return
        input_source = source
        snapshot = None
        if self.engine.is_modified:
            try:
                snapshot, input_source = self._working_snapshot(source)
            except Exception as exc:
                log_failure('viewer._encrypt_pdf: fallback after failure', 10)
                self._error("Encryption failed", str(exc))
                return
        self._run_task(
            "Encrypting PDF",
            encrypt_pdf_file,
            input_source,
            str(details["output"]),
            user_password=str(details["user_password"]),
            owner_password=str(details["owner_password"]),
            encryption=int(details["algorithm"]),
            permissions=int(details["permissions"]),
            on_finished=self._safe_cleanup(snapshot) if snapshot else None,
        )

    def _decrypt_pdf(self) -> None:
        source = self._require_source()
        if not source:
            return
        dialog = DecryptDialog(source, self)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.output_path:
            return
        if Path(dialog.output_path).resolve() == source:
            self.info_bar.show_message(
                "Choose a new output file instead of the open PDF.", "error", 0
            )
            return
        input_source = source
        snapshot = None
        if self.engine.is_modified:
            try:
                snapshot, input_source = self._working_snapshot(source)
            except Exception as exc:
                log_failure('viewer._decrypt_pdf: fallback after failure', 10)
                self._error("Decryption failed", str(exc))
                return
        self._run_task(
            "Decrypting PDF",
            decrypt_pdf_file,
            input_source,
            dialog.output_path,
            password=self.engine.password,
            on_finished=self._safe_cleanup(snapshot) if snapshot else None,
        )

    def _run_task(
        self,
        label: str,
        function: Callable,
        *args,
        on_result: Callable | None = None,
        progress_argument: str | None = None,
        cancel_argument: str | None = None,
        batch_argument: str | None = None,
        on_batch: Callable | None = None,
        on_finished: Callable[[], None] | None = None,
        on_discard: Callable | None = None,
        callback_guard: Callable[[], bool] | None = None,
        **kwargs,
    ) -> FunctionTask | None:
        from auth.guard import worker_allowed
        if self._closing or self._mutation_controller.active:
            if on_finished:
                try:
                    on_finished()
                except Exception:
                    log_failure("Rejected task cleanup failed")
            return None
        if not worker_allowed():
            self.info_bar.show_message("Private account access is paused. Sign in before starting new work.", "warning")
            if on_finished:
                try:
                    on_finished()
                except Exception:
                    log_failure("Denied task cleanup failed")
            return None
        if self._tasks or self._printing:
            self.info_bar.show_message(
                "Wait for the current background operation to finish or cancel it first.",
                "warning",
            )
            if on_finished:
                try:
                    on_finished()
                except Exception:
                    log_failure("Busy task cleanup failed")
                    pass
            return None
        self._task_had_error = False
        task = FunctionTask(
            function,
            *args,
            progress_argument=progress_argument,
            cancel_argument=cancel_argument,
            batch_argument=batch_argument,
            discard_result=on_discard,
            **kwargs,
        )
        self._tasks.add(task)
        log_lifecycle("task.started", task=id(task), tasks=len(self._tasks))
        self.task_bar.start(label, cancellable=bool(cancel_argument), owner=task)
        self.command_bar.set_work_status(label)
        self.bottom_bar.set_status(label)

        def accepts_callbacks(*, allow_cancelled=False) -> bool:
            try:
                return (not self._closing and (allow_cancelled or not task.is_cancelled())
                        and (callback_guard is None or callback_guard()))
            except BaseException as exc:
                callback_failed("guard", exc)
                return False

        def progress(current: int, total: int, message: str) -> None:
            if not accepts_callbacks() or not self.task_bar.owns(task):
                return
            self.task_bar.update_progress(current, total, message)
            self.command_bar.set_work_status(message)
            self.bottom_bar.set_status(message)

        def callback_failed(stage, exc):
            log_failure("Task callback failed at " + stage)
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                task.signals.interrupted.emit(type(exc).__name__)
            elif not self._closing:
                self._task_had_error = True
                if label == "Opening document":
                    self._queued_open_status = "Error"
                message = f"{stage.title()} callback failed ({type(exc).__name__}). See diagnostics."
                if self.task_bar.owns(task):
                    self._task_failed(label, message)
                else:
                    self.info_bar.show_message(message, "error", 0)

        def result(value) -> None:
            if not accepts_callbacks():
                if on_discard is not None:
                    try:
                        on_discard(value)
                    except BaseException as exc:
                        callback_failed("discard", exc)
                return
            if on_result:
                try:
                    on_result(value)
                except BaseException as exc:
                    callback_failed("result", exc)
            else:
                name = (
                    Path(value).name
                    if isinstance(value, (str, os.PathLike, Path))
                    else "Operation complete"
                )
                self.info_bar.show_message(f"Completed: {name}", "success")

        def finished() -> None:
            self._tasks.discard(task)
            if self._queued_open_paths and not self._closing:
                self._show_queued_open_activity(completed_owner=task)
            if on_finished:
                try:
                    on_finished()
                except BaseException as exc:
                    callback_failed("finished", exc)
            log_lifecycle("task.finished", task=id(task), tasks=len(self._tasks))
            if self._closing:
                if not self._window_closed:
                    self.task_bar.clear(owner=task)
                return
            if not self._tasks and self.task_bar.clear(owner=task):
                self.command_bar.set_work_status("Ready")
                self.bottom_bar.set_status(self._queued_open_status if label == "Opening document"
                                           else "Error" if self._task_had_error else "Ready")

        task.signals.progress.connect(progress)
        if on_batch:
            def batch(item):
                if not self._closing:
                    try:
                        on_batch(item)
                    except BaseException as exc:
                        callback_failed("batch", exc)
            task.signals.batch.connect(batch)
        task.signals.result.connect(result)
        task.signals.cancelled.connect(
            lambda: (
                None
                if not accepts_callbacks(allow_cancelled=True)
                else self.info_bar.show_message(f"Cancelled: {label}", "info")
            )
        )
        task.signals.error.connect(
            lambda message: None if not accepts_callbacks() else self._task_failed(label, message)
        )
        task.signals.finished.connect(finished)
        self._thread_pool.start(task)
        return task

    def _cancel_tasks(self) -> None:
        self._pending_searches.clear()
        controller = getattr(self, "_print_controller", None)
        if controller is not None:
            controller.cancel()
            self.task_bar.set_cancelling()
            self.bottom_bar.set_status("Cancelling…")
            return
        if not self._tasks:
            return
        for task in list(self._tasks):
            task.cancel()
        self.task_bar.set_cancelling()
        self.command_bar.set_work_status("Cancelling…")
        self.bottom_bar.set_status("Cancelling…")

    def _task_failed(self, label: str, message: str) -> None:
        self._task_had_error = True
        if label == "Opening document":
            self._queued_open_status = "Error"
        self.info_bar.show_message(f"{label} failed: {message}", "error", 0)
        self.command_bar.set_work_status("Ready")
        self.bottom_bar.set_status("Error")

    # --- Preferences/help/errors ----------------------------------------
    def _preferences_commands(self) -> list[Command]:
        controller = getattr(self, "_mode_controller", None)
        return controller.preferences_commands() if controller else self._commands

    def show_preferences(self) -> None:
        dialog = PreferencesDialog(self.settings, self, self._preferences_commands())
        controller = getattr(self, "_mode_controller", None)
        if controller and controller.modes.mode.value == "afp":
            dialog.shortcut_filter.setText("AFP Studio")
        if dialog.exec() == QDialog.DialogCode.Accepted:
            refresh_capabilities()
            self.side_panel.refresh_capabilities()
            self._set_motion_enabled(
                bool(self.settings.get("animations_enabled", True))
            )
            self._apply_theme(self.settings.get_theme())
            self._build_command_registry()
            self._apply_command_shortcuts()
            for comparison in getattr(self, "_comparison_dialogs", []):
                comparison.refresh_shortcuts()
            palette = getattr(self, "_command_palette", None)
            if palette is not None:
                palette.close()

    def _show_readme(self) -> None:
        ReadmeDialog(self).exec()

    def save_all_files(self) -> None:
        sessions = [
            session
            for session in self._sessions
            if session.engine.is_loaded() and (
                session.engine.is_modified
                or (session.form_draft is not None and session.form_draft.changed)
            )
        ]
        if not sessions:
            self.info_bar.show_message("No files need to be saved.", "info")
            return
        saved = 0
        skipped = 0
        for session in sessions:
            self.workspace.set_current_session(session)
            self._session = session
            if not self._confirm_form_draft_for_save():
                skipped += 1
                continue
            if session.engine.original_path is None:
                # Never-saved documents need a file name: prompt Save As
                # instead of silently dropping their changes.
                initial = start_in_save_directory(
                    self,
                    (
                        f"{session.document_name}.pdf"
                        if not session.document_name.casefold().endswith(".pdf")
                        else session.document_name
                    ),
                )
                path, _ = QFileDialog.getSaveFileName(
                    self, f"Save {session.document_name} As", initial, "PDF (*.pdf)"
                )
                if not path:
                    skipped += 1
                    continue
                if not path.casefold().endswith(".pdf"):
                    path += ".pdf"
                try:
                    target = session.engine.save_as(path)
                except Exception as exc:
                    log_failure('viewer.save_all_files: fallback after failure', 10)
                    self._error("Save failed", f"{session.document_name}: {exc}")
                    continue
                remember_save_directory(self, target)
                session.display_path = target
                self.workspace.update_tab_title(session)
                saved += 1
                continue
            try:
                target = session.engine.save()
                session.display_path = target
                self.workspace.update_tab_title(session)
                saved += 1
            except Exception as exc:
                log_failure('viewer.save_all_files: fallback after failure', 10)
                self._error("Save failed", f"{session.document_name}: {exc}")
        if saved:
            self.info_bar.show_message(f"💾 Saved {saved} file(s).", "success")
        if skipped:
            self.info_bar.show_message(
                f"⚠ {skipped} file(s) were not saved because no file name was chosen.",
                "warning",
                0,
            )
        self._sync_modified_state()

    def _rotate_current(self, angle: int) -> None:
        session = self._session
        if session is None or not session.engine.is_loaded():
            return
        try:
            with self._page_transaction("Rotate Page") as allowed:
                if not allowed:
                    return
                session.engine.rotate_pages([session.page], angle)
        except Exception as exc:
            log_failure('viewer._rotate_current: fallback after failure', 10)
            self.info_bar.show_message(f"Rotate failed: {exc}", "error", 0)
            return
        session.canvas.refresh()
        self._sync_modified_state()
        self.info_bar.show_message(
            "🔄 Page rotated. Save the document to keep the change.", "success"
        )

    def _rotate_box_pages(self, angle: int) -> None:
        """Rotate the pages entered in the bottom page box (legacy ROTATE row)."""
        session = self._session
        if session is None or not session.engine.is_loaded():
            return
        raw = self.bottom_bar.page_box_text()
        try:
            pages = parse_page_range(raw, session.engine.page_count)
        except ValueError as exc:
            self.info_bar.show_message(f"Rotate failed: {exc}", "error", 0)
            return
        if not pages:
            self.info_bar.show_message(
                "Enter a page number (or a range like 1-3,5) in the page box first.",
                "warning",
                0,
            )
            return
        try:
            with self._page_transaction("Rotate Pages") as allowed:
                if not allowed:
                    return
                session.engine.rotate_pages(pages, angle)
        except Exception as exc:
            log_failure('viewer._rotate_box_pages: fallback after failure', 10)
            self.info_bar.show_message(f"Rotate failed: {exc}", "error", 0)
            return
        session.canvas.refresh()
        self._sync_modified_state()
        self.info_bar.show_message(
            f"🔄 Rotated {len(pages)} page(s). Save the document to keep the change.",
            "success",
        )

    def _handle_thumbnail_action(self, session: DocumentSession, key: str) -> None:
        self.workspace.set_current_session(session)
        self._session = session
        if not session.engine.is_loaded():
            return
        if key == "insert":
            self._insert_pages_dialog()
        elif key == "delete_current":
            answer = QMessageBox.question(
                self,
                "Delete page",
                f"Delete page {session.page + 1}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            page_number = session.page + 1
            try:
                with self._page_transaction("Delete Page") as allowed:
                    if not allowed:
                        return
                    session.engine.delete_page(session.page)
            except Exception as exc:
                log_failure('viewer._handle_thumbnail_action: fallback after failure', 10)
                self.info_bar.show_message(f"Delete failed: {exc}", "error", 0)
                return
            self._after_page_count_change()
            self._reload_thumbnails(session)
            self.info_bar.show_message(
                f"🗑 Deleted page {page_number}. Save the document to keep the change.",
                "success",
            )
        elif key == "extract_current":
            suggested = (
                f"{session.engine.original_path.stem}_page_{session.page + 1}.pdf"
                if session.engine.original_path
                else f"page_{session.page + 1}.pdf"
            )
            path, _ = QFileDialog.getSaveFileName(
                self,
                "Extract Current Page",
                start_in_save_directory(
                    self,
                    suggested,
                    (
                        session.engine.original_path.parent
                        if session.engine.original_path
                        else None
                    ),
                ),
                "PDF (*.pdf)",
            )
            if path:
                remember_save_directory(self, path)
                if not path.casefold().endswith(".pdf"):
                    path += ".pdf"
                if (
                    session.engine.original_path
                    and Path(path).resolve() == session.engine.original_path
                ):
                    self.info_bar.show_message(
                        "Choose a new output file instead of the open PDF.", "error", 0
                    )
                    return
                try:
                    target = session.engine.extract_pages([session.page], path)
                    self.info_bar.show_message(f"📄 Created {target.name}", "success")
                except Exception as exc:
                    log_failure('viewer._handle_thumbnail_action: fallback after failure', 10)
                    self.info_bar.show_message(f"Extract failed: {exc}", "error", 0)
        elif key == "rotate":
            self._show_context("rotate")
        elif key == "search":
            self._show_nav_tab("search")
            session.nav_panel.search.focus_query()
        elif key == "info":
            self.show_document_info()

    def _scan_barcodes_batch(self) -> None:
        self._scan_barcodes(preload_current=False)

    def _set_default_app(self) -> None:
        """Register the app as the default handler for PDF/PS/EPS files."""
        if not is_installed():
            self.info_bar.show_message(
                "Default-app registration is available in the installed version.",
                "info",
            )
            return
        if register_default_app():
            self.info_bar.show_message(
                "PDFDocuEdit Pro is now the default app for PDF, PS and EPS files.",
                "success",
            )
        else:
            self.info_bar.show_message(
                "Windows keeps its own file association. Choose PDFDocuEdit Pro "
                "in the Settings window that just opened.",
                "warning",
                0,
            )
            open_default_apps_settings()

    def offer_default_app(self) -> None:
        """One-time prompt when the installed app is not the default handler."""
        if not is_installed():
            return
        if self.settings.get("default_app_prompt_shown", False):
            return
        self.settings.set("default_app_prompt_shown", True)
        if is_default_app():
            return
        answer = QMessageBox.question(
            self,
            "Set as default app",
            "PDFDocuEdit Pro is not the default app for PDF/PS files.\n"
            "Set it as the default now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._set_default_app()

    def _check_for_updates(self) -> None:
        if self._pdf_only_window:
            self.document_windows.primary._check_for_updates()
            return
        from auth.config import configuration
        from updates.target import build_target
        if configuration() is not None and build_target().channel != "private":
            self._error("Private test build", "Public updates are disabled in this internal build.")
            return
        from ui.update_dialog import UpdateDialog

        dialog = getattr(self, "_update_dialog", None)
        if dialog is None:
            dialog = self._update_dialog = UpdateDialog(self)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "About PDFDocuEdit Pro",
            f"<h3>PDFDocuEdit Pro V{APP_VERSION}</h3>"
            "<p>A cross-platform PDF workspace built with Python, PyQt6 and PyMuPDF.</p>"
            "<p><b>Developer:</b> Andy Leung</p>"
            f"<p>{COPYRIGHT_NOTICE}</p>"
            "<p>Interface icons are provided by Lucide under the ISC License.</p>",
        )

    def _error(self, title: str, message: str) -> None:
        """Non-blocking error report: persistent info bar + status text.

        Operation failures must never freeze the UI behind a modal dialog
        (a failed background job would otherwise interrupt unrelated work).
        """
        self.command_bar.set_work_status("Ready")
        self.bottom_bar.set_status("Error")
        self.info_bar.show_message(message, "error", 0)

    # --- Qt events -------------------------------------------------------
    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            self.command_bar.set_maximized(self.isMaximized())
            resize_handles = getattr(self, "_resize_handles", None)
            if resize_handles is not None:
                resize_handles.update()
        super().changeEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        resize_handles = getattr(self, "_resize_handles", None)
        if resize_handles is not None:
            resize_handles.update()
        # Responsive collapse is temporary and must not overwrite user choice.
        if getattr(self, "_auto_collapsed_sidebar", False) and self.width() >= 1050:
            blocked = self.side_panel.blockSignals(True)
            try:
                self.side_panel.set_collapsed(False, animate=False)
            finally:
                self.side_panel.blockSignals(blocked)
            self._auto_collapsed_sidebar = False

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() and any(
            url.toLocalFile().lower().endswith((".pdf", ".ps", ".eps"))
            for url in event.mimeData().urls()
        ):
            if not self.engine.is_loaded():
                self.workspace.set_drag_active(True)
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self.workspace.set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        self.workspace.set_drag_active(False)
        paths = [
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.toLocalFile().lower().endswith((".pdf", ".ps", ".eps"))
        ]
        if not paths:
            return
        self.load_file(paths[0])
        for extra in paths[1:]:
            self.open_in_new_tab(extra)

    def _retire_pdf_sessions(self):
        """Retry only sessions whose safe retirement has not been installed."""
        if not hasattr(self, "_window_reader_events"):
            self._window_reader_events = []
            self._retired_pdf_sessions = set()
        for session in list(self._sessions):
            if session in self._retired_pdf_sessions:
                continue
            self._window_reader_events.extend(session.canvas.reader_events())
            self._window_reader_events.extend(session.nav_panel.thumbnails.reader_events())
            if session.split_canvas is not None:
                self._window_reader_events.extend(session.split_canvas.reader_events())
            session.close()
            self._retired_pdf_sessions.add(session)
        return all(reader.is_set() for reader in self._window_reader_events)

    def _defer_close(self, reason):
        self._close_lifecycle.defer(reason)

    def closeEvent(self, event: QCloseEvent) -> None:
        lifecycle = self._close_lifecycle
        if lifecycle.handling_close:
            event.ignore()
            return
        lifecycle.handling_close = True
        try:
            lifecycle.start_attempt()
            self._close_event_checked(event)
            if (not event.isAccepted() and not self._closing and not lifecycle.is_failed
                    and not self._mutation_controller.active and not self.document_windows.pending_exit):
                lifecycle.cancel_preflight()
        except Exception:
            event.ignore()
            lifecycle.failed()
        finally:
            lifecycle.handling_close = False

    def _close_event_checked(self, event: QCloseEvent) -> None:
        lifecycle = self._close_lifecycle
        if self._mutation_controller.active:
            event.ignore()
            self._defer_close("mutation")
            return
        manager = getattr(self, "document_windows", None)
        dialog = getattr(self, "_update_dialog", None)
        if self._printing or (dialog is not None and dialog.busy()):
            event.ignore()
            lifecycle.failed('printing_or_update')
            return
        if manager and self is manager.primary and not manager.prepare_application_close():
            event.ignore()
            return
        controller = getattr(self, "_mode_controller", None)
        merge_only = getattr(self, "_merge_controller", None) if controller is None else None
        if controller:
            if not controller.prepare_exit():
                event.ignore()
                return
        elif merge_only:
            if not merge_only.prepare_exit():
                event.ignore()
                return
        elif not self._window_exit_approved:
            previous = self._session
            try:
                for session in list(self._sessions):
                    self._session = session
                    if not self._confirm_discard_changes():
                        event.ignore()
                        return
            finally:
                self._session = previous
        # Every recoverable check happens before cancellation or reader retirement.
        lifecycle.prepare_preferences()
        lifecycle.mark_teardown_started()
        extraction_dialogs = list(getattr(self, "_text_extraction_dialogs", []))
        for extraction in extraction_dialogs:
            extraction.reject()
        search = getattr(self, "_deep_search_dialog", None)
        if search is not None:
            # Initiate both cancellations before waiting on either dependency.
            # Once the close deadline expires, a paused search must not prevent
            # re-entry that would otherwise finally wake it.
            search.close()
        if any(not extraction.host.released for extraction in extraction_dialogs):
            event.ignore()
            self._defer_close("pdf_tools")
            return
        if search is not None:
            # Hidden non-modal tools do not receive a close event when their
            # owner closes. Wake paused search workers before Qt teardown.
            if search.background_task_count():
                event.ignore()
                self._defer_close("deep_search")
                return
        self.workspace.end_pair()
        if controller:
            if not controller.shutdown_workspaces():
                event.ignore()
                self._defer_close("workspace_readers" if not self._tasks else "pdf_tasks")
                return
        elif merge_only and not merge_only.shutdown():
            event.ignore()
            self._defer_close("tool_workers")
            return
        comparisons = list(getattr(self, "_comparison_dialogs", []))
        for comparison in comparisons:
            comparison.close()
        if any(comparison._task is not None for comparison in comparisons):
            event.ignore()
            self._defer_close("comparison")
            return
        pdf_operations = list(getattr(self, "_pdf_operation_dialogs", []))
        for operation in pdf_operations:
            operation.reject()
        if any(operation.worker for operation in pdf_operations):
            event.ignore()
            self._defer_close("pdf_tools")
            return
        for task in list(self._tasks):
            task.cancel()
        self._pending_searches.clear()
        self._queued_open_paths.clear()
        if self._tasks:
            event.ignore()
            self._defer_close("pdf_tasks")
            return
        if not controller:
            self._window_exit_approved = True
            if not self._retire_pdf_sessions():
                event.ignore()
                self._defer_close("pdf_readers")
                return
        self._window_closed = True
        lifecycle.finished()
        if manager:
            manager.window_closed(self)
        event.accept()
