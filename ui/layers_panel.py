"""Read-only optional-content preview, scoped to one document tab."""
from PyQt6.QtCore import QSignalBlocker, Qt, QThreadPool, QTimer
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QLabel, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from core.pdf_layers import capture_layers, render_layer_snapshot
from core.tasks import FunctionTask


class LayersPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.engine = None
        self.identity = None
        self.page = 0
        self.generation = 0
        self.snapshot = None
        self.actions = []
        self.task = None
        self.image = None
        self.rows = {}
        self.controls = {}
        self.timer = QTimer(self, singleShot=True, interval=70)
        self.timer.timeout.connect(self._start)

        layout = QVBoxLayout(self)
        self.status = QLabel('Layer preview only. Printing uses the PDF defaults.')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.tree = QTreeWidget()
        self.tree.setAccessibleName('PDF layers')
        self.tree.setHeaderLabels(['Layer', 'Default', 'Preview'])
        self.tree.setUniformRowHeights(True)
        self.tree.itemChanged.connect(self._toggle)
        layout.addWidget(self.tree, 1)
        self.reset = QPushButton('Reset to PDF defaults')
        self.reset.setEnabled(False)
        self.reset.clicked.connect(self._reset)
        layout.addWidget(self.reset)
        self.preview = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(90)
        layout.addWidget(self.preview, 2)

    def follow(self, engine, page):
        identity = (engine.document_id, engine.revision)
        if self.engine is not engine or identity != self.identity:
            self.clear()
            self.engine, self.identity = engine, identity
        if self.page != page or self.snapshot is None:
            self.page = page
            self._schedule()

    def clear(self):
        self.generation += 1
        self.timer.stop()
        self.engine = self.identity = self.snapshot = self.image = None
        self.rows.clear()
        self.controls.clear()
        self.actions.clear()
        self.tree.clear()
        self.preview.clear()
        self.reset.setEnabled(False)
        if self.task is not None:
            self.task.cancel()

    def hideEvent(self, event):
        self.clear()
        super().hideEvent(event)

    def _schedule(self):
        self.generation += 1
        self.image = None
        self.preview.clear()
        self.status.setText('Reading layer preview…')
        self.timer.start()

    def _start(self):
        if self.engine is None or not self.isVisible() or self.task is not None:
            return
        generation = self.generation
        engine, identity, snapshot = self.engine, self.identity, self.snapshot
        page, actions = self.page, tuple(self.actions)

        def work():
            result = capture_layers(engine, identity) if snapshot is None else snapshot
            if result is None or not result[0]:
                return result, None, ()
            image, state = render_layer_snapshot(result[2], page, actions)
            return result, image, state

        self.running_generation = generation
        task = self.task = FunctionTask(work)
        task.signals.result.connect(self._received)
        task.signals.error.connect(self._error)
        task.signals.finished.connect(self._finished)
        QThreadPool.globalInstance().start(task)

    def _received(self, value):
        if self.running_generation != self.generation or self.engine is None:
            return
        if self.identity != (self.engine.document_id, self.engine.revision):
            self.follow(self.engine, self.page)
            return
        snapshot, self.image, state = value
        if snapshot is None:
            return
        if self.snapshot is None:
            self.snapshot = snapshot
            controls = {row.xref: row for row in snapshot[1] if row.xref is not None}
            with QSignalBlocker(self.tree):
                for layer in snapshot[0]:
                    initial = 'On' if layer.on else 'Off'
                    item = QTreeWidgetItem(self.tree, [layer.name, initial, initial])
                    item.setToolTip(0, f'{layer.name} (xref {layer.xref})')
                    control = controls.get(layer.xref)
                    if control and not control.locked:
                        item.setData(2, Qt.ItemDataRole.UserRole, control.number)
                        self.rows[control.number] = item
                    else:
                        item.setToolTip(2, 'Locked' if control else 'No PDF layer control')
                    if control:
                        self.controls[control.number] = item
        with QSignalBlocker(self.tree):
            for row in state:
                item = self.controls.get(row.number)
                if item is not None:
                    item.setText(2, 'On' if row.on else 'Off')
                    if row.number in self.rows:
                        item.setCheckState(2, Qt.CheckState.Checked if row.on else Qt.CheckState.Unchecked)
        self.status.setText(f'Page {self.page + 1} · Preview only' if snapshot[0] else 'This PDF has no layers.')
        self.reset.setEnabled(bool(self.actions))
        self._show_image()

    def _toggle(self, item, column):
        number = item.data(2, Qt.ItemDataRole.UserRole)
        if column != 2 or number not in self.rows:
            return
        self.actions.append((number, item.checkState(2) == Qt.CheckState.Checked))
        self._schedule()

    def _reset(self):
        self.actions.clear()
        self._schedule()

    def _error(self, _message):
        if self.running_generation == self.generation:
            self.status.setText('Layer preview is unavailable for this PDF.')

    def _finished(self):
        self.task = None
        if self.running_generation != self.generation and self.engine is not None:
            self.timer.start()

    def _show_image(self):
        if self.image is not None:
            self.preview.setPixmap(QPixmap.fromImage(self.image).scaled(
                self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation,
            ))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._show_image()
