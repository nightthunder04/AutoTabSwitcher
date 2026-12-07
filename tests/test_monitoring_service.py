"""MonitoringService wiring: scheduler + idle source + tab controller on the Qt loop."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass, field
from typing import Optional

import pytest

from app.config.settings_store import AppSettings
from app.core.scheduler import SchedulerState
from app.core.tab_controller import TabController


class ManualIdle:
    def __init__(self) -> None:
        self.value = 0.0
        self.fail = False

    def idle_seconds(self) -> float:
        if self.fail:
            raise OSError("GetLastInputInfo failed")
        return self.value


class ManualClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


@dataclass
class RecordingLink:
    link_id: str = "link-1"
    browser: Optional[str] = "chrome"
    sent: list[dict] = field(default_factory=list)

    def send(self, message: dict) -> bool:
        self.sent.append(message)
        return True


class Provider:
    def __init__(self, *links):
        self.items = list(links)

    def links(self):
        return list(self.items)


def make_service(qt_app, idle, clock, *links, threshold=10, interval=5):
    from app.core.monitoring_service import MonitoringService

    settings = AppSettings(idle_threshold_seconds=threshold, switch_interval_seconds=interval)
    controller = TabController(Provider(*links), clock=clock)
    service = MonitoringService(idle, controller, settings, clock=clock)
    events: list[str] = []
    service.activity_message.connect(events.append)
    service.events = events
    return service


def step(service, idle, clock, seconds):
    for _ in range(seconds):
        clock.now += 1
        idle.value += 1
        service.tick()


def test_switch_commands_reach_browser_after_threshold(qt_app):
    idle, clock, link = ManualIdle(), ManualClock(), RecordingLink()
    service = make_service(qt_app, idle, clock, link)
    service.start_monitoring()
    step(service, idle, clock, 9)
    assert link.sent == []
    step(service, idle, clock, 1)
    assert [m["type"] for m in link.sent] == ["switch_next"]
    step(service, idle, clock, 10)
    assert len(link.sent) == 3
    assert service.state is SchedulerState.SWITCHING
    assert "Idle threshold reached - tab switching active" in service.events


def test_user_activity_pauses_and_requires_threshold_again(qt_app):
    idle, clock, link = ManualIdle(), ManualClock(), RecordingLink()
    service = make_service(qt_app, idle, clock, link)
    service.start_monitoring()
    step(service, idle, clock, 12)
    sent = len(link.sent)
    idle.value = 0  # user moved the mouse
    service.tick()
    assert service.state is SchedulerState.MONITORING
    assert "User activity detected - switching paused" in service.events
    step(service, idle, clock, 9)
    assert len(link.sent) == sent


def test_no_browser_connected_is_reported_not_crashing(qt_app):
    idle, clock = ManualIdle(), ManualClock()
    service = make_service(qt_app, idle, clock)
    service.start_monitoring()
    step(service, idle, clock, 10)
    assert any("Switch skipped" in event for event in service.events)
    assert service.current_snapshot().switches_performed == 0


def test_idle_detection_failure_suspends_switching(qt_app):
    idle, clock, link = ManualIdle(), ManualClock(), RecordingLink()
    service = make_service(qt_app, idle, clock, link)
    service.start_monitoring()
    idle.fail = True
    for _ in range(20):
        clock.now += 1
        service.tick()
    assert link.sent == []
    assert "Idle detection failed - switching suspended" in service.events


def test_apply_settings_changes_browsers_and_scope(qt_app):
    idle, clock, link = ManualIdle(), ManualClock(), RecordingLink()
    service = make_service(qt_app, idle, clock, link)
    service.apply_settings(AppSettings(idle_threshold_seconds=10, switch_interval_seconds=5, tab_scope="current_window"))
    service.start_monitoring()
    step(service, idle, clock, 10)
    assert link.sent[0]["scope"] == "current_window"
    service.apply_settings(AppSettings(idle_threshold_seconds=10, switch_interval_seconds=5, browser_selection="edge"))
    step(service, idle, clock, 5)
    assert len(link.sent) == 1  # chrome no longer selected


def test_shutdown_stops_timer(qt_app):
    idle, clock = ManualIdle(), ManualClock()
    service = make_service(qt_app, idle, clock)
    service.activate()
    assert service._timer.isActive()
    service.shutdown()
    assert not service._timer.isActive()
    assert service.state is SchedulerState.STOPPED


# --------------------------------------------------------------------------- integration
@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "win32", reason="Windows API")
@pytest.mark.parametrize("input_kind", ["mouse", "keyboard"])
def test_real_input_pauses_switching(qt_app, input_kind):
    """Real GetLastInputInfo + real SendInput: switching starts when idle, input pauses it."""
    from app.core.idle_monitor import WindowsIdleMonitor
    from app.core.monitoring_service import MonitoringService
    from tests.input_injection import simulate_key_press, simulate_mouse_nudge

    link = RecordingLink()
    settings = AppSettings(idle_threshold_seconds=2, switch_interval_seconds=1)
    service = MonitoringService(WindowsIdleMonitor(), TabController(Provider(link)), settings)
    service.start_monitoring()

    deadline = time.monotonic() + 30
    while service.state is not SchedulerState.SWITCHING:
        if time.monotonic() > deadline:
            pytest.skip("Machine is in active use; the idle threshold was never reached")
        time.sleep(0.25)
        service.tick()
    assert link.sent, "a switch command should be sent when the threshold is reached"

    (simulate_mouse_nudge if input_kind == "mouse" else simulate_key_press)()
    time.sleep(0.05)
    service.tick()
    assert service.state is SchedulerState.MONITORING
    sent = len(link.sent)
    time.sleep(1.2)
    service.tick()
    assert len(link.sent) == sent, "no switches may happen before the idle threshold elapses again"
    service.shutdown()
