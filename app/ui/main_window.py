"""Top-level window and system tray integration."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QIcon
from PySide6.QtWidgets import QMainWindow, QMenu, QScrollArea, QSystemTrayIcon, QWidget

from app.core.scheduler import SchedulerSnapshot, SchedulerState
from app.ui.formatting import format_clock
from app.ui.icons import create_app_icon

TRAY_BADGES = {
    SchedulerState.STOPPED: None,
    SchedulerState.PAUSED: "#F59E0B",
    SchedulerState.MONITORING: "#60A5FA",
    SchedulerState.SWITCHING: "#22C55E",
}


class MainWindow(QMainWindow):
    """Hosts the dashboard; hides to the tray instead of closing when enabled."""

    quit_requested = Signal()
    hidden_to_tray = Signal()

    def __init__(self, content: QWidget, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("AutoTabSwitcher")
        self.setWindowIcon(create_app_icon())
        self.setMinimumSize(560, 600)
        self.resize(1180, 860)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        self.setCentralWidget(scroll)
        self._hide_to_tray = False
        self._quitting = False

    def set_hide_to_tray(self, enabled: bool) -> None:
        self._hide_to_tray = enabled

    def show_and_raise(self) -> None:
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def quit_application(self) -> None:
        self._quitting = True
        self.quit_requested.emit()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt naming)
        if self._hide_to_tray and not self._quitting:
            event.ignore()
            self.hide()
            self.hidden_to_tray.emit()
            return
        event.accept()
        self.quit_application()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt naming)
        if (
            event.type() == QEvent.Type.WindowStateChange
            and self.isMinimized()
            and self._hide_to_tray
        ):
            QTimer.singleShot(0, self._hide_after_minimize)
        super().changeEvent(event)

    def _hide_after_minimize(self) -> None:
        self.hide()
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.hidden_to_tray.emit()


class TrayController(QObject):
    show_requested = Signal()
    start_requested = Signal()
    pause_requested = Signal()
    stop_requested = Signal()
    quit_requested = Signal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._icons: dict[SchedulerState, QIcon] = {
            state: create_app_icon(badge) for state, badge in TRAY_BADGES.items()
        }
        self._tray = QSystemTrayIcon(self._icons[SchedulerState.STOPPED], self)
        self._tray.setToolTip("AutoTabSwitcher")
        self._state: Optional[SchedulerState] = None
        self._hint_shown = False

        menu = QMenu()
        self._open_action = QAction("Open dashboard", menu)
        self._start_action = QAction("Start monitoring", menu)
        self._pause_action = QAction("Pause", menu)
        self._stop_action = QAction("Stop", menu)
        self._quit_action = QAction("Quit AutoTabSwitcher", menu)
        menu.addAction(self._open_action)
        menu.addSeparator()
        menu.addAction(self._start_action)
        menu.addAction(self._pause_action)
        menu.addAction(self._stop_action)
        menu.addSeparator()
        menu.addAction(self._quit_action)
        self._menu = menu
        self._tray.setContextMenu(menu)

        self._open_action.triggered.connect(self.show_requested)
        self._start_action.triggered.connect(self.start_requested)
        self._pause_action.triggered.connect(self.pause_requested)
        self._stop_action.triggered.connect(self.stop_requested)
        self._quit_action.triggered.connect(self.quit_requested)
        self._tray.activated.connect(self._on_activated)

    @staticmethod
    def is_supported() -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def set_visible(self, visible: bool) -> None:
        self._tray.setVisible(visible and self.is_supported())

    def is_visible(self) -> bool:
        return self._tray.isVisible()

    def update_snapshot(self, snapshot: SchedulerSnapshot) -> None:
        state = snapshot.state
        if state is not self._state:
            self._state = state
            self._tray.setIcon(self._icons[state])
            running = state in (SchedulerState.MONITORING, SchedulerState.SWITCHING)
            self._start_action.setEnabled(not running)
            self._start_action.setText("Resume" if state is SchedulerState.PAUSED else "Start monitoring")
            self._pause_action.setEnabled(running)
            self._stop_action.setEnabled(state is not SchedulerState.STOPPED)
        tooltip = f"AutoTabSwitcher - {state.label}"
        if state is SchedulerState.MONITORING:
            tooltip += f"\nSwitching starts in {format_clock(snapshot.seconds_until_switching)}"
        elif state is SchedulerState.SWITCHING:
            tooltip += f"\nNext switch in {format_clock(snapshot.seconds_until_next_switch)}"
        self._tray.setToolTip(tooltip)

    def notify_hidden(self) -> None:
        if not self._hint_shown and self._tray.isVisible():
            self._hint_shown = True
            self._tray.showMessage(
                "AutoTabSwitcher is still running",
                "It keeps monitoring from the system tray. Right-click the icon to quit.",
                QSystemTrayIcon.MessageIcon.Information,
                4000,
            )

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_requested.emit()
