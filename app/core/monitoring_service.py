"""Connects idle detection, the scheduler and the tab controller to the Qt event loop.

A single 1-second QTimer drives everything: it samples the idle time, advances
the scheduler (which may request a tab switch) and expires unanswered switch
requests. Because there is exactly one timer and the scheduler owns the only
"next switch" deadline, overlapping switching timers cannot occur.
"""

from __future__ import annotations

import logging
import time
from typing import Callable, Optional

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from app.config.settings_store import AppSettings
from app.core.idle_monitor import IdleTimeSource
from app.core.scheduler import SchedulerSnapshot, SchedulerState, SwitchScheduler
from app.core.tab_controller import SwitchResult, TabController

logger = logging.getLogger(__name__)

TICK_INTERVAL_MS = 1000


class MonitoringService(QObject):
    snapshot_updated = Signal(object)  # SchedulerSnapshot
    state_changed = Signal(object, str)  # SchedulerState, reason
    switch_result = Signal(object)  # SwitchResult
    activity_message = Signal(str)  # human-readable event for the activity feed

    def __init__(
        self,
        idle_source: IdleTimeSource,
        tab_controller: TabController,
        settings: AppSettings,
        clock: Callable[[], float] = time.monotonic,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._idle_source = idle_source
        self._tab_controller = tab_controller
        self._clock = clock
        self._idle_read_failed = False
        self._scheduler = SwitchScheduler(
            settings.idle_threshold_seconds,
            settings.switch_interval_seconds,
            on_switch=self._perform_switch,
            on_state_change=self._on_state_change,
        )
        self._tab_controller.set_browsers(settings.selected_browsers())
        self._tab_controller.set_tab_scope(settings.tab_scope)
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_INTERVAL_MS)
        self._timer.setTimerType(Qt.TimerType.CoarseTimer)
        self._timer.timeout.connect(self.tick)

    @property
    def state(self) -> SchedulerState:
        return self._scheduler.state

    @property
    def tab_controller(self) -> TabController:
        return self._tab_controller

    # ------------------------------------------------------------------ lifecycle
    def activate(self) -> None:
        """Begin sampling idle time (for the live dashboard); does not start monitoring."""
        if not self._timer.isActive():
            self._timer.start()
        self.tick()

    def shutdown(self) -> None:
        self._timer.stop()
        self._scheduler.stop(self._clock())
        logger.info("Monitoring service shut down")

    # ------------------------------------------------------------------ user commands
    def start_monitoring(self) -> None:
        self._scheduler.start(self._clock())
        self.tick()

    def pause_monitoring(self) -> None:
        self._scheduler.pause(self._clock())
        self.tick()

    def stop_monitoring(self) -> None:
        self._scheduler.stop(self._clock())
        self.tick()

    def apply_settings(self, settings: AppSettings) -> None:
        self._scheduler.configure(
            settings.idle_threshold_seconds, settings.switch_interval_seconds, self._clock()
        )
        self._tab_controller.set_browsers(settings.selected_browsers())
        self._tab_controller.set_tab_scope(settings.tab_scope)
        self.tick()

    # ------------------------------------------------------------------ periodic work
    def tick(self) -> None:
        idle_seconds = self._read_idle_seconds()
        snapshot = self._scheduler.tick(self._clock(), idle_seconds)
        for expired in self._tab_controller.expire_pending():
            self.switch_result.emit(expired)
            self.activity_message.emit(expired.describe())
        self.snapshot_updated.emit(snapshot)

    def current_snapshot(self) -> SchedulerSnapshot:
        return self._scheduler.snapshot()

    def handle_browser_message(self, link, message: dict) -> None:
        result: Optional[SwitchResult] = self._tab_controller.handle_message(link, message)
        if result is not None:
            self.switch_result.emit(result)
            self.activity_message.emit(result.describe())

    # ------------------------------------------------------------------ internals
    def _read_idle_seconds(self) -> float:
        try:
            idle = self._idle_source.idle_seconds()
            if self._idle_read_failed:
                logger.info("Idle detection recovered")
                self._idle_read_failed = False
            return idle
        except OSError as error:
            # Treat as "active" so that we never switch on unreliable data.
            if not self._idle_read_failed:
                logger.error("Idle detection failed: %s", error)
                self.activity_message.emit("Idle detection failed - switching suspended")
                self._idle_read_failed = True
            return 0.0

    def _perform_switch(self) -> bool:
        # Re-check idle time right before acting so we never interfere with a
        # user who touched the keyboard/mouse in the last fraction of a second.
        if self._read_idle_seconds() < 1.0:
            logger.info("Switch cancelled: user activity just detected")
            return False
        dispatch = self._tab_controller.switch_next()
        if dispatch.skipped_reason:
            self.activity_message.emit(f"Switch skipped - {dispatch.skipped_reason}")
        for browser in dispatch.failed:
            self.activity_message.emit(f"Could not reach {browser}")
        return dispatch.dispatched

    def _on_state_change(self, old: SchedulerState, new: SchedulerState, reason: str) -> None:
        self.state_changed.emit(new, reason)
        messages = {
            "started": "Monitoring started",
            "resumed": "Monitoring resumed",
            "paused by user": "Monitoring paused",
            "stopped by user": "Monitoring stopped",
            "idle threshold reached": "Idle threshold reached - tab switching active",
            "user activity detected": "User activity detected - switching paused",
            "idle threshold increased": "Idle threshold changed - waiting for idle again",
        }
        self.activity_message.emit(messages.get(reason, f"{new.label} ({reason})"))
