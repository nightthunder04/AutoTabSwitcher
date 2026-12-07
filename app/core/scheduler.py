"""Idle-driven tab switching state machine.

The scheduler is deliberately free of Qt and of real clocks: callers feed it
the current monotonic time and the current idle duration on every tick. This
keeps a single source of truth for "when is the next switch" (so there can
never be two competing switch timers) and makes every scenario unit-testable
without waiting in real time.
"""

from __future__ import annotations

import enum
import logging
from dataclasses import dataclass
from typing import Callable, Optional

logger = logging.getLogger(__name__)

# Idle time normally grows between two ticks. If it shrinks by more than this,
# the user touched the keyboard or mouse since the previous tick.
ACTIVITY_DETECTION_TOLERANCE_SECONDS = 0.5


class SchedulerState(enum.Enum):
    STOPPED = "stopped"
    PAUSED = "paused"
    MONITORING = "monitoring"  # running, waiting for the idle threshold
    SWITCHING = "switching"  # idle threshold reached, rotating tabs

    @property
    def label(self) -> str:
        return {
            SchedulerState.STOPPED: "Stopped",
            SchedulerState.PAUSED: "Paused",
            SchedulerState.MONITORING: "Monitoring",
            SchedulerState.SWITCHING: "Switching tabs",
        }[self]


@dataclass(frozen=True)
class SchedulerSnapshot:
    state: SchedulerState
    idle_seconds: float
    idle_threshold_seconds: int
    switch_interval_seconds: int
    seconds_until_switching: Optional[float]
    seconds_until_next_switch: Optional[float]
    switches_performed: int

    @property
    def idle_progress(self) -> float:
        """Fraction (0..1) of the idle threshold that has elapsed."""
        if self.idle_threshold_seconds <= 0:
            return 1.0
        return max(0.0, min(1.0, self.idle_seconds / self.idle_threshold_seconds))


StateChangeCallback = Callable[[SchedulerState, SchedulerState, str], None]


class SwitchScheduler:
    """Decides when to switch tabs based on idle time.

    Rules:
    * While monitoring, switching begins as soon as idle time reaches the threshold;
      the first switch happens immediately, then one every ``switch_interval_seconds``.
    * Any user activity while switching immediately returns to monitoring, which
      means switching resumes only after the full idle threshold elapses again.
    * Pause freezes everything; Stop additionally resets the session counters.
    """

    def __init__(
        self,
        idle_threshold_seconds: int,
        switch_interval_seconds: int,
        on_switch: Callable[[], Optional[bool]],
        on_state_change: Optional[StateChangeCallback] = None,
    ) -> None:
        self._validate(idle_threshold_seconds, switch_interval_seconds)
        self._idle_threshold = idle_threshold_seconds
        self._switch_interval = switch_interval_seconds
        self._on_switch = on_switch
        self._on_state_change = on_state_change
        self._state = SchedulerState.STOPPED
        self._next_switch_at: Optional[float] = None
        self._previous_idle: Optional[float] = None
        self._last_idle = 0.0
        self._last_now = 0.0
        self._switches_performed = 0

    # ------------------------------------------------------------------ properties
    @property
    def state(self) -> SchedulerState:
        return self._state

    @property
    def idle_threshold_seconds(self) -> int:
        return self._idle_threshold

    @property
    def switch_interval_seconds(self) -> int:
        return self._switch_interval

    @property
    def switches_performed(self) -> int:
        return self._switches_performed

    # ------------------------------------------------------------------ commands
    def configure(self, idle_threshold_seconds: int, switch_interval_seconds: int, now: float) -> None:
        """Apply new durations without restarting the session."""
        self._validate(idle_threshold_seconds, switch_interval_seconds)
        self._idle_threshold = idle_threshold_seconds
        self._switch_interval = switch_interval_seconds
        if self._state is SchedulerState.SWITCHING:
            if self._last_idle < idle_threshold_seconds:
                self._set_state(SchedulerState.MONITORING, "idle threshold increased")
                self._next_switch_at = None
            elif self._next_switch_at is not None:
                self._next_switch_at = min(self._next_switch_at, now + switch_interval_seconds)
        logger.info(
            "Scheduler configured: idle threshold %ss, switch interval %ss",
            idle_threshold_seconds,
            switch_interval_seconds,
        )

    def start(self, now: float) -> None:
        if self._state in (SchedulerState.MONITORING, SchedulerState.SWITCHING):
            return
        resumed = self._state is SchedulerState.PAUSED
        self._previous_idle = None
        self._next_switch_at = None
        self._last_now = now
        self._set_state(SchedulerState.MONITORING, "resumed" if resumed else "started")

    def pause(self, now: float) -> None:
        if self._state in (SchedulerState.MONITORING, SchedulerState.SWITCHING):
            self._next_switch_at = None
            self._last_now = now
            self._set_state(SchedulerState.PAUSED, "paused by user")

    def stop(self, now: float) -> None:
        if self._state is SchedulerState.STOPPED:
            return
        self._next_switch_at = None
        self._previous_idle = None
        self._switches_performed = 0
        self._last_now = now
        self._set_state(SchedulerState.STOPPED, "stopped by user")

    # ------------------------------------------------------------------ main loop
    def tick(self, now: float, idle_seconds: float) -> SchedulerSnapshot:
        """Advance the state machine. Call regularly (e.g. once per second)."""
        idle_seconds = max(0.0, float(idle_seconds))
        self._last_now = now
        self._last_idle = idle_seconds

        if self._state in (SchedulerState.STOPPED, SchedulerState.PAUSED):
            return self.snapshot()

        activity_detected = (
            self._previous_idle is not None
            and idle_seconds + ACTIVITY_DETECTION_TOLERANCE_SECONDS < self._previous_idle
        )
        self._previous_idle = idle_seconds

        if self._state is SchedulerState.SWITCHING:
            if activity_detected or idle_seconds < self._idle_threshold:
                self._next_switch_at = None
                self._set_state(SchedulerState.MONITORING, "user activity detected")
            elif self._next_switch_at is not None and now >= self._next_switch_at:
                self._perform_switch()
                # Schedule from "now" (not from the missed deadline) so that a
                # suspended PC never triggers a burst of catch-up switches.
                self._next_switch_at = now + self._switch_interval
        elif self._state is SchedulerState.MONITORING and idle_seconds >= self._idle_threshold:
            self._set_state(SchedulerState.SWITCHING, "idle threshold reached")
            self._perform_switch()
            self._next_switch_at = now + self._switch_interval

        return self.snapshot()

    def snapshot(self) -> SchedulerSnapshot:
        until_switching: Optional[float] = None
        until_next: Optional[float] = None
        if self._state is SchedulerState.MONITORING:
            until_switching = max(0.0, self._idle_threshold - self._last_idle)
            until_next = until_switching
        elif self._state is SchedulerState.SWITCHING:
            until_switching = 0.0
            if self._next_switch_at is not None:
                until_next = max(0.0, self._next_switch_at - self._last_now)
        return SchedulerSnapshot(
            state=self._state,
            idle_seconds=self._last_idle,
            idle_threshold_seconds=self._idle_threshold,
            switch_interval_seconds=self._switch_interval,
            seconds_until_switching=until_switching,
            seconds_until_next_switch=until_next,
            switches_performed=self._switches_performed,
        )

    # ------------------------------------------------------------------ helpers
    def _perform_switch(self) -> None:
        """Invoke the switch callback; it may return False to signal 'not performed'."""
        try:
            performed = self._on_switch()
        except Exception:  # a failing browser must never kill the scheduler
            logger.exception("Tab switch callback failed")
            return
        if performed is not False:
            self._switches_performed += 1

    def _set_state(self, new_state: SchedulerState, reason: str) -> None:
        old_state = self._state
        if old_state is new_state:
            return
        self._state = new_state
        logger.info("Scheduler state %s -> %s (%s)", old_state.value, new_state.value, reason)
        if self._on_state_change is not None:
            try:
                self._on_state_change(old_state, new_state, reason)
            except Exception:
                logger.exception("State change callback failed")

    @staticmethod
    def _validate(idle_threshold_seconds: int, switch_interval_seconds: int) -> None:
        if idle_threshold_seconds <= 0 or switch_interval_seconds <= 0:
            raise ValueError("Idle threshold and switch interval must be positive")
