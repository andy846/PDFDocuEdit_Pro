"""Review and deliver batch redactions without editing the viewer document."""
from pathlib import Path

import pymupdf as fitz
from PyQt6.QtCore import QRectF, QSignalBlocker, QStringListModel, Qt, QThreadPool, QTimer
from PyQt6.QtGui import QColor, QPen, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from composition.designer.mailpiece_region import RegionView
from composition.template.model import MM_TO_PT
from core.batch_redaction import capture_source, collect_candidates, deliver, preview_page
from core.pdf_engine import parse_page_range
from core.tasks import FunctionTask


class BatchRedactionDialog(QDialog):
    def __init__(self, engine, page, current, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Batch Redaction Review')
        self.resize(1060, 760)
        self.engine, self.current = engine, current
        self.source = self.task = self.drawn = self.transforms = None
        self.candidates = {}
        self.decisions = {}
        self.page_order = ()
        self.effects = []
        self.result_path = None
        self.closing = False
        self.operation = None
        self.region_mode = False

        self.whole = QCheckBox(self)
        self.whole.hide()
        self.whole.setChecked(True)
        self.region = [QDoubleSpinBox(self) for _ in range(4)]
        for control in self.region:
            control.setRange(0, 1000000)
            control.setDecimals(6)
            control.hide()

        root = QVBoxLayout(self)
        form = QFormLayout()
        self.query = QLineEdit()
        form.addRow('Exact text (case-sensitive)', self.query)
        self.range = QLineEdit(placeholderText='All pages, or e.g. 1–5, 8')
        form.addRow('Actual pages', self.range)
        root.addLayout(form)
        toolbar = QHBoxLayout()
        self.scan = self._button('Scan exact text', self._scan_text, toolbar)
        self.draw = self._button('Draw region', self._begin_draw, toolbar)
        self.repeat = self._button('Apply drawn region to pages', self._repeat_region, toolbar)
        self.page = QSpinBox()
        self.page.setAccessibleName('Actual page')
        self.page.setRange(1, engine.page_count)
        self.page.setValue(page + 1)
        self.page.valueChanged.connect(self._page_changed)
        toolbar.addStretch()
        toolbar.addWidget(QLabel('Actual page'))
        toolbar.addWidget(self.page)
        root.addLayout(toolbar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        nav = QVBoxLayout(left)
        nav.addWidget(QLabel('Pages to review'))
        self.pages = QListView()
        self.pages_model = QStringListModel(self.pages)
        self.pages.setModel(self.pages_model)
        self.pages.selectionModel().currentChanged.connect(self._select_page)
        nav.addWidget(self.pages, 1)
        nav.addWidget(QLabel('Candidates on this page'))
        self.items = QListWidget()
        self.items.currentRowChanged.connect(self._candidate_changed)
        nav.addWidget(self.items, 1)
        self.approve = self._button('Approve selected', lambda: self._decide(True, False), nav)
        self.exclude = self._button('Exclude selected', lambda: self._decide(False, False), nav)
        self.approve_page = self._button('Approve page', lambda: self._decide(True, True), nav)
        self.exclude_page = self._button('Exclude page', lambda: self._decide(False, True), nav)
        splitter.addWidget(left)
        self.canvas = RegionView(self)
        self.canvas.setAccessibleName('Read-only redaction review canvas')
        self.canvas.setToolTip('Select Draw region before dragging. Blue outlines show candidates. Orange outlines show affected content beyond the candidate.')
        self.canvas.loading = True
        splitter.addWidget(self.canvas)
        splitter.setSizes([300, 700])
        root.addWidget(splitter, 1)

        self.status = QLabel('Preparing PDF snapshot…', textFormat=Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.hide()
        root.addWidget(self.progress)
        bottom = QHBoxLayout()
        bottom.addStretch()
        self.cancel_task = self._button('Cancel task', self._cancel, bottom)
        self.export = self._button('Deliver verified copy…', self._export, bottom)
        self._button('Close', self.reject, bottom)
        root.addLayout(bottom)
        self.query.textChanged.connect(self._rules_changed)
        self.range.textChanged.connect(self._rules_changed)

        identity = (engine.document_id, engine.revision)
        self._start('snapshot', capture_source, engine, identity, cancel_argument='is_cancelled')

    @staticmethod
    def _button(text, action, layout):
        result = QPushButton(text)
        result.setAutoDefault(False)
        result.clicked.connect(action)
        layout.addWidget(result)
        return result

    @property
    def index(self):
        return self.page.value() - 1

    def _enabled(self):
        active = self.task is None and self.source is not None and self.current() and self.result_path is None
        ready = active and self.transforms is not None
        choices = self.decisions.get(self.index, ())
        present = self.index in self.candidates
        self.scan.setEnabled(active)
        self.query.setEnabled(active)
        self.range.setEnabled(active)
        self.draw.setEnabled(ready)
        self.repeat.setEnabled(active and self.drawn is not None)
        self.page.setEnabled(active)
        self.pages.setEnabled(active)
        self.approve.setEnabled(ready and 0 <= self.items.currentRow() < len(choices))
        self.exclude.setEnabled(self.approve.isEnabled())
        self.approve_page.setEnabled(ready and bool(choices))
        self.exclude_page.setEnabled(ready and present)
        self.export.setEnabled(ready and any(any(row) for row in self.decisions.values())
                               and self.decisions.keys() == self.candidates.keys()
                               and all(all(v is not None for v in row) for row in self.decisions.values()))
        self.cancel_task.setVisible(self.task is not None)
        self.progress.setVisible(self.task is not None)

    def _start(self, operation, fn, *args, **kwargs):
        self.operation, self.outcome, self.error = operation, None, ''
        self.progress.setRange(0, 0)
        task = self.task = FunctionTask(fn, *args, **kwargs)
        task.signals.result.connect(self._receive)
        task.signals.error.connect(self._error)
        task.signals.progress.connect(self._progress)
        task.signals.cancelled.connect(self._cancelled)
        task.signals.finished.connect(self._finished)
        self._enabled()
        self.cancel_task.setEnabled(True)
        QThreadPool.globalInstance().start(task)

    def _receive(self, value):
        self.outcome = value

    def _error(self, message):
        self.error = message

    def _cancelled(self):
        self.error = 'Task cancelled.'

    def _progress(self, current, total, text):
        self.progress.setRange(0, total)
        self.progress.setValue(current)
        self.status.setText(text)

    def _finished(self):
        self.task = None
        if self.closing:
            self.source = None
            super().reject()
            return
        if self.error and self.result_path is None:
            self.status.setText(self.error)
        elif self.operation == 'snapshot':
            self.source = self.outcome
            QTimer.singleShot(0, self._preview)
        elif self.operation == 'scan':
            self.candidates = self.outcome
            self.decisions.clear()
            self._update_lists()
            if self.page_order:
                self.transforms = None
                with QSignalBlocker(self.page):
                    self.page.setValue(self.page_order[0] + 1)
                QTimer.singleShot(0, self._preview)
            else:
                self._paint_regions()
                self.status.setText('No exact matches in the selected pages.')
        elif self.operation == 'preview':
            self._show_preview(self.outcome)
        elif self.operation == 'export':
            self.source = None
            self.query.clear()
            self.status.setText(f'Verified copy and report saved to {self.result_path}')
        self._enabled()

    def _range(self):
        range_text = self.range.text().strip().replace('–', '-')
        pages = parse_page_range(range_text, self.source.count) if range_text else list(range(self.source.count))
        if not pages:
            raise ValueError('Choose at least one valid actual page.')
        return pages

    def _scan_text(self):
        if not self.query.text():
            self.status.setText('Enter exact text to find.')
            return
        self._scan(text=self.query.text())

    def _repeat_region(self):
        self._scan(region=self.drawn)

    def _scan(self, **rule):
        try:
            pages = self._range()
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.region_mode = 'region' in rule
        self.candidates.clear()
        self.decisions.clear()
        self.effects = []
        self._update_lists()
        self._paint_regions()
        self._start('scan', collect_candidates, self.source, pages, **rule,
                    progress_argument='progress', cancel_argument='is_cancelled')

    def _rules_changed(self, _value):
        if self.candidates and self.result_path is None:
            self.candidates.clear()
            self.decisions.clear()
            self.effects = []
            self._update_lists()
            self._paint_regions()
            self._enabled()

    def _page_changed(self, _page):
        self._update_lists()
        self._preview()

    def _select_page(self, current, _previous):
        if current.isValid() and current.row() < len(self.page_order):
            self.page.setValue(self.page_order[current.row()] + 1)

    def _preview(self):
        if self.task is not None or self.source is None or self.closing:
            return
        self.transforms = None
        self.canvas.loading = True
        self._start('preview', preview_page, self.source, self.index, self.candidates.get(self.index))

    def _show_preview(self, value):
        image, size, to_pdf, to_display, self.effects = value
        self.transforms = fitz.Matrix(*to_pdf), fitz.Matrix(*to_display)
        self.whole.setChecked(True)
        self.canvas.load_pixmap(QPixmap.fromImage(image), {'width_pt': size[2], 'height_pt': size[3]})
        self.canvas.loading = True
        self._update_lists()
        self._paint_regions()
        if self.index in self.candidates and self.candidates[self.index] is None:
            self.status.setText('This page has different geometry. Redraw a region here or exclude the page.')
        elif self.effects:
            self.status.setText('Orange outlines show text or vector content that may also be removed. Review before approving.')
        elif self.candidates:
            self.status.setText('Review each candidate page before delivering the copy.')
        else:
            self.status.setText('Scan for exact text or draw a region on this page.')

    def _begin_draw(self):
        self.canvas.loading = False
        self.status.setText('Drag a region on the page. Hold Ctrl and scroll to zoom.')

    def invalidate(self):
        if self.transforms is None:
            return
        x, y, width, height = (item.value() * MM_TO_PT for item in self.region)
        rect = fitz.Rect(x, y, x + width, y + height) * self.transforms[0]
        # Round-trip conversion from the preview controls can put a page-edge
        # coordinate a fraction outside the page; intersect before recording.
        scene = self.canvas.sceneRect()
        bounds = fitz.Rect(0, 0, scene.width() * MM_TO_PT, scene.height() * MM_TO_PT) * self.transforms[0]
        rect &= bounds
        self.drawn = (self.index, tuple(rect))
        self.whole.setChecked(True)
        self.canvas.loading = True
        if self.region_mode and self.index in self.candidates:
            self.candidates[self.index] = (tuple(rect),)
            self.decisions.pop(self.index, None)
            self._preview()
        else:
            self._rules_changed('')
            self.status.setText('Region ready. Choose Apply drawn region to pages to create candidates.')
            self._paint_regions()
        self._enabled()

    def _paint_regions(self):
        if not self.transforms:
            return
        scene = self.canvas.scene()
        for item in scene.items():
            if item.data(0) == 'redaction-review':
                scene.removeItem(item)
        boxes = self.candidates.get(self.index) or ()
        choices = self.decisions.get(self.index, [None] * len(boxes))
        parts = [(box, '#4a90dc' if decision is None else '#289a64' if decision else '#757d87')
                 for box, decision in zip(boxes, choices, strict=True)]
        if self.drawn and self.drawn[0] == self.index and self.index not in self.candidates:
            parts.append((self.drawn[1], '#4a90dc'))
        for number, (box, colour) in enumerate([*((box, '#de8b26') for box in self.effects), *parts]):
            rect = fitz.Rect(box) * self.transforms[1]
            pen = QPen(QColor(colour), 3 if number - len(self.effects) == self.items.currentRow() else 2)
            pen.setCosmetic(True)
            item = scene.addRect(QRectF(rect.x0 / MM_TO_PT, rect.y0 / MM_TO_PT,
                                        rect.width / MM_TO_PT, rect.height / MM_TO_PT), pen)
            item.setData(0, 'redaction-review')
            item.setZValue(2)

    def _candidate_changed(self, _row):
        self._paint_regions()
        self._enabled()

    def _update_lists(self):
        self.page_order = tuple(sorted(self.candidates))
        rows = []
        for index in self.page_order:
            total = len(self.candidates[index] or ())
            choices = self.decisions.setdefault(index, [None] * total) if total else self.decisions.get(index)
            if self.candidates[index] is None:
                state = 'Excluded' if choices == [] else 'Different geometry'
            else:
                done = sum(value is not None for value in choices)
                state = f'{done}/{total} reviewed'
            rows.append(f'Page {index + 1} · {state}')
        with QSignalBlocker(self.pages.selectionModel()):
            self.pages_model.setStringList(rows)
            if self.index in self.candidates:
                self.pages.setCurrentIndex(self.pages_model.index(self.page_order.index(self.index)))
        choices = self.decisions.get(self.index, ())
        row = max(0, self.items.currentRow())
        with QSignalBlocker(self.items):
            self.items.clear()
            for number, value in enumerate(choices, 1):
                state = 'Pending' if value is None else 'Approved' if value else 'Excluded'
                self.items.addItem(f'Candidate {number} · {state}')
            self.items.setCurrentRow(min(row, len(choices) - 1))

    def _decide(self, approved, whole_page):
        choices = self.decisions.setdefault(self.index, [])
        if whole_page:
            choices[:] = [approved] * len(choices)
        elif 0 <= self.items.currentRow() < len(choices):
            choices[self.items.currentRow()] = approved
        self._update_lists()
        self._paint_regions()
        self._enabled()

    def _export(self):
        folder = QFileDialog.getExistingDirectory(self, 'Choose a parent folder for the delivery')
        if not folder:
            return
        name, accepted = QInputDialog.getText(self, 'New delivery folder', 'Folder name', text='Redaction delivery')
        if not accepted:
            return
        name = name.strip()
        if not name or name in {'.', '..'} or any(char in name for char in '/\\:<>|?*"'):
            self.status.setText('Choose a valid new folder name.')
            return
        def publish(*args, **kwargs):
            self.result_path = deliver(*args, **kwargs)
            return self.result_path
        self._start('export', publish, self.source, dict(self.candidates),
                    {index: tuple(values) for index, values in self.decisions.items()}, Path(folder) / name,
                    current=self.current, progress_argument='progress', cancel_argument='is_cancelled')

    def _cancel(self):
        if self.task is not None:
            self.task.cancel()
            self.cancel_task.setEnabled(False)
            self.status.setText('Cancelling…')

    def reject(self):
        if self.task is not None:
            self.closing = True
            self._cancel()
            return
        self.source = None
        super().reject()
