"""Shared fixtures: every test gets an isolated data folder and (when needed) a Qt app."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Callable

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.paths import DATA_DIR_ENV_VAR  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch) -> Path:
    """Point settings/logs/bridge runtime files at a temporary folder."""
    data_dir = tmp_path / "data"
    monkeypatch.setenv(DATA_DIR_ENV_VAR, str(data_dir))
    return data_dir


@pytest.fixture(scope="session")
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([sys.argv[0]])
    yield app


def wait_until(app, condition: Callable[[], bool], timeout: float = 10.0, interval: float = 0.02) -> bool:
    """Spin the Qt event loop until ``condition`` is true or ``timeout`` expires."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(interval)
    app.processEvents()
    return condition()

