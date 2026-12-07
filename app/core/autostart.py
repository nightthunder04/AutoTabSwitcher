"""'Start with Windows' support via the per-user Run registry key."""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path
from typing import Optional

from app.core.paths import APP_NAME, install_dir, is_frozen

logger = logging.getLogger(__name__)

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
MINIMIZED_ARGUMENT = "--minimized"


def build_launch_command() -> str:
    """Command line that starts the app minimized (to the tray when enabled)."""
    if is_frozen():
        parts = [sys.executable, MINIMIZED_ARGUMENT]
    else:
        python = Path(sys.executable)
        windowless = python.with_name("pythonw.exe")
        interpreter = windowless if windowless.exists() else python
        parts = [str(interpreter), str(install_dir() / "app" / "main.py"), MINIMIZED_ARGUMENT]
    return subprocess.list2cmdline([str(part) for part in parts])


class AutostartManager:
    def __init__(self, value_name: str = APP_NAME, registry=None) -> None:
        self._value_name = value_name
        if registry is None and sys.platform == "win32":
            import winreg

            registry = winreg
        self._winreg = registry

    def registered_command(self) -> Optional[str]:
        if self._winreg is None:
            return None
        try:
            with self._winreg.OpenKey(self._winreg.HKEY_CURRENT_USER, RUN_KEY_PATH) as key:
                value, _ = self._winreg.QueryValueEx(key, self._value_name)
                return str(value)
        except OSError:
            return None

    def is_enabled(self) -> bool:
        return self.registered_command() == build_launch_command()

    def set_enabled(self, enabled: bool) -> None:
        if self._winreg is None:
            raise OSError("Autostart requires Windows")
        if enabled:
            command = build_launch_command()
            with self._winreg.CreateKey(self._winreg.HKEY_CURRENT_USER, RUN_KEY_PATH) as key:
                self._winreg.SetValueEx(key, self._value_name, 0, self._winreg.REG_SZ, command)
            logger.info("Autostart enabled: %s", command)
        else:
            try:
                with self._winreg.OpenKey(
                    self._winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, self._winreg.KEY_SET_VALUE
                ) as key:
                    self._winreg.DeleteValue(key, self._value_name)
                logger.info("Autostart disabled")
            except FileNotFoundError:
                pass
