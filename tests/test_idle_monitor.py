"""Idle detection: tick arithmetic plus the real Windows GetLastInputInfo API."""

from __future__ import annotations

import sys
import time

import pytest

from app.core.idle_monitor import TICK_COUNTER_MODULUS, WindowsIdleMonitor, elapsed_ticks

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows API")


def test_elapsed_ticks_simple_difference():
    assert elapsed_ticks(10_000, 4_000) == 6_000


def test_elapsed_ticks_handles_49_day_wraparound():
    last_input = TICK_COUNTER_MODULUS - 1_000  # input shortly before the counter wrapped
    now = 2_000  # counter wrapped since then
    assert elapsed_ticks(now, last_input) == 3_000


def test_elapsed_ticks_zero_when_input_is_now():
    assert elapsed_ticks(123, 123) == 0


@windows_only
def test_real_idle_time_is_reported_and_non_negative():
    monitor = WindowsIdleMonitor()
    idle = monitor.idle_seconds()
    assert isinstance(idle, float)
    assert 0 <= idle < TICK_COUNTER_MODULUS / 1000


@windows_only
def test_real_idle_time_grows_without_input():
    monitor = WindowsIdleMonitor()
    first = monitor.idle_milliseconds()
    time.sleep(0.3)
    second = monitor.idle_milliseconds()
    # Either it grew, or a real user touched the machine in between (reset).
    assert second >= first + 200 or second < first


# --------------------------------------------------------------------------- integration
def _wait_for_idle(monitor: WindowsIdleMonitor, seconds: float, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while monitor.idle_seconds() < seconds:
        if time.monotonic() > deadline:
            pytest.skip("Machine is in active use; cannot observe an idle period")
        time.sleep(0.1)


@windows_only
@pytest.mark.integration
def test_mouse_movement_resets_idle_time():
    from tests.input_injection import simulate_mouse_nudge

    monitor = WindowsIdleMonitor()
    _wait_for_idle(monitor, 1.5)
    simulate_mouse_nudge()
    time.sleep(0.05)
    assert monitor.idle_seconds() < 0.5


@windows_only
@pytest.mark.integration
def test_keyboard_input_resets_idle_time():
    from tests.input_injection import simulate_key_press

    monitor = WindowsIdleMonitor()
    _wait_for_idle(monitor, 1.5)
    simulate_key_press()
    time.sleep(0.05)
    assert monitor.idle_seconds() < 0.5
