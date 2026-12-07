"""Logging configuration shared by the GUI application and the native host."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.core.paths import ensure_dir, logs_dir

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s (pid %(process)d): %(message)s"
MAX_LOG_BYTES = 1_000_000
LOG_BACKUP_COUNT = 3


def configure_logging(log_file_name: str, *, console: bool, level: int = logging.INFO) -> Path:
    """Configure the root logger with a rotating file handler.

    ``console`` must be False for the native host: its stdout is the native
    messaging channel and must never receive log output.
    """
    log_path = ensure_dir(logs_dir()) / log_file_name
    root = logging.getLogger()
    root.setLevel(level)
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()

    formatter = logging.Formatter(LOG_FORMAT)
    file_handler = RotatingFileHandler(
        log_path, maxBytes=MAX_LOG_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)

    if console and sys.stderr is not None:
        stream_handler = logging.StreamHandler(sys.stderr)
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)
    return log_path
