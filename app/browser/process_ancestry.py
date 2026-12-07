"""Identify which browser started the native messaging host.

Browsers launch the host as a child process (Chromium browsers go through
``cmd.exe``, and a virtual-environment ``python.exe`` adds one more launcher
level), so we walk up the parent-process chain using a Toolhelp snapshot and
stop at the first executable we recognise. Only process ids and executable
names are read - nothing about the browser's windows, tabs or pages.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
from ctypes import wintypes
from typing import Mapping, Optional

from app.core.browsers import EXECUTABLE_TO_BROWSER

logger = logging.getLogger(__name__)

MAX_ANCESTOR_DEPTH = 8
TH32CS_SNAPPROCESS = 0x00000002
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def process_table() -> dict[int, tuple[int, str]]:
    """Return ``{pid: (parent_pid, executable_name_lowercase)}`` for all processes."""
    if sys.platform != "win32":
        return {}
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
    kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W))
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

    snapshot = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == INVALID_HANDLE_VALUE:
        raise ctypes.WinError(ctypes.get_last_error())
    table: dict[int, tuple[int, str]] = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            table[entry.th32ProcessID] = (entry.th32ParentProcessID, entry.szExeFile.lower())
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return table


def find_browser_ancestor(
    pid: int,
    table: Mapping[int, tuple[int, str]],
    executables: Mapping[str, str] = EXECUTABLE_TO_BROWSER,
    max_depth: int = MAX_ANCESTOR_DEPTH,
) -> Optional[str]:
    """Walk up from ``pid`` and return the first recognised browser id."""
    seen: set[int] = set()
    current = pid
    for _ in range(max_depth):
        entry = table.get(current)
        if entry is None or current in seen:
            return None
        seen.add(current)
        parent_pid, _name = entry
        parent = table.get(parent_pid)
        if parent is None:
            return None
        browser = executables.get(parent[1])
        if browser is not None:
            return browser
        current = parent_pid
    return None


def detect_launching_browser() -> Optional[str]:
    try:
        browser = find_browser_ancestor(os.getpid(), process_table())
    except OSError as error:
        logger.warning("Could not inspect parent processes: %s", error)
        return None
    logger.info("Launching browser detected as %s", browser or "unknown")
    return browser
