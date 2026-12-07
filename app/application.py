"""Composition root: builds every component and wires their signals together."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QApplication

from app import __version__
from app.browser.bridge_server import BrowserBridgeServer
from app.browser.host_registration import NativeHostRegistrar
from app.config.settings_store import AppSettings, SettingsStore
from app.core.autostart import AutostartManager
from app.core.idle_monitor import WindowsIdleMonitor
from app.core.monitoring_service import MonitoringService
from app.core.paths import (
    bridge_runtime_file,
    default_settings_file,
    extension_dir,
    user_settings_file,
)
from app.core.tab_controller import BROWSER_DISPLAY_NAMES, TabController
from app.ui.dashboard import DashboardView
from app.ui.main_window import MainWindow, TrayController
from app.ui.settings import SettingsPanel
from app.ui.theme import build_stylesheet, resolve_palette

logger = logging.getLogger(__name__)


class AutoTabSwitcherApp(QObject):
    def __init__(self, qt_app: QApplication) -> None:
        super().__init__()
        self._qt_app = qt_app
        self._store = SettingsStore(user_settings_file(), default_settings_file())
        self._settings = self._store.load()
        self._bridge = BrowserBridgeServer(bridge_runtime_file(), self)
        self._tab_controller = TabController(self._bridge)
        self._service = MonitoringService(
            WindowsIdleMonitor(), self._tab_controller, self._settings, parent=self
        )
        self._registrar = NativeHostRegistrar()
        self._autostart = AutostartManager()
        self._connected_browsers: dict[str, str] = {}
        self._shut_down = False

        self.settings_panel = SettingsPanel()
        self.dashboard = DashboardView(self.settings_panel)
        self.window = MainWindow(self.dashboard)
        self.tray = TrayController(self)
        self._wire_signals()

    # ------------------------------------------------------------------ startup / shutdown
    def start(self, start_minimized: bool = False) -> None:
        logger.info("AutoTabSwitcher %s starting", __version__)
        self._apply_theme()
        self.settings_panel.load(self._settings)
        self.dashboard.update_settings_overview(self._settings)
        self._apply_window_behaviour()

        if self._bridge.start():
            self.dashboard.add_activity("Browser bridge ready - waiting for the extension")
        else:
            self.dashboard.add_activity("Could not start the browser bridge - see the log file")
        self._ensure_host_registration()
        self._sync_autostart(self._settings.start_with_windows, report=False)

        self._service.activate()
        if self._settings.start_monitoring_on_launch:
            self._service.start_monitoring()

        if start_minimized and self.tray.is_visible():
            logger.info("Started minimized to the system tray")
        elif start_minimized:
            self.window.showMinimized()
        else:
            self.window.show()

    def shutdown(self) -> None:
        if self._shut_down:
            return
        self._shut_down = True
        logger.info("Shutting down")
        self._service.shutdown()
        self._bridge.stop()
        self.tray.set_visible(False)

    # ------------------------------------------------------------------ wiring
    def _wire_signals(self) -> None:
        service, dashboard, tray, window = self._service, self.dashboard, self.tray, self.window

        dashboard.start_requested.connect(service.start_monitoring)
        dashboard.pause_requested.connect(service.pause_monitoring)
        dashboard.stop_requested.connect(service.stop_monitoring)
        dashboard.register_host_requested.connect(lambda: self._ensure_host_registration(force=True))
        dashboard.open_extension_folder_requested.connect(self._open_extension_folder)
        dashboard.copy_extension_id_requested.connect(self._copy_extension_id)

        tray.show_requested.connect(window.show_and_raise)
        tray.start_requested.connect(service.start_monitoring)
        tray.pause_requested.connect(service.pause_monitoring)
        tray.stop_requested.connect(service.stop_monitoring)
        tray.quit_requested.connect(window.quit_application)
        window.hidden_to_tray.connect(tray.notify_hidden)
        window.quit_requested.connect(self._quit)

        service.snapshot_updated.connect(dashboard.update_snapshot)
        service.snapshot_updated.connect(tray.update_snapshot)
        service.activity_message.connect(dashboard.add_activity)
        service.switch_result.connect(dashboard.update_last_switch)

        self._bridge.links_changed.connect(self._on_links_changed)
        self._bridge.message_received.connect(service.handle_browser_message)
        self._bridge.link_closed.connect(self._tab_controller.forget_link)

        self.settings_panel.settings_saved.connect(self._save_settings)
        hints = QGuiApplication.styleHints()
        if hints is not None:
            hints.colorSchemeChanged.connect(lambda _scheme: self._apply_theme())
        self._qt_app.aboutToQuit.connect(self.shutdown)

    # ------------------------------------------------------------------ handlers
    def _quit(self) -> None:
        self.shutdown()
        self._qt_app.quit()

    def _on_links_changed(self) -> None:
        current = self._bridge.connected_browsers()
        for browser in current.keys() - self._connected_browsers.keys():
            self.dashboard.add_activity(f"{BROWSER_DISPLAY_NAMES.get(browser, browser)} extension connected")
        for browser in self._connected_browsers.keys() - current.keys():
            self.dashboard.add_activity(f"{BROWSER_DISPLAY_NAMES.get(browser, browser)} disconnected")
        self._connected_browsers = current
        self.dashboard.update_connections(current)

    def _save_settings(self, settings: AppSettings) -> None:
        settings = settings.validated()
        try:
            self._store.save(settings)
        except OSError as error:
            logger.error("Could not save settings: %s", error)
            self.settings_panel.show_feedback(f"Could not save settings: {error}")
            return
        autostart_changed = settings.start_with_windows != self._settings.start_with_windows
        self._settings = settings
        self._service.apply_settings(settings)
        self._apply_theme()
        self._apply_window_behaviour()
        self.dashboard.update_settings_overview(settings)
        self.settings_panel.load(settings)
        feedback = "Settings saved"
        if autostart_changed and not self._sync_autostart(settings.start_with_windows, report=True):
            feedback = "Settings saved, but Windows startup could not be updated (see log)"
        self.settings_panel.show_feedback(feedback)
        self.dashboard.add_activity("Settings saved")

    def _apply_window_behaviour(self) -> None:
        hide_to_tray = self._settings.minimize_to_tray and self.tray.is_supported()
        self.tray.set_visible(hide_to_tray)
        self.window.set_hide_to_tray(hide_to_tray)
        self._qt_app.setQuitOnLastWindowClosed(not hide_to_tray)

    def _apply_theme(self) -> None:
        palette = resolve_palette(self._settings.theme)
        self._qt_app.setStyleSheet(build_stylesheet(palette))
        self.dashboard.set_palette(palette)
        self._refresh_registration_status()

    def _sync_autostart(self, enabled: bool, report: bool) -> bool:
        try:
            if enabled != self._autostart.is_enabled():
                self._autostart.set_enabled(enabled)
                if report:
                    state = "enabled" if enabled else "disabled"
                    self.dashboard.add_activity(f"Start with Windows {state}")
            return True
        except OSError as error:
            logger.error("Could not update Windows startup entry: %s", error)
            return False

    def _ensure_host_registration(self, force: bool = False) -> None:
        try:
            if force or self._registrar.needs_registration():
                self._registrar.register()
                self.dashboard.add_activity("Native messaging host registered for all supported browsers")
        except (OSError, ValueError, KeyError) as error:
            logger.error("Native host registration failed: %s", error)
            self.dashboard.add_activity(f"Native host registration failed: {error}")
        self._refresh_registration_status()

    def _refresh_registration_status(self) -> None:
        try:
            extension_id = self._registrar.extension_id()
            statuses = self._registrar.status()
        except (OSError, ValueError, KeyError) as error:
            logger.error("Could not read registration status: %s", error)
            extension_id, statuses = "", []
        self.dashboard.update_registration(statuses, extension_id)

    def _open_extension_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(extension_dir())))

    def _copy_extension_id(self) -> None:
        try:
            QGuiApplication.clipboard().setText(self._registrar.extension_id())
            self.dashboard.add_activity("Extension ID copied to the clipboard")
        except (OSError, ValueError, KeyError) as error:
            self.dashboard.add_activity(f"Could not read the extension ID: {error}")
