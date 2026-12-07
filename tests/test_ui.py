"""Smoke tests for the dashboard and settings widgets (offscreen)."""

from __future__ import annotations

from app.config.settings_store import AppSettings
from app.core.scheduler import SchedulerSnapshot, SchedulerState
from app.ui.formatting import describe_duration, format_clock


def test_format_clock():
    assert format_clock(None) == "--:--"
    assert format_clock(65) == "01:05"
    assert format_clock(3725) == "1:02:05"


def test_describe_duration():
    assert describe_duration(1800) == "30 minutes"
    assert describe_duration(300) == "5 minutes"
    assert describe_duration(45) == "45 seconds"
    assert describe_duration(3660) == "1 hour 1 minute"
    assert describe_duration(90) == "1 min 30 s"


def test_settings_panel_round_trip(qt_app):
    from app.ui.settings import SettingsPanel

    panel = SettingsPanel()
    custom = AppSettings(
        idle_threshold_seconds=45,
        switch_interval_seconds=600,
        browser_selection="edge",
        tab_scope="current_window",
        start_with_windows=True,
        minimize_to_tray=False,
        start_monitoring_on_launch=True,
        theme="dark",
    )
    panel.load(custom)
    assert panel.current_settings() == custom
    assert not panel.save_button.isEnabled()

    saved = []
    panel.settings_saved.connect(saved.append)
    panel.idle_threshold.set_seconds(120)
    assert panel.save_button.isEnabled()
    panel.save_button.click()
    assert saved[0].idle_threshold_seconds == 120


def test_dashboard_buttons_follow_state(qt_app):
    from app.ui.dashboard import DashboardView
    from app.ui.settings import SettingsPanel

    view = DashboardView(SettingsPanel())

    def snapshot(state):
        return SchedulerSnapshot(state, 10, 1800, 300, 1790, 1790, 0)

    view.update_snapshot(snapshot(SchedulerState.STOPPED))
    assert view.start_button.isEnabled() and not view.pause_button.isEnabled()
    assert not view.stop_button.isEnabled()

    view.update_snapshot(snapshot(SchedulerState.MONITORING))
    assert not view.start_button.isEnabled() and view.pause_button.isEnabled()
    assert view.starts_in_card._value.text() == "29:50"

    view.update_snapshot(snapshot(SchedulerState.PAUSED))
    assert view.start_button.isEnabled() and "Resume" in view.start_button.text()
    assert view.stop_button.isEnabled()


def test_dashboard_signals(qt_app):
    from app.ui.dashboard import DashboardView
    from app.ui.settings import SettingsPanel

    view = DashboardView(SettingsPanel())
    fired = []
    view.start_requested.connect(lambda: fired.append("start"))
    view.start_button.click()
    assert fired == ["start"]
