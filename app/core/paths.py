"""Filesystem locations used by the application and the native messaging host.

This module must stay free of Qt imports: the native host process imports it
and is intentionally kept lightweight (standard library only).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "AutoTabSwitcher"
NATIVE_HOST_NAME = "com.autotabswitcher.host"
HOST_EXECUTABLE_NAME = "AutoTabSwitcherHost.exe"
GUI_EXECUTABLE_NAME = "AutoTabSwitcher.exe"

# Set this environment variable to isolate all runtime data (settings, logs,
# bridge runtime file) in a custom folder - used by the test-suite.
DATA_DIR_ENV_VAR = "AUTOTABSWITCHER_DATA_DIR"


def is_frozen() -> bool:
    """Return True when running from a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False))


def resource_root() -> Path:
    """Folder that contains the bundled read-only resources (the ``app`` package data)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


def install_dir() -> Path:
    """Folder that contains the executables (frozen) or the project root (source)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def _base_data_dir(env_name: str, fallback: Path) -> Path:
    override = os.environ.get(DATA_DIR_ENV_VAR)
    if override:
        return Path(override)
    root = os.environ.get(env_name)
    return Path(root) / APP_NAME if root else fallback / APP_NAME


def user_config_dir() -> Path:
    """Roaming folder for user preferences (``%APPDATA%\\AutoTabSwitcher``)."""
    return _base_data_dir("APPDATA", Path.home() / "AppData" / "Roaming")


def local_data_dir() -> Path:
    """Machine-local folder for logs and runtime files (``%LOCALAPPDATA%\\AutoTabSwitcher``)."""
    return _base_data_dir("LOCALAPPDATA", Path.home() / "AppData" / "Local")


def logs_dir() -> Path:
    return local_data_dir() / "logs"


def user_settings_file() -> Path:
    return user_config_dir() / "settings.json"


def default_settings_file() -> Path:
    """Read-only defaults shipped with the application."""
    return resource_root() / "app" / "config" / "settings.json"


def bridge_runtime_file() -> Path:
    """File in which the running GUI publishes its local bridge port and token."""
    return local_data_dir() / "bridge.json"


def native_host_dir() -> Path:
    """Folder holding the generated native messaging manifest (and dev launcher)."""
    return local_data_dir() / "native_host"


def extension_dir() -> Path:
    """Folder containing the unpacked browser extension."""
    return install_dir() / "browser_extension"


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path
