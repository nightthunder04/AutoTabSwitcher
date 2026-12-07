"""Main dashboard: status header, live timers, controls, browser connections and activity."""

from __future__ import annotations

from datetime import datetime
from typing import Iterable, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.browser.host_registration import REGISTRATION_TARGET_NAMES, RegistrationStatus
from app.config.settings_store import AppSettings
from app.core.scheduler import SchedulerSnapshot, SchedulerState
from app.core.tab_controller import BROWSER_DISPLAY_NAMES, SUPPORTED_BROWSERS, SwitchResult
from app.ui.formatting import (
    BROWSER_SELECTION_LABELS,
    TAB_SCOPE_LABELS,
    describe_duration,
    format_clock,
)
from app.ui.icons import paint_app_icon
from app.ui.theme import LIGHT, Palette
from app.ui.widgets import Card, ElidedLabel, KeyValueRow, StatCard, StatusPill, divider, make_button

MAX_ACTIVITY_ITEMS = 100
NARROW_STATS_BREAKPOINT = 760
MINIMUM_CONTENT_WIDTH = 500
TWO_COLUMN_BREAKPOINT = 1000

STATE_DESCRIPTIONS = {
    SchedulerState.STOPPED: "Monitoring is stopped. Press Start Monitoring to begin.",
    SchedulerState.PAUSED: "Monitoring is paused. No tabs will be switched until you resume.",
    SchedulerState.MONITORING: "Watching for inactivity. Tabs rotate once the idle threshold is reached.",
    SchedulerState.SWITCHING: "Your PC is idle - rotating browser tabs. Any input pauses switching.",
}


class BrowserStatusRow(QWidget):
    def __init__(self, browser: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(8)
        self._dot = QLabel("●")
        self._dot.setObjectName("Dot")
        name = QLabel(BROWSER_DISPLAY_NAMES[browser])
        name.setObjectName("RowValue")
        self._detail = ElidedLabel("Not connected")
        self._detail.setObjectName("Muted")
        self._detail.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._dot)
        layout.addWidget(name)
        layout.addStretch(1)
        layout.addWidget(self._detail)

    def set_status(self, text: str, color: str) -> None:
        self._detail.setText(text)
        self._dot.setStyleSheet(f"color: {color};")


class DashboardView(QWidget):
    start_requested = Signal()
    pause_requested = Signal()
    stop_requested = Signal()
    register_host_requested = Signal()
    open_extension_folder_requested = Signal()
    copy_extension_id_requested = Signal()

    def __init__(self, settings_panel: QWidget, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("Page")
        self._palette: Palette = LIGHT
        self._state = SchedulerState.STOPPED
        self._connected: dict[str, str] = {}
        self._selected_browsers: tuple[str, ...] = SUPPORTED_BROWSERS

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 28)
        root.setSpacing(18)
        root.addLayout(self._build_header())
        root.addLayout(self._build_stats())

        self._columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._columns.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(18)
        left.addWidget(self._build_controls_card())
        left.addWidget(self._build_browsers_card())
        left.addWidget(self._build_activity_card(), 1)
        right = QVBoxLayout()
        right.setSpacing(18)
        right.addWidget(self._build_overview_card())
        right.addWidget(settings_panel)
        right.addStretch(1)
        self._columns.addLayout(left, 3)
        self._columns.addLayout(right, 2)
        root.addLayout(self._columns, 1)

    # ------------------------------------------------------------------ construction
    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(14)
        logo = QLabel()
        logo.setPixmap(paint_app_icon(48))
        titles = QVBoxLayout()
        titles.setSpacing(0)
        title = QLabel("AutoTabSwitcher")
        title.setObjectName("AppTitle")
        subtitle = QLabel("Rotates your browser tabs while your computer is idle")
        subtitle.setObjectName("AppSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        status_box = QVBoxLayout()
        status_box.setSpacing(4)
        status_caption = QLabel("STATUS")
        status_caption.setObjectName("Caption")
        status_caption.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.status_pill = StatusPill()
        status_box.addWidget(status_caption)
        status_box.addWidget(self.status_pill, 0, Qt.AlignmentFlag.AlignRight)
        header.addWidget(logo)
        header.addLayout(titles)
        header.addStretch(1)
        header.addLayout(status_box)
        return header

    def _build_stats(self) -> QGridLayout:
        self._stats_grid = QGridLayout()
        self._stats_grid.setSpacing(18)
        self.idle_card = StatCard("Current idle time", with_progress=True)
        self.starts_in_card = StatCard("Switching starts in")
        self.next_switch_card = StatCard("Next tab switch")
        self.count_card = StatCard("Tabs switched")
        self._stat_cards = [self.idle_card, self.starts_in_card, self.next_switch_card, self.count_card]
        self._stats_columns = 0
        self._layout_stats(4)
        return self._stats_grid

    def _build_controls_card(self) -> Card:
        card = Card("Controls")
        self.state_description = QLabel(STATE_DESCRIPTIONS[SchedulerState.STOPPED])
        self.state_description.setObjectName("Muted")
        self.state_description.setWordWrap(True)
        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        self.start_button = make_button("▶  Start Monitoring", "primary")
        self.pause_button = make_button("❚❚  Pause")
        self.stop_button = make_button("■  Stop", "danger")
        self.start_button.clicked.connect(self.start_requested)
        self.pause_button.clicked.connect(self.pause_requested)
        self.stop_button.clicked.connect(self.stop_requested)
        for button in (self.start_button, self.pause_button, self.stop_button):
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            buttons.addWidget(button)
        card.body.addWidget(self.state_description)
        card.body.addLayout(buttons)
        self._update_buttons()
        return card

    def _build_browsers_card(self) -> Card:
        card = Card("Browser connections")
        self._browser_rows = {browser: BrowserStatusRow(browser) for browser in SUPPORTED_BROWSERS}
        for row in self._browser_rows.values():
            card.body.addWidget(row)
        self.no_browser_label = QLabel(
            "No browser connected yet. Load the Workspace Assistant extension in Chrome, Edge, "
            "Firefox, Brave, Opera or Vivaldi (see the README)."
        )
        self.no_browser_label.setObjectName("Muted")
        self.no_browser_label.setWordWrap(True)
        card.body.addWidget(self.no_browser_label)
        card.body.addWidget(divider())
        self.host_row = KeyValueRow("Native messaging host")
        self.extension_row = KeyValueRow("Extension ID")
        self.last_switch_row = KeyValueRow("Last switch")
        card.body.addWidget(self.host_row)
        card.body.addWidget(self.extension_row)
        card.body.addWidget(self.last_switch_row)
        actions = QHBoxLayout()
        actions.setSpacing(4)
        self.register_button = make_button(
            "Register native host", "link", "Re-create the native messaging registration for all browsers"
        )
        self.open_extension_button = make_button(
            "Open extension folder",
            "link",
            "Folder to choose in your browser's extensions page > Load unpacked "
            "(Firefox: about:debugging > Load Temporary Add-on > manifest.json)",
        )
        self.copy_id_button = make_button("Copy extension ID", "link")
        self.register_button.clicked.connect(self.register_host_requested)
        self.open_extension_button.clicked.connect(self.open_extension_folder_requested)
        self.copy_id_button.clicked.connect(self.copy_extension_id_requested)
        actions.addWidget(self.register_button)
        actions.addWidget(self.open_extension_button)
        actions.addWidget(self.copy_id_button)
        actions.addStretch(1)
        card.body.addLayout(actions)
        return card

    def _build_overview_card(self) -> Card:
        card = Card("Overview")
        self.threshold_row = KeyValueRow("Idle threshold")
        self.interval_row = KeyValueRow("Switching interval")
        self.browser_row = KeyValueRow("Selected browser")
        self.scope_row = KeyValueRow("Tab rotation")
        for row in (self.threshold_row, self.interval_row, self.browser_row, self.scope_row):
            card.body.addWidget(row)
        return card

    def _build_activity_card(self) -> Card:
        card = Card("Recent activity")
        self.activity_list = QListWidget()
        self.activity_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.activity_list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self.activity_list.setMinimumHeight(150)
        card.body.addWidget(self.activity_list, 1)
        return card

    # ------------------------------------------------------------------ responsive layout
    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt naming)
        # Report the compact layout's minimum width; resizeEvent reflows the
        # cards into fewer columns before they would ever get that narrow.
        hint = super().minimumSizeHint()
        return QSize(min(hint.width(), MINIMUM_CONTENT_WIDTH), hint.height())

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt naming)
        width = event.size().width()
        self._layout_stats(2 if width < NARROW_STATS_BREAKPOINT else 4)
        direction = (
            QBoxLayout.Direction.TopToBottom
            if width < TWO_COLUMN_BREAKPOINT
            else QBoxLayout.Direction.LeftToRight
        )
        if self._columns.direction() != direction:
            self._columns.setDirection(direction)
        super().resizeEvent(event)

    def _layout_stats(self, columns: int) -> None:
        if columns == self._stats_columns:
            return
        self._stats_columns = columns
        for card in self._stat_cards:
            self._stats_grid.removeWidget(card)
        for index, card in enumerate(self._stat_cards):
            self._stats_grid.addWidget(card, index // columns, index % columns)
        for column in range(4):
            self._stats_grid.setColumnStretch(column, 1 if column < columns else 0)

    # ------------------------------------------------------------------ updates
    def set_palette(self, palette: Palette) -> None:
        self._palette = palette
        self.status_pill.set_palette(palette)
        self._render_browsers()

    def update_snapshot(self, snapshot: SchedulerSnapshot) -> None:
        if snapshot.state is not self._state:
            self._state = snapshot.state
            self.state_description.setText(STATE_DESCRIPTIONS[snapshot.state])
            self._update_buttons()
        self.status_pill.set_state(snapshot.state.value, snapshot.state.label)

        threshold_text = describe_duration(snapshot.idle_threshold_seconds)
        self.idle_card.set_value(
            format_clock(snapshot.idle_seconds), "Since the last keyboard or mouse input"
        )
        self.idle_card.set_progress(snapshot.idle_progress)

        state = snapshot.state
        if state is SchedulerState.MONITORING:
            self.starts_in_card.set_value(
                format_clock(snapshot.seconds_until_switching), f"Idle threshold: {threshold_text}"
            )
            self.next_switch_card.set_value(
                format_clock(snapshot.seconds_until_next_switch), "First switch when the threshold is reached"
            )
        elif state is SchedulerState.SWITCHING:
            self.starts_in_card.set_value("Active", "Idle threshold reached")
            self.next_switch_card.set_value(
                format_clock(snapshot.seconds_until_next_switch),
                f"Every {describe_duration(snapshot.switch_interval_seconds)}",
            )
        elif state is SchedulerState.PAUSED:
            self.starts_in_card.set_value("Paused", "Resume to continue monitoring")
            self.next_switch_card.set_value("--:--", "Paused")
        else:
            self.starts_in_card.set_value("--:--", f"Idle threshold: {threshold_text}")
            self.next_switch_card.set_value("--:--", "Start monitoring to begin")
        self.count_card.set_value(str(snapshot.switches_performed), "Switches this session")

    def update_settings_overview(self, settings: AppSettings) -> None:
        self.threshold_row.set_value(describe_duration(settings.idle_threshold_seconds))
        self.interval_row.set_value(describe_duration(settings.switch_interval_seconds))
        self.browser_row.set_value(BROWSER_SELECTION_LABELS[settings.browser_selection])
        self.scope_row.set_value(TAB_SCOPE_LABELS[settings.tab_scope])
        self._selected_browsers = settings.selected_browsers()
        self._render_browsers()

    def update_connections(self, connected: dict[str, str]) -> None:
        self._connected = dict(connected)
        self._render_browsers()

    def update_registration(self, statuses: Iterable[RegistrationStatus], extension_id: str) -> None:
        statuses = list(statuses)
        if statuses and all(status.registered for status in statuses):
            self.host_row.set_value("Registered (all browsers)", self._palette.success)
        else:
            problems = ", ".join(
                f"{REGISTRATION_TARGET_NAMES.get(s.browser, s.browser)}: {s.detail}"
                for s in statuses
                if not s.registered
            )
            self.host_row.set_value(problems or "Unknown", self._palette.warning)
        self.extension_row.set_value(extension_id or "-")

    def update_last_switch(self, result: SwitchResult) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        color = self._palette.text if result.ok else self._palette.danger
        self.last_switch_row.set_value(f"{result.describe()} ({stamp})", color)

    def add_activity(self, message: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        self.activity_list.insertItem(0, QListWidgetItem(f"{stamp}   {message}"))
        while self.activity_list.count() > MAX_ACTIVITY_ITEMS:
            self.activity_list.takeItem(self.activity_list.count() - 1)

    # ------------------------------------------------------------------ helpers
    def _render_browsers(self) -> None:
        p = self._palette
        single_choice = len(self._selected_browsers) == 1
        any_visible = False
        for browser, row in self._browser_rows.items():
            selected = browser in self._selected_browsers
            # Only list browsers that are connected, plus a specifically chosen one.
            visible = browser in self._connected or (selected and single_choice)
            row.setVisible(visible)
            any_visible = any_visible or visible
            if browser in self._connected:
                version = self._connected[browser]
                suffix = "" if selected else " (not selected)"
                row.set_status(f"Connected - extension {version}{suffix}", p.success if selected else p.muted)
            elif selected:
                row.set_status("Not connected", p.danger)
            else:
                row.set_status("Not selected", p.muted)
        self.no_browser_label.setVisible(not any_visible)

    def _update_buttons(self) -> None:
        state = self._state
        running = state in (SchedulerState.MONITORING, SchedulerState.SWITCHING)
        self.start_button.setEnabled(not running)
        self.start_button.setText(
            "▶  Resume" if state is SchedulerState.PAUSED else "▶  Start Monitoring"
        )
        self.pause_button.setEnabled(running)
        self.stop_button.setEnabled(state is not SchedulerState.STOPPED)
