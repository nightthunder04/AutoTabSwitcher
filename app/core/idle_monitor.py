"""System-wide idle detection using the Windows ``GetLastInputInfo`` API.

Only the *timestamp* of the most recent keyboard/mouse input is read. No
keystrokes, key codes or mouse coordinates are ever observed or recorded.
"""

from __future__ import annotations

import ctypes
import sys
from typing import Protocol

TICK_COUNTER_MODULUS = 2**32  # GetTickCount / LASTINPUTINFO.dwTime are 32-bit DWORDs


class IdleTimeSource(Protocol):
    """Anything that can report how long the user has been inactive."""

    def idle_seconds(self) -> float:  # pragma: no cover - protocol definition
        ...


def elapsed_ticks(now_ticks: int, last_input_ticks: int) -> int:
    """Milliseconds between two 32-bit tick counts, correct across the 49.7-day wraparound."""
    return (now_ticks - last_input_ticks) % TICK_COUNTER_MODULUS


class WindowsIdleMonitor:
    """Reports the time since the last keyboard or mouse input in the current session."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("WindowsIdleMonitor requires Windows")
        from ctypes import wintypes

        class LastInputInfo(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

        self._info_type = LastInputInfo
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LastInputInfo)]
        self._user32.GetLastInputInfo.restype = wintypes.BOOL
        self._kernel32.GetTickCount.argtypes = []
        self._kernel32.GetTickCount.restype = wintypes.DWORD

    def last_input_tick(self) -> int:
        info = self._info_type()
        info.cbSize = ctypes.sizeof(self._info_type)
        if not self._user32.GetLastInputInfo(ctypes.byref(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        return int(info.dwTime)

    def idle_milliseconds(self) -> int:
        last_input = self.last_input_tick()
        now = int(self._kernel32.GetTickCount())
        return elapsed_ticks(now, last_input)

    def idle_seconds(self) -> float:
        return self.idle_milliseconds() / 1000.0
