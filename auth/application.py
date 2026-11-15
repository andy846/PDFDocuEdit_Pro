"""Startup/login routing and recovery around the existing main window."""
from __future__ import annotations

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, QTimer, pyqtSignal
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QDialog

from core.diagnostics import log_lifecycle
from ui.icons import icon

from . import guard
from .client import AccessClient
from .controller import AuthController
from .store import ApprovalStore
from .ui import AccountDialog, LoginWindow, RecoveryDialog


class PrivateApplication(QObject):
    startupReady = pyqtSignal()

    def __init__(self, app, config, viewer_factory, *, root=None, controller=None, open_paths=None, splash=None):
        super().__init__(app)
        self.app, self.config, self.viewer_factory = app, config, viewer_factory
        self.root = root
        self.open_paths = open_paths or (lambda viewer, paths: viewer.queue_open_files(paths))
        self.update_restart = False
        self.controller = controller or AuthController(AccessClient(config), ApprovalStore(config.project_ref), self)
        self.viewer = None
        self.viewer_account = None
        self.pending_paths = []
        self.ready = root is None
        self.locked = False
        self.recovery = None
        self.closing_for = None
        self.pending_approval = None
        self.exiting = False
        self.splash = splash
        self.startup_pending = False
        self._startup_ready = False
        self._ready_window = None
        self._ready_timer = QTimer(self)
        self._ready_timer.setSingleShot(True)
        self._ready_timer.timeout.connect(self._painted)
        self.login = LoginWindow()
        self.login.installEventFilter(self)
        self.controller.startupFinished.connect(self._startup_finished)
        self.login.signIn.connect(self.controller.sign_in)
        self.login.quitRequested.connect(self.quit)
        self.controller.changed.connect(lambda: self.login.update_state(self.controller))
        self.controller.changed.connect(self._refresh_account_action)
        self.controller.approved.connect(self.admit)
        self.controller.approvalRequested.connect(self.prepare_account)
        self.controller.revoked.connect(self.lock)
        self.controller.idle.connect(self._idle)
        self.app.setQuitOnLastWindowClosed(False)
        self.app.installEventFilter(self)
        guard.runtime_access = False

    def start(self, paths=()):
        self.pending_paths.extend(str(p) for p in paths)
        self.startup_pending = True
        self.controller.start(asynchronous=True)

    def _startup_finished(self):
        if self.exiting:
            return
        self.startup_pending = False
        if self.viewer is None:
            self._present(self.login)

    def _present(self, window):
        """Dismiss startup artwork before making an interactive window visible."""
        self.startup_pending = False
        if self.splash is not None:
            self.splash.finish_startup()
            self.splash = None
        if window is not self.login:
            self.login.hide()
        window.show()

    def _painted(self):
        window, self._ready_window = self._ready_window, None
        if (self.exiting or self._startup_ready or window is None
                or sip.isdeleted(window) or not window.isVisible()):
            return
        self._startup_ready = True
        self.startupReady.emit()

    def managed_ready(self):
        self.ready = True
        if self.viewer and not self.locked:
            self.viewer.setEnabled(True)
            manager = getattr(self.viewer, "document_windows", None)
            if manager:
                manager.set_locked(False)
        self._drain_paths()

    def accept_paths(self, paths):
        self.pending_paths.extend(str(p) for p in paths)
        if self.startup_pending or self.exiting:
            return
        if self.viewer and not self._viewer_accepts_paths():
            log_lifecycle("account.open_waiting_for_close", pending=len(self.pending_paths))
            return
        target = self.viewer if self.viewer and not self.locked else self.login
        if target is self.viewer:
            manager = getattr(self.viewer, "document_windows", None)
            if manager:
                target = manager.active_window()
        target.showNormal() if target.isMinimized() else target.show()
        target.raise_()
        target.activateWindow()
        self._drain_paths()

    def _drain_paths(self):
        if (self.ready and self.viewer and self._viewer_accepts_paths()
                and not self.locked and self.controller.approval and self.pending_paths):
            paths, self.pending_paths = self.pending_paths, []
            self.open_paths(self.viewer, paths)

    def _viewer_accepts_paths(self):
        check = getattr(self.viewer, "can_accept_open_requests", None)
        return check() if check else not getattr(self.viewer, "_window_closed", False)

    def _viewer_close_state_changed(self, state):
        from ui.close_lifecycle import ClosePhase
        if self.viewer is None or self.sender() is not self.viewer._close_lifecycle:
            return
        log_lifecycle("account.close_state", phase=state['phase'], pending=len(self.pending_paths),
                      closed=self.viewer._window_closed)
        if state['phase'] in (ClosePhase.IDLE, ClosePhase.FAILED, ClosePhase.CLOSED):
            # Never observe an accepted close from inside its unsaved modal loop.
            # These states are published after the decision or safe retirement.
            self._schedule_closed_check()

    def _schedule_closed_check(self):
        owner = self.viewer
        QTimer.singleShot(0, lambda: self._closed() if (
            not sip.isdeleted(self) and self.viewer is owner
            and (owner is None or not sip.isdeleted(owner))
        ) else None)

    def prepare_account(self, approval):
        if self.viewer and self.viewer_account != approval.user_id:
            # New account is not allowed to inherit another user's open work.
            self.pending_approval = approval
            self.closing_for = "account-change"
            self._close_viewer()
            return
        self.controller.commit_approval(approval)

    def admit(self, approval):
        if self.exiting:
            return
        guard.runtime_access = True
        self.locked = False
        if self.recovery:
            self.recovery.hide()
            self.recovery.deleteLater()
            self.recovery = None
        if self.viewer is None:
            if self.login.isVisible():
                self.login.status.setText("Opening workspace…")
                self.login.status.repaint()
            self.viewer = self.viewer_factory()
            self.viewer_account = approval.user_id
            self.viewer.installEventFilter(self)
            lifecycle = getattr(self.viewer, "_close_lifecycle", None)
            if lifecycle is not None:
                lifecycle.stateChanged.connect(self._viewer_close_state_changed)
            self.account_action = QAction(icon("lock"), "Account…", self.viewer)
            self.account_action.setObjectName("privateAccountAction")
            self.account_action.triggered.connect(self.account)
            self.viewer.command_bar.add_settings_action(self.account_action)
            update = self.viewer._command_action_map.get("check_updates")
            from updates.target import build_target
            if update and build_target().channel != "private":
                update.setEnabled(False)
                update.setToolTip("Internal private build: public updates are disabled.")
        self._refresh_account_action()
        afp = getattr(getattr(self.viewer, "_mode_controller", None), "afp_host", None)
        if afp:
            afp.set_access(True)
        self.viewer.setEnabled(self.ready)
        manager = getattr(self.viewer, "document_windows", None)
        if manager:
            manager.set_locked(not self.ready)
        self._present(self.viewer)
        self._drain_paths()

    def _refresh_account_action(self):
        if self.viewer is None:
            return
        approval = self.controller.approval
        label = f"Account: {approval.email} · Signed in" if approval else "Account: Sign-in required…"
        # QAction treats '&' as a menu mnemonic, even in an email address.
        self.account_action.setText(label.replace("&", "&&"))
        self.account_action.setToolTip("Account details, verification and sign out.\n" + self.controller.message)

    def account(self):
        dialog = AccountDialog(self.controller, self.logout, self.viewer)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.login.email.setText(self.controller.approval.email if self.controller.approval else "")
            self.login.show()
            self.login.raise_()

    def lock(self, message):
        guard.runtime_access = False
        self.locked = True
        if self.viewer:
            self.viewer.setEnabled(False)
            manager = getattr(self.viewer, "document_windows", None)
            if manager:
                manager.set_locked(True)
            self.viewer._queued_open_paths.clear()
            self.viewer._pending_searches.clear()
            self.viewer._cancel_tasks()
            controller = getattr(self.viewer, "_mode_controller", None)
            afp = getattr(controller, "afp_host", None)
            if afp:
                afp.set_access(False)
            host = getattr(controller, "host", None)
            for project in host.projects if host else []:
                for name in ("timer", "preview_timer"):
                    timer = getattr(project, name, None)
                    if timer:
                        timer.stop()
                for worker in list(getattr(project, "workers", [])):
                    worker.cancel()
            for dialog in getattr(self.viewer, "_pdf_operation_dialogs", []):
                if dialog.worker:
                    dialog.worker.cancel()
            merge = getattr(self.viewer, "_merge_workspace", None)
            if merge and getattr(merge, "worker", None):
                merge.worker.cancel()
            if not self.recovery:
                self.recovery = RecoveryDialog(message)
                self.recovery.relogin.connect(self._relogin)
                self.recovery.exitRequested.connect(self.quit)
                self.recovery.saveRequested.connect(self.save_open_work)
            self.recovery.show()
        else:
            self._present(self.login)

    def _relogin(self):
        if self.recovery:
            self.recovery.hide()
        self.login.show()
        self.login.raise_()

    def save_open_work(self):
        if not self.viewer:
            return
        # The modal recovery screen keeps the underlying workspace inaccessible.
        # Save-only serializers may run in-process after secure approval is gone.
        guard.recovery_saving = True
        manager = getattr(self.viewer, "document_windows", None)
        windows = manager.live_windows() if manager else [self.viewer]
        for window in windows:
            window.setEnabled(True)
        try:
            for window in windows:
                window.save_all_files()
            host = getattr(getattr(self.viewer, "_mode_controller", None), "host", None)
            if host:
                for project in list(host.projects):
                    if not host.confirm_project_close(project):
                        break
        finally:
            guard.recovery_saving = False
            for window in windows:
                window.setEnabled(False)

    def logout(self):
        self.closing_for = "logout"
        self._close_viewer()

    def _close_viewer(self):
        if self.viewer:
            guard.recovery_saving = self.locked
            if self.locked:
                self.viewer.setEnabled(True)
            try:
                self.viewer.close()
            finally:
                guard.recovery_saving = False
                if self.locked and self.viewer and self.viewer.isVisible():
                    self.viewer.setEnabled(False)
                    manager = getattr(self.viewer, "document_windows", None)
                    if manager:
                        manager.set_locked(True)
            # closeEvent may arrange asynchronous worker cleanup; visibility is
            # checked after the event has completed, never inside the event filter.
            self._schedule_closed_check()
        else:
            self._closed()

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Type.Paint
                and watched in (self.login, self.viewer)
                and not self._startup_ready and not self._ready_timer.isActive()
                and not self.startup_pending and not self.exiting):
            self._ready_window = watched
            self._ready_timer.start(0)
        if self.locked and self.viewer and not guard.recovery_saving and event.type() in {
            QEvent.Type.KeyPress, QEvent.Type.KeyRelease, QEvent.Type.Shortcut,
            QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
            QEvent.Type.MouseButtonDblClick, QEvent.Type.Drop,
        }:
            owner = watched
            while owner is not None:
                manager = getattr(self.viewer, "document_windows", None)
                windows = manager.live_windows() if manager else [self.viewer]
                if owner in windows:
                    return True
                owner = owner.parent()
        if (watched is self.viewer and event.type() == QEvent.Type.Close
                and getattr(watched, "_close_lifecycle", None) is None):
            self._schedule_closed_check()
        return super().eventFilter(watched, event)

    def _closed(self):
        if self.viewer is None and self.closing_for is None:
            return
        lifecycle = getattr(self.viewer, "_close_lifecycle", None)
        if self.viewer and lifecycle is not None and not self.viewer._window_closed:
            from ui.close_lifecycle import ClosePhase
            if (lifecycle.handling_close or lifecycle.teardown_started
                    or lifecycle.phase not in (ClosePhase.IDLE, ClosePhase.FAILED)):
                return
            # A canceled preflight may resume requests received during its modal.
            self.closing_for = None
            self.pending_approval = None
            if self.locked and self.recovery:
                self.recovery.show()
            if self.pending_paths:
                self.accept_paths([])
            return
        if self.viewer and lifecycle is None and self.viewer.isVisible():
            # A canceled save prompt must not sign out or restore revoked access.
            controller = getattr(self.viewer, "_mode_controller", None)
            if not getattr(controller, "exit_approved", False):
                self.closing_for = None
                self.pending_approval = None
                if self.locked and self.recovery:
                    self.recovery.show()
            return
        old, self.viewer = self.viewer, None
        if old:
            log_lifecycle("account.viewer_closed", pending=len(self.pending_paths))
            self.update_restart = bool(getattr(old, "_update_restart", False))
            old.removeEventFilter(self)
            old.deleteLater()
        purpose, self.closing_for = self.closing_for, None
        if purpose == "account-change":
            approval, self.pending_approval = self.pending_approval, None
            if approval:
                self.controller.commit_approval(approval)
            return
        if purpose == "logout":
            guard.runtime_access = False
            self.controller.sign_out()
            self.pending_paths.clear()
            self.login.show()
            return
        if (self.pending_paths and not self.update_restart and not self.locked
                and self.controller.approval is not None):
            # An external open during Discard is newer operator intent. Reuse
            # normal admission, but never the retired viewer or its documents.
            log_lifecycle("account.open_after_retirement", pending=len(self.pending_paths))
            self.admit(self.controller.approval)
            return
        self.quit()

    def quit(self):
        if self.viewer:
            self.closing_for = "exit"
            self._close_viewer()
            return
        self.exiting = True
        if self.splash is not None:
            self.splash.close()
            self.splash = None
        self.controller.stop()
        self.login.setEnabled(False)
        self.login.status.setText("Finishing account request…")
        if not self.controller.busy:
            self.app.removeEventFilter(self)
            self._exit_app()

    def _idle(self):
        if self.exiting:
            self.app.removeEventFilter(self)
            self._exit_app()

    def _exit_app(self):
        from updates.runtime import RESTART_EXIT_CODE
        log_lifecycle("account.exit", restart=self.update_restart, pending=len(self.pending_paths))
        self.app.exit(RESTART_EXIT_CODE if self.update_restart else 0)
