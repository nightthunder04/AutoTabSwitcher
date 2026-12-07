"""Scheduler behaviour with a simulated clock (no real waiting).

Covers the required scenarios: inactivity detection, switching after the idle
threshold, the switching interval, pausing on activity, timer reset, pause /
restart, and protection against duplicate or burst switches.
"""

from __future__ import annotations

from typing import Callable, Optional

import pytest

from app.core.scheduler import SchedulerState, SwitchScheduler

THRESHOLD = 1800  # 30 minutes (production default)
INTERVAL = 300  # 5 minutes


class SimulatedSystem:
    """Simulates wall time and the user's last-input time, one-second ticks."""

    def __init__(self, threshold: int = THRESHOLD, interval: int = INTERVAL) -> None:
        self.now = 0.0
        self.last_input = 0.0
        self.switch_times: list[float] = []
        self.transitions: list[tuple[SchedulerState, str]] = []
        self.scheduler = SwitchScheduler(
            threshold,
            interval,
            on_switch=lambda: self.switch_times.append(self.now),
            on_state_change=lambda old, new, reason: self.transitions.append((new, reason)),
        )

    @property
    def idle(self) -> float:
        return self.now - self.last_input

    def user_input(self) -> None:
        self.last_input = self.now

    def advance(self, seconds: int, on_each_second: Optional[Callable[[float], None]] = None):
        snapshot = None
        for _ in range(seconds):
            self.now += 1
            if on_each_second:
                on_each_second(self.now)
            snapshot = self.scheduler.tick(self.now, self.idle)
        return snapshot


@pytest.fixture
def system() -> SimulatedSystem:
    sim = SimulatedSystem()
    sim.scheduler.start(sim.now)
    return sim


def test_starts_stopped_and_never_switches_until_started():
    sim = SimulatedSystem()
    assert sim.scheduler.state is SchedulerState.STOPPED
    sim.advance(THRESHOLD * 2)
    assert sim.switch_times == []


def test_detects_inactivity_and_counts_down(system):
    snapshot = system.advance(600)
    assert snapshot.state is SchedulerState.MONITORING
    assert snapshot.idle_seconds == 600
    assert snapshot.seconds_until_switching == THRESHOLD - 600
    assert snapshot.idle_progress == pytest.approx(600 / THRESHOLD)


def test_switching_starts_exactly_at_idle_threshold(system):
    system.advance(THRESHOLD - 1)
    assert system.switch_times == []
    snapshot = system.advance(1)
    assert snapshot.state is SchedulerState.SWITCHING
    assert system.switch_times == [THRESHOLD]
    assert snapshot.seconds_until_next_switch == INTERVAL


def test_tabs_switch_every_interval_while_idle(system):
    system.advance(THRESHOLD + 3 * INTERVAL)
    assert system.switch_times == [THRESHOLD + i * INTERVAL for i in range(4)]
    assert system.scheduler.switches_performed == 4


def test_activity_pauses_switching_immediately(system):
    system.advance(THRESHOLD + 10)
    assert system.scheduler.state is SchedulerState.SWITCHING
    system.user_input()
    snapshot = system.advance(1)
    assert snapshot.state is SchedulerState.MONITORING
    assert (SchedulerState.MONITORING, "user activity detected") in system.transitions
    switches_before = len(system.switch_times)
    system.advance(INTERVAL * 2)  # still below the threshold again
    assert len(system.switch_times) == switches_before


def test_brief_activity_between_ticks_is_detected_even_when_still_above_threshold():
    # Short threshold: input happened, then the user went idle again, all between two ticks.
    sim = SimulatedSystem(threshold=5, interval=60)
    sim.scheduler.start(sim.now)
    sim.advance(10)
    assert sim.scheduler.state is SchedulerState.SWITCHING
    sim.now += 1
    sim.last_input = sim.now - 0.2
    sim.now += 6  # idle 6.2s again, but it dropped from 10s -> activity happened
    snapshot = sim.scheduler.tick(sim.now, sim.idle)
    assert snapshot.state is SchedulerState.MONITORING


def test_idle_timer_resets_after_activity_and_full_threshold_is_required_again(system):
    system.advance(THRESHOLD + 5)
    system.user_input()
    system.advance(1)
    first_switch_count = len(system.switch_times)
    system.advance(THRESHOLD - 2)  # idle is THRESHOLD-1 now
    assert len(system.switch_times) == first_switch_count
    system.advance(1)
    assert len(system.switch_times) == first_switch_count + 1
    assert system.scheduler.state is SchedulerState.SWITCHING


def test_activity_while_monitoring_restarts_countdown(system):
    system.advance(1000)
    system.user_input()
    snapshot = system.advance(1)
    assert snapshot.state is SchedulerState.MONITORING
    assert snapshot.seconds_until_switching == THRESHOLD - 1


def test_pause_freezes_switching_and_resume_continues(system):
    system.advance(THRESHOLD + 1)
    switches = len(system.switch_times)
    system.scheduler.pause(system.now)
    assert system.scheduler.state is SchedulerState.PAUSED
    system.advance(INTERVAL * 5)
    assert len(system.switch_times) == switches
    system.scheduler.start(system.now)
    assert system.scheduler.state is SchedulerState.MONITORING
    system.advance(1)  # still idle beyond the threshold -> switching resumes
    assert system.scheduler.state is SchedulerState.SWITCHING
    assert len(system.switch_times) == switches + 1
    assert (SchedulerState.MONITORING, "resumed") in system.transitions


def test_stop_resets_session_and_restart_works(system):
    system.advance(THRESHOLD + INTERVAL)
    assert system.scheduler.switches_performed == 2
    system.scheduler.stop(system.now)
    assert system.scheduler.state is SchedulerState.STOPPED
    assert system.scheduler.switches_performed == 0
    system.user_input()
    system.scheduler.start(system.now)
    system.advance(THRESHOLD)
    assert system.scheduler.switches_performed == 1


def test_repeated_start_and_ticks_never_create_duplicate_switches(system):
    system.advance(THRESHOLD)
    for _ in range(5):
        system.scheduler.start(system.now)
        system.scheduler.tick(system.now, system.idle)
    assert system.switch_times == [THRESHOLD]


def test_no_burst_of_switches_after_sleep_or_hibernation(system):
    system.advance(THRESHOLD)
    system.now += INTERVAL * 20  # PC slept; one tick much later
    system.scheduler.tick(system.now, system.idle)
    assert len(system.switch_times) == 2
    system.advance(INTERVAL - 1)
    assert len(system.switch_times) == 2
    system.advance(1)
    assert len(system.switch_times) == 3


def test_failing_switch_callback_does_not_break_scheduler():
    calls = []

    def broken_switch():
        calls.append(1)
        raise RuntimeError("browser exploded")

    scheduler = SwitchScheduler(10, 5, on_switch=broken_switch)
    scheduler.start(0)
    for second in range(1, 21):
        scheduler.tick(second, second)
    assert len(calls) == 3  # at 10, 15 and 20 seconds
    assert scheduler.switches_performed == 0
    assert scheduler.state is SchedulerState.SWITCHING


def test_switch_not_counted_when_callback_reports_not_performed():
    scheduler = SwitchScheduler(10, 5, on_switch=lambda: False)
    scheduler.start(0)
    scheduler.tick(10, 10)
    assert scheduler.switches_performed == 0


def test_raising_threshold_while_switching_returns_to_monitoring(system):
    system.advance(THRESHOLD + 1)
    system.scheduler.configure(THRESHOLD * 2, INTERVAL, system.now)
    assert system.scheduler.state is SchedulerState.MONITORING
    snapshot = system.advance(1)
    assert snapshot.seconds_until_switching == pytest.approx(THRESHOLD * 2 - (THRESHOLD + 2))


def test_shorter_interval_takes_effect_without_waiting_for_old_deadline(system):
    system.advance(THRESHOLD)
    system.scheduler.configure(THRESHOLD, 60, system.now)
    system.advance(60)
    assert len(system.switch_times) == 2


@pytest.mark.parametrize("threshold, interval", [(0, 10), (10, 0), (-1, 5)])
def test_rejects_non_positive_durations(threshold, interval):
    with pytest.raises(ValueError):
        SwitchScheduler(threshold, interval, on_switch=lambda: None)
