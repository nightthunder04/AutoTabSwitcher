"""Application settings model and JSON persistence.

Defaults ship in ``app/config/settings.json``; the user's preferences are saved
to ``%APPDATA%\\AutoTabSwitcher\\settings.json`` so that they survive upgrades
and work when the application is installed in a read-only folder.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any

from app.core.browsers import SUPPORTED_BROWSERS

logger = logging.getLogger(__name__)

MIN_DURATION_SECONDS = 5
MAX_DURATION_SECONDS = 24 * 60 * 60

ALL_BROWSERS = "all"
# "all" rotates tabs in every browser where the extension is connected.
BROWSER_CHOICES = (ALL_BROWSERS,) + SUPPORTED_BROWSERS
# Values written by older versions, mapped onto current choices.
LEGACY_BROWSER_CHOICES = {"both": ALL_BROWSERS}
TAB_SCOPE_CHOICES = ("all_windows", "current_window")
THEME_CHOICES = ("system", "light", "dark")


def _clamp_duration(value: Any, fallback: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return fallback
    return max(MIN_DURATION_SECONDS, min(MAX_DURATION_SECONDS, number))


def _choice(value: Any, choices: tuple[str, ...], fallback: str) -> str:
    return value if isinstance(value, str) and value in choices else fallback


@dataclass(frozen=True)
class AppSettings:
    """User-configurable preferences."""

    idle_threshold_seconds: int = 1800
    switch_interval_seconds: int = 300
    browser_selection: str = ALL_BROWSERS
    tab_scope: str = "all_windows"
    start_with_windows: bool = False
    minimize_to_tray: bool = True
    start_monitoring_on_launch: bool = False
    theme: str = "system"

    def validated(self) -> "AppSettings":
        """Return a copy with every field coerced into its allowed range."""
        defaults = AppSettings()
        return replace(
            self,
            idle_threshold_seconds=_clamp_duration(
                self.idle_threshold_seconds, defaults.idle_threshold_seconds
            ),
            switch_interval_seconds=_clamp_duration(
                self.switch_interval_seconds, defaults.switch_interval_seconds
            ),
            browser_selection=_choice(
                LEGACY_BROWSER_CHOICES.get(self.browser_selection, self.browser_selection)
                if isinstance(self.browser_selection, str)
                else self.browser_selection,
                BROWSER_CHOICES,
                defaults.browser_selection,
            ),
            tab_scope=_choice(self.tab_scope, TAB_SCOPE_CHOICES, defaults.tab_scope),
            start_with_windows=bool(self.start_with_windows),
            minimize_to_tray=bool(self.minimize_to_tray),
            start_monitoring_on_launch=bool(self.start_monitoring_on_launch),
            theme=_choice(self.theme, THEME_CHOICES, defaults.theme),
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any], base: "AppSettings | None" = None) -> "AppSettings":
        """Build settings from a dict, ignoring unknown keys and keeping ``base`` for missing ones."""
        known = {f.name for f in fields(cls)}
        values = (base or cls()).to_dict()
        values.update({key: value for key, value in data.items() if key in known})
        return cls(**values).validated()

    def selected_browsers(self) -> tuple[str, ...]:
        if self.browser_selection == ALL_BROWSERS:
            return SUPPORTED_BROWSERS
        return (self.browser_selection,)


class SettingsStore:
    """Loads and saves :class:`AppSettings` as JSON."""

    def __init__(self, user_file: Path, defaults_file: Path | None = None) -> None:
        self._user_file = user_file
        self._defaults_file = defaults_file

    @property
    def user_file(self) -> Path:
        return self._user_file

    def load_defaults(self) -> AppSettings:
        if self._defaults_file is None:
            return AppSettings()
        data = self._read_json(self._defaults_file)
        return AppSettings.from_dict(data) if data is not None else AppSettings()

    def load(self) -> AppSettings:
        defaults = self.load_defaults()
        if not self._user_file.exists():
            logger.info("No saved settings at %s; using defaults", self._user_file)
            return defaults
        data = self._read_json(self._user_file)
        if data is None:
            self._quarantine_corrupt_file()
            return defaults
        settings = AppSettings.from_dict(data, base=defaults)
        logger.info("Loaded settings from %s", self._user_file)
        return settings

    def save(self, settings: AppSettings) -> None:
        """Write settings atomically (temp file + replace) so a crash never truncates them."""
        settings = settings.validated()
        self._user_file.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self._user_file.with_suffix(".json.tmp")
        temp_path.write_text(json.dumps(settings.to_dict(), indent=2), encoding="utf-8")
        os.replace(temp_path, self._user_file)
        logger.info("Saved settings to %s", self._user_file)

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any] | None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            logger.warning("Could not read settings file %s: %s", path, error)
            return None
        if not isinstance(data, dict):
            logger.warning("Settings file %s does not contain a JSON object", path)
            return None
        return data

    def _quarantine_corrupt_file(self) -> None:
        backup = self._user_file.with_suffix(".json.corrupt")
        try:
            os.replace(self._user_file, backup)
            logger.warning("Corrupt settings moved to %s; defaults restored", backup)
        except OSError as error:
            logger.warning("Could not move corrupt settings file: %s", error)
