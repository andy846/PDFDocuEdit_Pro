"""AFP entry points shown while no AFP document is open."""

from functools import partial

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QBoxLayout, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from styles.theme import get_color
from styles.tokens import D, S
from ui.icons import icon
from ui.responsive import scroll_container


class AfpWelcome(QWidget):
    _CARD_WIDTH = 640

    def __init__(self, actions, parent=None):
        super().__init__(parent)
        self.setAccessibleName("AFP Studio welcome page")
        self._drag_active = False

        self._zone = QFrame()
        self._zone.setObjectName("emptyDropZone")
        self._zone.setMaximumWidth(self._CARD_WIDTH)
        card = QVBoxLayout(self._zone)
        card.setContentsMargins(S.XL, S.XL, S.XL, S.XL)
        card.setSpacing(S.MD)

        heading = QHBoxLayout()
        heading.setSpacing(S.MD)
        self._badge = QLabel()
        self._badge.setObjectName("emptyIconBadge")
        self._badge.setFixedSize(44, 44)
        self._badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        heading.addWidget(self._badge)
        title = QLabel("AFP Studio")
        title.setObjectName("emptyTitle")
        heading.addWidget(title, 1)
        card.addLayout(heading)

        self._open = self._action_button(actions["open"], primary=True)
        card.addWidget(self._open, 0, Qt.AlignmentFlag.AlignLeft)
        self._hint = QLabel("Or drop AFP files here to open them.")
        self._hint.setObjectName("dropHint")
        self._hint.setWordWrap(True)
        card.addWidget(self._hint)
        open_action = actions["open"]
        open_action.changed.connect(lambda: self._hint.setVisible(open_action.isEnabled()))
        self._hint.setVisible(open_action.isEnabled())
        card.addSpacing(S.SM)

        self._batch_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self._batch_layout.setSpacing(S.SM)
        self._convert = self._action_button(actions["batch_pdf"])
        self._report = self._action_button(actions["batch_report"], hint="Generate an Excel report for a folder of AFP files.")
        for button in (self._convert, self._report):
            self._batch_layout.addWidget(button, 1)
        card.addLayout(self._batch_layout)

        content = QWidget()
        center = QVBoxLayout(content)
        center.setContentsMargins(S.XL, S.XL, S.XL, S.XL)
        center.addStretch()
        row = QHBoxLayout()
        row.setSpacing(0)
        row.addStretch()
        row.addWidget(self._zone, 1)
        row.addStretch()
        center.addLayout(row)
        center.addStretch()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._scroll = scroll_container(content, self)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self._scroll)
        self.refresh_icons()
        self._scroll.viewport().installEventFilter(self)

    def _action_button(self, action, *, primary=False, hint=""):
        button = QPushButton(action.text())
        button.setProperty("primary" if primary else "secondary", True)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        button.clicked.connect(action.trigger)
        sync = partial(self._sync_button, button, action, hint)
        action.changed.connect(sync)
        sync()
        return button

    @staticmethod
    def _sync_button(button, action, hint):
        button.setText(action.text())
        button.setEnabled(action.isEnabled())
        shortcut = action.shortcut().toString()
        button.setToolTip(f"{action.text()} ({shortcut})" if shortcut else hint)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Resize:
            available = min(event.size().width() - 2 * S.XL, self._CARD_WIDTH) - 2 * S.XL
            required = self._convert.sizeHint().width() + self._report.sizeHint().width() + S.SM
            direction = QBoxLayout.Direction.LeftToRight if available >= required else QBoxLayout.Direction.TopToBottom
            if self._batch_layout.direction() != direction:
                self._batch_layout.setDirection(direction)
        return super().eventFilter(watched, event)

    def refresh_icons(self):
        badge_icon = "folder-open" if self._drag_active else "file-text"
        self._badge.setPixmap(icon(badge_icon, 28, get_color("primary")).pixmap(28, 28))
        self._open.setIcon(icon("folder-open", D.ICON_SM, get_color("on_primary")))
        self._convert.setIcon(icon("files", D.ICON_SM))
        self._report.setIcon(icon("table", D.ICON_SM))

    def set_drag_active(self, active):
        if active == self._drag_active:
            return
        self._drag_active = active
        self._zone.setProperty("dragActive", active)
        style = self._zone.style()
        style.unpolish(self._zone)
        style.polish(self._zone)
        self._hint.setText("Release to open AFP files." if active else "Or drop AFP files here to open them.")
        self.refresh_icons()
