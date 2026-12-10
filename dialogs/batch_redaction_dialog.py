"""Single-PDF workbench for reviewing and delivering batch redactions."""
from dataclasses import replace
from pathlib import Path
from re import match

import pymupdf as fitz
from PyQt6.QtCore import QRectF, QSettings, QSignalBlocker, Qt, QThreadPool, QUrl
from PyQt6.QtGui import QColor, QDesktopServices, QKeySequence, QPen, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from composition.designer.mailpiece_region import RegionView
from composition.template.model import MM_TO_PT
from core.batch_redaction import (
    Candidate,
    RegionRule,
    approved_rectangles,
    capture_source,
    deliver,
    preflight_review,
    preview_page,
    scan_review,
)
from core.pdf_engine import parse_page_range
from core.tasks import FunctionTask

from .base import windows_safe_filename_component

ROLE = Qt.ItemDataRole.UserRole
LAYOUT = 'dialogs/batch-redaction-workbench'


class ReviewCanvas(RegionView):
    def mousePressEvent(self, event):
        if (self.loading and self.dialog.rendered_page == self.dialog.index and self.dragMode() == self.DragMode.NoDrag
                and event.button() == Qt.MouseButton.LeftButton):
            for item in self.items(event.pos()):
                number = item.data(1)
                if number is not None:
                    if self.dialog.items.currentRow() == number:
                        self.dialog._candidate_changed(number)
                    else:
                        self.dialog.items.setCurrentRow(number)
                    event.accept()
                    return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.dialog.drawing is not None:
            self.dialog.cancel_draw()
            event.accept()
        else:
            super().keyPressEvent(event)

    def focus_candidate(self, rect):
        self.fit_mode = False
        box = rect.adjusted(-8, -8, 8, 8)
        self.fitInView(box, Qt.AspectRatioMode.KeepAspectRatio)
        if self.transform().m11() > 22:
            self.resetTransform()
            self.scale(22, 22)
            self.centerOn(rect.center())


class BatchRedactionDialog(QDialog):
    def __init__(self, engine, page, current, parent=None, *, selected_text=''):
        super().__init__(parent)
        self.setWindowTitle('Batch Redaction')
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.engine, self.current = engine, current
        self.source = self.task = self.transforms = self.result_path = None
        self.operation = self.outcome = self.rendered_page = self.drawing = None
        self.scanned_pages = None
        self.no_text = ()
        self.closing = self.focus_after_preview = False
        self.job_blocker = ''
        self.candidates, self.decisions, self.labels, self.issues = {}, {}, {}, {}
        self.checked, self.rows = set(), {}
        self.rules, self.effects, self.history = [], [], []
        self.next_rule = 1
        self.preferences = QSettings()
        self.setMinimumSize(660, 480)

        # RegionView shares its coordinate and drag handling with other tools.
        self.whole = QCheckBox(self)
        self.whole.setChecked(True)
        self.whole.hide()
        self.region = [QDoubleSpinBox(self) for _ in range(4)]
        for control in self.region:
            control.setRange(0, 1_000_000)
            control.setDecimals(6)
            control.hide()

        root = QVBoxLayout(self)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        preview = QWidget()
        preview_layout = QVBoxLayout(preview)
        preview_layout.setContentsMargins(0, 0, 0, 0)
        navigation = QHBoxLayout()
        self.page = QSpinBox()
        self.page.setAccessibleName('Source page')
        self.page.setPrefix('Page ')
        self.page.setSuffix(f' / {engine.page_count}')
        self.page.setRange(1, engine.page_count)
        self.page.setValue(page + 1)
        self.page.valueChanged.connect(self._page_changed)
        navigation.addWidget(self.page)
        navigation.addStretch()
        self.canvas = ReviewCanvas(self)
        self.canvas.setAccessibleName('Redaction review preview')
        self.canvas.setToolTip('Select a candidate to zoom in. Ctrl+wheel zooms and Space pans. Orange dashes show content affected outside candidates.')
        self.canvas.loading = True
        self.fit = self.button('Fit page', self._fit_preview, navigation)
        preview_layout.addLayout(navigation)
        preview_layout.addWidget(self.canvas, 1)
        self.splitter.addWidget(preview)

        self.tabs = QTabWidget()
        self.tabs.setMinimumWidth(290)
        rules_layout = self._new_tab('Rules')
        rules_layout.addWidget(QLabel('Exact text · one term per line · case sensitive'))
        self.query = QPlainTextEdit()
        self.query.setAccessibleName('Search terms')
        self.query.setPlaceholderText('Paste names, reference numbers or other exact text')
        self.query.setMaximumHeight(110)
        self.query.setPlainText(selected_text)
        rules_layout.addWidget(self.query)
        self.range = QLineEdit(placeholderText='All pages, or e.g. 1–5, 8')
        self.range.setAccessibleName('Source page range')
        scope = QHBoxLayout()
        scope.addWidget(QLabel('Pages'))
        scope.addWidget(self.range, 1)
        rules_layout.addLayout(scope)
        self.region_rules = QListWidget()
        self.region_rules.setAccessibleName('Region rules')
        self.region_rules.currentRowChanged.connect(self._rule_selection_changed)
        rules_layout.addWidget(self.region_rules, 1)
        self.repeat = QCheckBox('Repeat new area on matching pages')
        rules_layout.addWidget(self.repeat)
        region_actions = QHBoxLayout()
        self.draw = self.button('Draw area', lambda: self._begin_draw('new-rule'), region_actions)
        self.edit_rule = self.button('Redraw rule', lambda: self._begin_draw('edit-rule'), region_actions)
        self.delete_rule = self.button('Remove rule', self._remove_rule, region_actions)
        rules_layout.addLayout(region_actions)
        self.scan = self.button('Find candidates', self._scan, rules_layout)
        self.scan_summary = QLabel(wordWrap=True)
        rules_layout.addWidget(self.scan_summary)
        self.show_no_text = self.button('Review pages without text', self._show_no_text, rules_layout)

        review = self._new_tab('Review')
        page_actions = QHBoxLayout()
        self.filter = QComboBox()
        for label, key in [('All pages with candidates', 'all'), ('Pending', 'pending'),
                           ('Needs attention', 'attention'), ('No extractable text', 'no_text'),
                           ('Approved', 'approved'), ('Excluded', 'excluded')]:
            self.filter.addItem(label, key)
        self.filter.setAccessibleName('Filter review pages')
        self.filter.currentIndexChanged.connect(self._refresh_pages)
        page_actions.addWidget(self.filter, 1)
        self.next_pending = self.button('Next pending', self._next_pending, page_actions)
        review.addLayout(page_actions)
        self.pages = QListWidget()
        self.pages.setAccessibleName('Review pages. Check pages to propose bulk approval')
        self.pages.currentItemChanged.connect(self._select_page)
        self.pages.itemChanged.connect(self._checked_page)
        review.addWidget(self.pages, 3)
        checks = QHBoxLayout()
        self.check_visible = self.button('Check visible pending pages', self._check_visible, checks)
        self.clear_checks = self.button('Clear checks', self._clear_checks, checks)
        review.addLayout(checks)
        self.bulk = self.button('Approve checked pages…', self._bulk_approve, review)
        self.items = QListWidget()
        self.items.setAccessibleName('Candidates on the current page')
        self.items.currentRowChanged.connect(self._candidate_changed)
        review.addWidget(self.items, 2)
        row = QHBoxLayout()
        self.approve = self.button('Approve', lambda: self._approve(False), row)
        self.exclude = self.button('Exclude', self._exclude, row)
        self.approve_page = self.button('Approve page', lambda: self._approve(True), row)
        review.addLayout(row)
        row = QHBoxLayout()
        self.redraw = self.button('Redraw area', lambda: self._begin_draw('replace-hit'), row)
        self.add_area = self.button('Add page area', lambda: self._begin_draw('add-hit'), row)
        self.undo = self.button('Undo decision', self._undo, row)
        review.addLayout(row)

        output = self._new_tab('Output')
        self.output_summary = QLabel(textFormat=Qt.TextFormat.PlainText, wordWrap=True)
        output.addWidget(self.output_summary)
        self.include_report = QCheckBox('Include Excel Review Report')
        output.addWidget(self.include_report)
        output.addStretch()
        open_actions = QHBoxLayout()
        self.open_pdf = self.button('Open PDF', lambda: self._open_output(False), open_actions)
        self.open_folder = self.button('Open folder', lambda: self._open_output(True), open_actions)
        output.addLayout(open_actions)
        self.splitter.addWidget(self.tabs)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        self.splitter.setSizes([620, 420])
        root.addWidget(self.splitter, 1)

        self.status = QLabel('Preparing PDF snapshot…', textFormat=Qt.TextFormat.PlainText, wordWrap=True)
        root.addWidget(self.status)
        self.progress = QProgressBar()
        root.addWidget(self.progress)
        self.save_status = QLabel(textFormat=Qt.TextFormat.PlainText, wordWrap=True)
        root.addWidget(self.save_status)
        bottom = QHBoxLayout()
        self.attention = self.button('Go to issue', self._go_to_issue, bottom)
        bottom.addStretch()
        self.cancel_task = self.button('Cancel task', self._cancel, bottom)
        self.export = self.button('Save Verified PDF…', self._export, bottom)
        self.button('Close', self.reject, bottom)
        root.addLayout(bottom)
        self.include_report.toggled.connect(self._refresh_actions)
        self.query.textChanged.connect(self._rules_changed)
        self.range.textChanged.connect(self._rules_changed)
        for widget, key, trigger in ((self.items, 'Ctrl+Return', lambda: self.approve.click()),
                                     (self.items, 'Delete', self.exclude.click),
                                     (self.pages, 'Ctrl+Down', self.next_pending.click),
                                     (self.items, 'Ctrl+Down', self.next_pending.click),
                                     (self.items, 'Ctrl+Z', self.undo.click)):
            shortcut = QShortcut(QKeySequence(key), widget)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(trigger)
        self._restore_layout()
        self._start('snapshot', capture_source, engine, (engine.document_id, engine.revision),
                    cancel_argument='is_cancelled')

    @staticmethod
    def button(text, callback, layout):
        button = QPushButton(text)
        button.setAutoDefault(False)
        button.clicked.connect(callback)
        layout.addWidget(button)
        return button

    def _new_tab(self, title):
        page = QWidget()
        self.tabs.addTab(page, title)
        return QVBoxLayout(page)

    def _restore_layout(self):
        available = self.screen().availableGeometry()
        self.resize(round(available.width() * .90), round(available.height() * .88))
        geometry = self.preferences.value(LAYOUT + '/geometry')
        if geometry:
            self.restoreGeometry(geometry)
        split = self.preferences.value(LAYOUT + '/splitter')
        if split:
            self.splitter.restoreState(split)

    @property
    def index(self):
        return self.page.value() - 1

    def _boxes(self, index):
        return tuple(item.box for item in self.candidates[index])

    def _summary(self):
        approved = sum(row.count(True) for row in self.decisions.values())
        excluded = sum(row.count(False) for row in self.decisions.values())
        pending = sum(row.count(None) for row in self.decisions.values())
        return approved, excluded, pending

    def _refresh_actions(self):
        idle = self.task is None
        source_ready = self.source is not None and self.current() and self.result_path is None and not self.closing
        reviewing = idle and source_ready and self.scanned_pages is not None
        ready = idle and source_ready and self.rendered_page == self.index and self.drawing is None
        chosen = self.items.currentRow()
        row = self.decisions.get(self.index, [])
        selected = 0 <= chosen < len(row)
        approved, excluded, pending = self._summary()
        for widget in (self.query, self.range, self.region_rules, self.repeat):
            widget.setEnabled(idle and source_ready and self.drawing is None)
        for widget in (self.page, self.pages, self.filter):
            widget.setEnabled(source_ready and self.drawing is None and (idle or self.operation == 'preview'))
        self.draw.setEnabled(ready)
        self.edit_rule.setEnabled(ready and self.region_rules.currentRow() >= 0)
        self.delete_rule.setEnabled(self.edit_rule.isEnabled())
        self.scan.setEnabled(idle and source_ready and self.drawing is None)
        self.show_no_text.setVisible(bool(self.no_text))
        self.show_no_text.setEnabled(reviewing and self.drawing is None)
        self.approve.setEnabled(ready and selected and self.candidates[self.index][chosen].box is not None)
        self.exclude.setEnabled(ready and selected)
        self.approve_page.setEnabled(ready and None in row)
        self.redraw.setEnabled(ready and selected)
        self.add_area.setEnabled(ready and self.scanned_pages is not None and self.index in self.scanned_pages)
        self.undo.setEnabled(reviewing and bool(self.history) and self.drawing is None)
        self.next_pending.setEnabled(reviewing and pending > 0 and self.drawing is None)
        eligible = reviewing and self.drawing is None
        pending_checked = sum(None in self.decisions[index] for index in self.checked)
        self.bulk.setText(f'Approve checked pages… ({pending_checked})' if pending_checked else 'Approve checked pages…')
        self.bulk.setEnabled(eligible and pending_checked > 0 and not self.job_blocker)
        self.check_visible.setEnabled(eligible and any(None in self.decisions.get(index, ()) and index not in self.checked
                                                       for index in self.rows))
        self.clear_checks.setEnabled(eligible and bool(self.checked))
        self.attention.setEnabled(reviewing and (bool(self.issues) or pending > 0))
        self.include_report.setEnabled(idle and self.result_path is None)
        self.open_folder.setEnabled(self.result_path is not None)
        self.open_pdf.setEnabled(self.result_path is not None)
        if self.result_path is not None:
            message = f'Verified output saved to {self.result_path}'
        elif self.job_blocker:
            message = self.job_blocker
        elif self.scanned_pages is None:
            message = 'Find candidates before saving.'
        elif self.issues:
            first = min(self.issues)
            message = f'Page {first + 1} needs attention. Use Go to issue.'
        elif pending:
            message = f'{pending} pending in {sum(None in row for row in self.decisions.values())} page(s).'
        elif not approved:
            message = 'Approve at least one candidate before saving.'
        else:
            message = 'Ready to save a verified copy.'
        self.output_summary.setText(f'{approved} approved · {excluded} excluded\n{message}')
        self.save_status.setText(message if self.result_path is None else 'Verified output saved.')
        self.export.setText('Deliver PDF + Excel…' if self.include_report.isChecked() else 'Save Verified PDF…')
        self.export.setEnabled(reviewing and approved > 0 and not (pending or self.job_blocker or self.issues)
                               and self.drawing is None)
        self.cancel_task.setVisible(not idle and self.operation != 'preview')
        self.progress.setVisible(not idle and self.operation != 'preview')

    def _start(self, operation, function, *args, **kwargs):
        self.operation, self.outcome, self.error = operation, None, ''
        self.progress.setRange(0, 0)
        task = self.task = FunctionTask(function, *args, **kwargs)
        task.signals.result.connect(self._receive)
        task.signals.batch.connect(self._receive)
        task.signals.error.connect(self._error)
        task.signals.progress.connect(self._progress)
        task.signals.cancelled.connect(self._cancelled)
        task.signals.finished.connect(self._finished)
        self.cancel_task.setEnabled(True)
        self._refresh_actions()
        QThreadPool.globalInstance().start(task)

    def _receive(self, value):
        self.outcome = value

    def _error(self, error):
        self.error = error

    def _cancelled(self):
        self.error = 'Task cancelled.'

    def _progress(self, current, total, text):
        self.progress.setRange(0, total)
        self.progress.setValue(current)
        self.status.setText(text)

    def _finished(self):
        self.task = None
        operation, value, error = self.operation, self.outcome, self.error
        self.outcome = None
        if self.closing:
            self.reject()
            return
        if operation == 'export' and value is not None:
            self.result_path = value
            self.status.setText(f'Verified output saved to {value}')
            self.tabs.setCurrentIndex(2)
        elif error:
            if operation == 'export' and (page := match(r'Page (\d+):', error)):
                self.issues[int(page[1]) - 1] = error
                self._refresh_pages()
            self.status.setText(error)
        elif operation == 'snapshot':
            self.source = value
            self._preview()
        elif operation == 'scan':
            self._load_scan(value)
        elif operation == 'preview':
            if self.preview_index == self.index:
                self._show_preview(value)
            else:
                self._preview()
        elif operation in ('approve', 'bulk'):
            self._apply_preflight(value, bulk=operation == 'bulk')
        self._refresh_actions()

    def _rules_changed(self):
        self.scanned_pages = None
        self.job_blocker = ''
        self.candidates.clear()
        self.labels.clear()
        self.decisions.clear()
        self.issues.clear()
        self.checked.clear()
        self.history.clear()
        self.effects.clear()
        self.scan_summary.clear()
        self.no_text = ()
        self._refresh_pages()
        self._refresh_items()
        self._paint()
        self._refresh_actions()

    def _scan(self):
        raw = self.range.text().strip().replace('–', '-')
        try:
            pages = tuple(parse_page_range(raw, self.source.count)) if raw else range(self.source.count)
            for part in map(str.strip, raw.split(',')):
                if part and part.casefold() not in {'all', 'odd', 'even'}:
                    if any(not 1 <= int(endpoint) <= self.source.count for endpoint in part.split('-', 1)):
                        raise ValueError(f'Choose page numbers from 1 to {self.source.count}.')
            if any(not rule.repeat and rule.anchor not in pages for rule in self.rules):
                raise ValueError('Include every single-page region in the page range, or remove that rule.')
            queries = tuple(dict.fromkeys(line for line in self.query.toPlainText().splitlines() if line.strip()))
            if not (queries or self.rules):
                raise ValueError('Enter search text or draw an area.')
            if not pages:
                raise ValueError('Choose at least one source page.')
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self._rules_changed()
        self.scan_pages = pages
        self._start('scan', scan_review, self.source, pages, queries, tuple(self.rules),
                    progress_argument='progress', cancel_argument='is_cancelled')

    def _load_scan(self, result):
        self.scanned_pages = self.scan_pages
        self.no_text = result.no_text
        self.candidates, self.labels, self.job_blocker = result.pages, result.labels, result.blocker
        self.decisions = {index: [None] * len(items) for index, items in result.pages.items()}
        count = sum(hit.box is not None for row in result.pages.values() for hit in row)
        message = f'{count} candidate(s) on {len(result.pages)} page(s).'
        if result.no_text:
            numbers = ', '.join(str(page + 1) for page in result.no_text[:8])
            suffix = '…' if len(result.no_text) > 8 else ''
            message += f' No extractable text on {len(result.no_text)} page(s): {numbers}{suffix}. Use Add page area on those pages.'
        self.scan_summary.setText(message)
        self.status.setText(message)
        self._refresh_pages()
        if result.pages:
            self.filter.setCurrentIndex(self.filter.findData('all'))
            self.tabs.setCurrentIndex(1)
            self._goto(next(iter(result.pages)))
        elif result.no_text:
            self._show_no_text()
        else:
            self._refresh_items()

    def _show_no_text(self):
        self.filter.setCurrentIndex(self.filter.findData('no_text'))
        self.tabs.setCurrentIndex(1)
        self._goto(self.no_text[0])

    def _fit_preview(self):
        self.focus_after_preview = False
        self.canvas.fit_page()

    def _goto(self, page):
        if self.index == page:
            self._page_changed()
        else:
            self.page.setValue(page + 1)

    def _page_changed(self):
        self.effects.clear()
        if self.rendered_page is not None and self.rendered_page != self.index:
            self.canvas.anchor = self.canvas.region_item = None
            self.canvas.scene().clear()
        self._select_page_row()
        self._refresh_items()
        self._preview()

    def _preview(self):
        if self.task is not None or self.source is None or self.closing:
            return
        self.rendered_page = self.transforms = None
        self.canvas.loading = True
        self.preview_index = self.index
        boxes = tuple(box for box in self._boxes(self.index) if box is not None) if self.index in self.candidates else ()
        self._start('preview', preview_page, self.source, self.index, boxes, with_review_status=True)

    def _show_preview(self, value):
        image, size, to_pdf, to_display, self.effects, issue = value
        self.transforms = fitz.Matrix(*to_pdf), fitz.Matrix(*to_display)
        self.rendered_page = self.index
        self.whole.setChecked(True)
        self.canvas.load_pixmap(QPixmap.fromImage(image), {'width_pt': size[2], 'height_pt': size[3]})
        self.canvas.loading = True
        self._paint()
        if self.focus_after_preview:
            self._focus_candidate()
        if self.index in self.issues or issue:
            self.status.setText(self.issues.get(self.index) or issue)
        elif any(item.box is None and choice is None for item, choice in
                 zip(self.candidates.get(self.index, ()), self.decisions.get(self.index, ()), strict=True)):
            self.status.setText('One or more areas have different page geometry. Redraw or exclude each affected area.')
        elif self.effects:
            self.status.setText('Orange dashes show content outside candidates that may also be removed.')
        else:
            self.status.setText(f'Source page {self.index + 1}')

    def _begin_draw(self, action):
        row = self.region_rules.currentRow() if action == 'edit-rule' else self.items.currentRow()
        if action == 'edit-rule' and self.index != self.rules[row].anchor:
            self.status.setText('Go to the rule’s anchor page before redrawing.')
            self._goto(self.rules[row].anchor)
            return
        self.drawing = action, row
        self.canvas.loading = False
        self.canvas.setCursor(Qt.CursorShape.CrossCursor)
        self.canvas.setFocus()
        self.status.setText('Drag an area on the PDF. Escape cancels drawing.')
        self._refresh_actions()

    def cancel_draw(self):
        self.drawing = None
        self.canvas.loading = True
        self.canvas.anchor = None
        self.canvas.unsetCursor()
        self.whole.setChecked(True)
        self.canvas.update_region()
        self._refresh_actions()

    def invalidate(self):
        if self.drawing is None or self.transforms is None:
            return
        action, row = self.drawing
        x, y, width, height = (item.value() * MM_TO_PT for item in self.region)
        box = fitz.Rect(x, y, x + width, y + height) * self.transforms[0]
        scene = self.canvas.sceneRect()
        box &= fitz.Rect(0, 0, scene.width() * MM_TO_PT, scene.height() * MM_TO_PT) * self.transforms[0]
        self.cancel_draw()
        if box.is_empty or not box.is_valid:
            return
        coords = tuple(box)
        if action in ('new-rule', 'edit-rule'):
            if action == 'new-rule':
                self.rules.append(RegionRule(self.next_rule, self.index, coords, self.repeat.isChecked()))
                self.next_rule += 1
                row = len(self.rules) - 1
            else:
                self.rules[row] = replace(self.rules[row], box=coords)
            self._rules_changed()
            self._refresh_rules(row)
            self.status.setText('Region saved. Draw another area or find candidates.')
        else:
            hits = list(self.candidates.get(self.index, ()))
            if action == 'replace-hit':
                hits[row] = replace(hits[row], box=coords)
            else:
                hits.append(Candidate(coords, (f'Area {self.next_rule}',)))
                self.next_rule += 1
            merged, positions = [], {}
            for hit in hits:
                if hit.box is not None and hit.box in positions:
                    at = positions[hit.box]
                    merged[at] = replace(merged[at], rules=tuple(dict.fromkeys((*merged[at].rules, *hit.rules))))
                else:
                    if hit.box is not None:
                        positions[hit.box] = len(merged)
                    merged.append(hit)
            self.candidates[self.index] = tuple(merged)
            self.decisions[self.index] = [None] * len(merged)
            self.issues.pop(self.index, None)
            for change in self.history:
                change.pop(self.index, None)
            self.history = [change for change in self.history if change]
            self._refresh_pages()
            self._refresh_items()
            self._preview()

    def _remove_rule(self):
        row = self.region_rules.currentRow()
        if row >= 0:
            self.rules.pop(row)
            self._rules_changed()
            self._refresh_rules(min(row, len(self.rules) - 1))

    def _refresh_rules(self, selected):
        self.region_rules.clear()
        for rule in self.rules:
            scope = 'repeat on matching pages' if rule.repeat else 'this page only'
            self.region_rules.addItem(f'Region {rule.number} · Page {rule.anchor + 1} · {scope}')
        self.region_rules.setCurrentRow(selected)

    def _rule_selection_changed(self, row):
        if row >= 0 and self.scanned_pages is None:
            rule = self.rules[row]
            if self.index != rule.anchor:
                self._goto(rule.anchor)
        self._paint()
        self._refresh_actions()

    def _paint(self):
        if self.transforms is None or self.rendered_page != self.index:
            return
        scene = self.canvas.scene()
        for item in scene.items():
            if item.data(0) == 'review':
                scene.removeItem(item)
        for box in self.effects:
            self._outline(box, '#d47900', Qt.PenStyle.DashLine)
        for number, hit in enumerate(self.candidates.get(self.index, ())):
            if hit.box is None:
                continue
            decision = self.decisions[self.index][number]
            colour = '#287fda' if decision is None else '#21894b' if decision else '#696c74'
            style = Qt.PenStyle.DotLine if decision is False else Qt.PenStyle.SolidLine
            self._outline(hit.box, colour, style, number)
        if self.scanned_pages is None:
            for rule in self.rules:
                if rule.anchor == self.index:
                    self._outline(rule.box, '#287fda', Qt.PenStyle.SolidLine)

    def _outline(self, box, colour, style, number=None):
        rect = self._scene_box(box)
        active = number is not None and number == self.items.currentRow()
        pen = QPen(QColor(colour), 3 if active else 2, style)
        pen.setCosmetic(True)
        item = self.canvas.scene().addRect(rect, pen)
        item.setData(0, 'review')
        item.setData(1, number)
        item.setZValue(4 if active else 2 if number is not None else 1)
        if number is not None:
            label = self.canvas.scene().addSimpleText(str(number + 1))
            label.setBrush(QColor(colour))
            label.setFlag(label.GraphicsItemFlag.ItemIgnoresTransformations)
            label.setPos(rect.topLeft())
            label.setData(0, 'review')
            label.setData(1, number)
            label.setZValue(5)

    def _scene_box(self, box):
        rect = fitz.Rect(box) * self.transforms[1]
        return QRectF(rect.x0 / MM_TO_PT, rect.y0 / MM_TO_PT, rect.width / MM_TO_PT, rect.height / MM_TO_PT)

    def _focus_candidate(self):
        chosen = self.items.currentRow()
        if chosen >= 0 and self.transforms is not None:
            item = self.candidates[self.index][chosen]
            if item.box is not None:
                self.canvas.focus_candidate(self._scene_box(item.box))

    def _candidate_changed(self, row):
        if row >= 0:
            self.focus_after_preview = True
            self._focus_candidate()
        self._paint()
        self._refresh_actions()

    def _page_state(self, index):
        choices = self.decisions[index]
        if index in self.issues or any(item.box is None and choice is None
                                        for item, choice in zip(self.candidates[index], choices, strict=True)):
            return 'attention', 'Needs attention'
        if None in choices:
            return 'pending', f'{len(choices) - choices.count(None)}/{len(choices)} reviewed'
        return ('approved', 'Approved') if any(choices) else ('excluded', 'Excluded')

    def _refresh_pages(self):
        self.rows.clear()
        with QSignalBlocker(self.pages):
            self.pages.clear()
            scope = self.filter.currentData()
            pages = self.no_text if scope == 'no_text' else sorted(self.candidates)
            for index in pages:
                if scope == 'no_text':
                    text = 'No extractable text'
                else:
                    state, text = self._page_state(index)
                    if scope != 'all' and scope != state:
                        continue
                label = self.labels.get(index, '')
                number = f'Page {index + 1}' + (f' ({label})' if label and label != str(index + 1) else '')
                item = QListWidgetItem(f'{number} · {text}')
                item.setData(ROLE, index)
                if index in self.candidates:
                    item.setCheckState(Qt.CheckState.Checked if index in self.checked else Qt.CheckState.Unchecked)
                self.pages.addItem(item)
                self.rows[index] = item
            self._select_page_row()
        self._refresh_actions()

    def _select_page_row(self):
        with QSignalBlocker(self.pages):
            self.pages.setCurrentItem(self.rows.get(self.index))

    def _select_page(self, item, _previous):
        if item is not None:
            self.focus_after_preview = True
            self._goto(item.data(ROLE))

    def _checked_page(self, item):
        index = item.data(ROLE)
        if item.checkState() == Qt.CheckState.Checked:
            self.checked.add(index)
        else:
            self.checked.discard(index)
        self._refresh_actions()

    def _check_visible(self):
        self.checked.update(index for index in self.rows if None in self.decisions.get(index, ()))
        self._refresh_pages()

    def _clear_checks(self):
        self.checked.clear()
        self._refresh_pages()

    def _refresh_items(self):
        previous = self.items.currentRow()
        self.items.clearSelection()
        with QSignalBlocker(self.items):
            self.items.clear()
            for number, (item, decision) in enumerate(zip(self.candidates.get(self.index, ()),
                                                          self.decisions.get(self.index, ()), strict=True), 1):
                state = 'Approved' if decision is True else 'Excluded' if decision is False else 'Pending'
                if item.box is None and decision is None:
                    state = 'Different geometry · redraw or exclude'
                self.items.addItem(f'{number} · {", ".join(item.rules)} · {state}')
            self.items.setCurrentRow(min(max(previous, 0), self.items.count() - 1))

    def _next_pending(self):
        pages = sorted(index for index, choices in self.decisions.items() if None in choices)
        if pages:
            self.focus_after_preview = True
            self._goto(next((page for page in pages if page > self.index), pages[0]))

    def _go_to_issue(self):
        self.tabs.setCurrentIndex(1)
        if self.issues:
            pages = sorted(self.issues)
            self._goto(next((page for page in pages if page > self.index), pages[0]))
        else:
            self._next_pending()

    def _exclude(self):
        row = self.decisions[self.index].copy()
        row[self.items.currentRow()] = False
        self._commit_decisions({self.index: row})

    def _approve(self, page):
        index = self.index
        boxes = self._boxes(index)
        row = self.decisions[index].copy()
        indices = range(len(row)) if page else (self.items.currentRow(),)
        for number in indices:
            if boxes[number] is not None and (not page or row[number] is None):
                row[number] = True
        self._check_approval({index: row}, bulk=False)

    def _bulk_approve(self):
        proposed = {}
        for index in sorted(self.checked):
            row = self.decisions[index]
            if None in row:
                proposed[index] = [True if decision is None else decision for decision in row]
        if not proposed:
            self.status.setText('The checked pages have no pending candidates.')
            return
        self._check_approval(proposed, bulk=True)

    def _check_approval(self, proposed, *, bulk):
        self.proposed = proposed
        jobs = {index: (self._boxes(index), tuple(row)) for index, row in proposed.items()}
        self._start('bulk' if bulk else 'approve', preflight_review, self.source, jobs,
                    progress_argument='progress', cancel_argument='is_cancelled')

    def _apply_preflight(self, findings, *, bulk):
        allowed = {}
        skipped = {}
        for index, choices in self.proposed.items():
            error, caution = findings.get(index, (None, None))
            if error:
                skipped[index] = error
            elif bulk and caution:
                skipped[index] = caution
            else:
                allowed[index] = choices
        if allowed and bulk:
            if not self._confirm_bulk(allowed, skipped):
                return
        self.issues.update(skipped)
        self._commit_decisions(allowed)
        if skipped:
            self.status.setText(next(iter(skipped.values())))

    def _confirm_bulk(self, allowed, skipped):
        dialog = QDialog(self)
        dialog.setWindowTitle('Approve checked pages')
        layout = QVBoxLayout(dialog)
        counts = {index: self.decisions[index].count(None) for index in allowed}
        layout.addWidget(QLabel(f'{sum(counts.values())} new approval(s) on {len(counts)} checked page(s).'))
        details = QPlainTextEdit(readOnly=True)
        lines = [f'Page {index + 1} · {self.labels.get(index) or "No page label"} · {count} new approval(s)'
                 for index, count in counts.items()]
        if skipped:
            lines.extend(['', 'Requires individual review:',
                          *(f'Page {index + 1} · {reason}' for index, reason in skipped.items())])
        details.setPlainText('\n'.join(lines))
        layout.addWidget(details)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText('Approve pages')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(540, 330)
        try:
            return dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            dialog.deleteLater()

    def _commit_decisions(self, changes):
        if changes:
            self.history.append({index: self.decisions[index] for index in changes})
            self.decisions.update(changes)
            for index in changes:
                self.issues.pop(index, None)
                try:
                    approved_rectangles(self._boxes(index), self.decisions[index], index)
                except ValueError as exc:
                    self.issues[index] = str(exc)
        self._review_changed()

    def _undo(self):
        if self.history:
            restored = self.history.pop()
            self.decisions.update(restored)
            for index in restored:
                self.issues.pop(index, None)
                try:
                    approved_rectangles(self._boxes(index), self.decisions[index], index)
                except ValueError as exc:
                    self.issues[index] = str(exc)
            self._review_changed()

    def _review_changed(self):
        self._refresh_pages()
        self._refresh_items()
        self._paint()
        self._refresh_actions()

    def _export(self):
        include_report = self.include_report.isChecked()
        if include_report:
            folder = QFileDialog.getExistingDirectory(self, 'Choose a parent folder for the delivery')
            if not folder:
                return
            name, accepted = QInputDialog.getText(self, 'New delivery folder', 'Folder name', text='Redaction delivery')
            if not accepted:
                return
            name = name.strip()
            if not name or name in {'.', '..'} or not windows_safe_filename_component(name):
                self.status.setText('Choose a valid new folder name.')
                return
            target = Path(folder) / name
        else:
            source = self.source.path
            suggested = source.with_name(f'{source.stem}-redacted.pdf') if source else Path('document-redacted.pdf')
            name, _ = QFileDialog.getSaveFileName(self, 'Save Verified PDF', str(suggested), 'PDF (*.pdf)',
                                                 options=QFileDialog.Option.DontConfirmOverwrite)
            if not name:
                return
            target = Path(name)
            if not target.suffix:
                target = target.with_suffix('.pdf')
        self._start('export', self._publish, self.source, {index: self._boxes(index) for index in self.candidates},
                    {index: tuple(row) for index, row in self.decisions.items()}, target,
                    include_report=include_report, current=self.current, progress_argument='progress',
                    cancel_argument='is_cancelled', batch_argument='published')

    @staticmethod
    def _publish(*args, published, **kwargs):
        # The atomic publication can win a race with the Cancel button.
        target = deliver(*args, **kwargs)
        published(target)
        return target

    def _open_output(self, folder):
        path = self.result_path
        if path is not None:
            if path.is_dir() and not folder:
                path /= 'redacted.pdf'
            elif path.is_file() and folder:
                path = path.parent
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _cancel(self):
        if self.task is not None:
            self.task.cancel()
            self.cancel_task.setEnabled(False)
            self.status.setText('Cancelling…')

    def reject(self):
        if self.drawing is not None:
            self.cancel_draw()
            return
        if self.task is not None:
            self.closing = True
            self._cancel()
            return
        self.preferences.setValue(LAYOUT + '/geometry', self.saveGeometry())
        self.preferences.setValue(LAYOUT + '/splitter', self.splitter.saveState())
        self.source = None
        super().reject()
