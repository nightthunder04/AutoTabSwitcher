"""Settings card: idle threshold, switching interval, browsers and app behaviour."""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QSpinBox,
    QWidget,
)

from app.config.settings_store import (
    BROWSER_CHOICES,
    MAX_DURATION_SECONDS,
    MIN_DURATION_SECONDS,
    TAB_SCOPE_CHOICES,
    THEME_CHOICES,
    AppSettings,
)
from app.ui.formatting import BROWSER_SELECTION_LABELS, TAB_SCOPE_LABELS, THEME_LABELS
from app.ui.widgets import Card, divider, make_button

UNIT_SECONDS = 1
UNIT_MINUTES = 60


class DurationInput(QWidget):
    """Number + unit (seconds/minutes). Seconds make quick testing possible."""

    changed = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self._amount = QSpinBox()
        self._amount.setRange(1, MAX_DURATION_SECONDS)
        self._amount.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self._amount.setToolTip("Type a value, or use the mouse wheel / arrow keys")
        self._unit = QComboBox()
        self._unit.addItem("minutes", UNIT_MINUTES)
        self._unit.addItem("seconds", UNIT_SECONDS)
        layout.addWidget(self._amount, 1)
        layout.addWidget(self._unit)
        self._amount.valueChanged.connect(self.changed)
        self._unit.currentIndexChanged.connect(self._on_unit_changed)

    def seconds(self) -> int:
        return int(self._amount.value() * int(self._unit.currentData()))

    def set_seconds(self, seconds: int) -> None:
        use_minutes = seconds % 60 == 0
        self._unit.blockSignals(True)
        self._unit.setCurrentIndex(0 if use_minutes else 1)
        self._unit.blockSignals(False)
        self._apply_range()
        self._amount.setValue(seconds // 60 if use_minutes else seconds)

    def _on_unit_changed(self) -> None:
        self._apply_range()
        self.changed.emit()

    def _apply_range(self) -> None:
        unit = int(self._unit.currentData())
        minimum = max(1, -(-MIN_DURATION_SECONDS // unit))
        self._amount.setRange(minimum, MAX_DURATION_SECONDS // unit)


class SettingsPanel(Card):
    settings_saved = Signal(object)  # AppSettings

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__("Settings", parent)
        self._saved = AppSettings()

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(12)
        self.idle_threshold = DurationInput()
        self.switch_interval = DurationInput()
        self.browser_selection = self._combo(BROWSER_CHOICES, BROWSER_SELECTION_LABELS)
        self.tab_scope = self._combo(TAB_SCOPE_CHOICES, TAB_SCOPE_LABELS)
        self.theme = self._combo(THEME_CHOICES, THEME_LABELS)
        form.addRow("Idle threshold", self.idle_threshold)
        form.addRow("Switching interval", self.switch_interval)
        form.addRow("Browser", self.browser_selection)
        form.addRow("Rotate tabs in", self.tab_scope)
        form.addRow("Theme", self.theme)
        self.body.addLayout(form)
        self.body.addWidget(divider())

        self.start_with_windows = QCheckBox("Start automatically with Windows")
        self.minimize_to_tray = QCheckBox("Minimize to system tray")
        self.start_monitoring_on_launch = QCheckBox("Begin monitoring when the app launches")
        for checkbox in (self.start_with_windows, self.minimize_to_tray, self.start_monitoring_on_launch):
            self.body.addWidget(checkbox)

        self.feedback = QLabel(" ")
        self.feedback.setObjectName("Muted")
        self.feedback.setWordWrap(True)
        buttons = QHBoxLayout()
        self.reset_button = make_button("Reset to defaults")
        self.save_button = make_button("Save settings", "primary")
        buttons.addWidget(self.feedback, 1)
        buttons.addWidget(self.reset_button)
        buttons.addWidget(self.save_button)
        self.body.addLayout(buttons)

        self.save_button.clicked.connect(self._save)
        self.reset_button.clicked.connect(self._reset)
        for signal in (
            self.idle_threshold.changed,
            self.switch_interval.changed,
            self.browser_selection.currentIndexChanged,
            self.tab_scope.currentIndexChanged,
            self.theme.currentIndexChanged,
            self.start_with_windows.toggled,
            self.minimize_to_tray.toggled,
            self.start_monitoring_on_launch.toggled,
        ):
            signal.connect(self._update_dirty_state)

    # ------------------------------------------------------------------ public API
    def load(self, settings: AppSettings) -> None:
        """Show ``settings`` as the saved state."""
        self._saved = settings
        self._populate(settings)

    def _populate(self, settings: AppSettings) -> None:
        self.idle_threshold.set_seconds(settings.idle_threshold_seconds)
        self.switch_interval.set_seconds(settings.switch_interval_seconds)
        self._select(self.browser_selection, settings.browser_selection)
        self._select(self.tab_scope, settings.tab_scope)
        self._select(self.theme, settings.theme)
        self.start_with_windows.setChecked(settings.start_with_windows)
        self.minimize_to_tray.setChecked(settings.minimize_to_tray)
        self.start_monitoring_on_launch.setChecked(settings.start_monitoring_on_launch)
        self._update_dirty_state()

    def current_settings(self) -> AppSettings:
        return AppSettings(
            idle_threshold_seconds=self.idle_threshold.seconds(),
            switch_interval_seconds=self.switch_interval.seconds(),
            browser_selection=str(self.browser_selection.currentData()),
            tab_scope=str(self.tab_scope.currentData()),
            start_with_windows=self.start_with_windows.isChecked(),
            minimize_to_tray=self.minimize_to_tray.isChecked(),
            start_monitoring_on_launch=self.start_monitoring_on_launch.isChecked(),
            theme=str(self.theme.currentData()),
        ).validated()

    def show_feedback(self, text: str) -> None:
        self.feedback.setText(text)

    # ------------------------------------------------------------------ internals
    def _save(self) -> None:
        settings = self.current_settings()
        self.settings_saved.emit(settings)

    def _reset(self) -> None:
        defaults = AppSettings()
        self._populate(
            AppSettings(
                **{**defaults.to_dict(), "start_with_windows": self.start_with_windows.isChecked()}
            )
        )
        if self.save_button.isEnabled():
            self.feedback.setText("Defaults restored - press Save to apply")

    def _update_dirty_state(self) -> None:
        dirty = self.current_settings() != self._saved
        self.save_button.setEnabled(dirty)
        if dirty:
            self.feedback.setText("Unsaved changes")
        elif self.feedback.text() == "Unsaved changes":
            self.feedback.setText(" ")

    @staticmethod
    def _combo(values: tuple[str, ...], labels: dict[str, str]) -> QComboBox:
        combo = QComboBox()
        for value in values:
            combo.addItem(labels[value], value)
        return combo

    @staticmethod
    def _select(combo: QComboBox, value: str) -> None:
        index = combo.findData(value)
        combo.setCurrentIndex(max(0, index))
