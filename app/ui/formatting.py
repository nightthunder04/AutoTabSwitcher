"""Human-friendly text for durations and settings."""

from __future__ import annotations

from typing import Optional


def format_clock(seconds: Optional[float]) -> str:
    """12:05 or 1:02:03 style countdown/elapsed display."""
    if seconds is None:
        return "--:--"
    total = max(0, int(round(seconds)))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def describe_duration(seconds: int) -> str:
    """'30 minutes', '1 hour 15 minutes', '45 seconds'."""
    seconds = int(seconds)
    if seconds % 60:
        if seconds < 60:
            return f"{seconds} second{'s' if seconds != 1 else ''}"
        minutes, secs = divmod(seconds, 60)
        return f"{minutes} min {secs} s"
    minutes = seconds // 60
    hours, minutes = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    return " ".join(parts) or "0 seconds"


BROWSER_SELECTION_LABELS = {
    "all": "All browsers",
    "chrome": "Chrome",
    "edge": "Edge",
    "firefox": "Firefox",
    "brave": "Brave",
    "opera": "Opera",
    "vivaldi": "Vivaldi",
    "chromium": "Other Chromium browser",
}
TAB_SCOPE_LABELS = {"all_windows": "All windows", "current_window": "Current window only"}
THEME_LABELS = {"system": "Match Windows", "light": "Light", "dark": "Dark"}
