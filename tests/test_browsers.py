"""Multi-browser support: catalogue, parent-process detection, host/bridge identification."""

from __future__ import annotations

import io
import os
import sys

import pytest

from app.browser.native_host import NativeHost
from app.browser.process_ancestry import find_browser_ancestor, process_table
from app.core.browsers import (
    BROWSER_DISPLAY_NAMES,
    EXECUTABLE_TO_BROWSER,
    SUPPORTED_BROWSERS,
    normalize_browser_id,
)
from app.core.tab_controller import TabController


def test_catalogue_covers_requested_browsers():
    for browser in ("chrome", "edge", "firefox", "brave", "opera", "vivaldi"):
        assert browser in SUPPORTED_BROWSERS
        assert BROWSER_DISPLAY_NAMES[browser]
    assert EXECUTABLE_TO_BROWSER["msedge.exe"] == "edge"
    assert EXECUTABLE_TO_BROWSER["firefox.exe"] == "firefox"
    assert EXECUTABLE_TO_BROWSER["opera.exe"] == "opera"


@pytest.mark.parametrize(
    "reported, expected",
    [("edge", "edge"), ("brave", "brave"), ("netscape", "chromium"), (None, "chromium"), (42, "chromium")],
)
def test_unknown_browser_names_fall_back_to_chromium(reported, expected):
    assert normalize_browser_id(reported) == expected


def test_browser_found_through_launcher_chain():
    # python.exe (base) <- python.exe (venv launcher) <- cmd.exe <- brave.exe
    table = {
        40: (30, "python.exe"),
        30: (20, "python.exe"),
        20: (10, "cmd.exe"),
        10: (1, "brave.exe"),
        1: (0, "explorer.exe"),
    }
    assert find_browser_ancestor(40, table) == "brave"


def test_firefox_launching_host_directly():
    table = {7: (5, "autotabswitcherhost.exe"), 5: (2, "firefox.exe"), 2: (0, "explorer.exe")}
    assert find_browser_ancestor(7, table) == "firefox"


def test_no_browser_ancestor_returns_none():
    table = {9: (8, "python.exe"), 8: (3, "bash.exe"), 3: (0, "explorer.exe")}
    assert find_browser_ancestor(9, table) is None


def test_ancestor_walk_survives_cycles_and_missing_parents():
    assert find_browser_ancestor(1, {1: (2, "a.exe"), 2: (1, "b.exe")}) is None
    assert find_browser_ancestor(5, {5: (999, "a.exe")}) is None
    assert find_browser_ancestor(123, {}) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Toolhelp snapshot is Windows-only")
def test_real_process_table_contains_this_process():
    table = process_table()
    assert os.getpid() in table
    parent_pid, name = table[os.getpid()]
    assert name.endswith(".exe")
    assert parent_pid > 0


def test_host_replaces_extension_guess_with_detected_browser(tmp_path):
    host = NativeHost(io.BytesIO(), io.BytesIO(), tmp_path / "bridge.json", launching_browser="opera")
    host._handle_browser_message({"type": "hello", "browser": "chrome", "extensionVersion": "1.1.0"})
    assert host._extension_hello == {"type": "hello", "browser": "opera", "extensionVersion": "1.1.0"}


def test_host_keeps_extension_guess_when_detection_failed(tmp_path):
    host = NativeHost(io.BytesIO(), io.BytesIO(), tmp_path / "bridge.json", launching_browser=None)
    host._handle_browser_message({"type": "hello", "browser": "firefox", "extensionVersion": "1.1.0"})
    assert host._extension_hello["browser"] == "firefox"


class _Link:
    def __init__(self, link_id, browser):
        self.link_id, self.browser, self.sent = link_id, browser, []

    def send(self, message):
        self.sent.append(message)
        return True


class _Provider:
    def __init__(self, *links):
        self._links = list(links)

    def links(self):
        return list(self._links)


def test_all_browsers_selection_switches_every_connected_browser():
    links = [_Link("1", "firefox"), _Link("2", "brave"), _Link("3", "opera")]
    controller = TabController(_Provider(*links), browsers=SUPPORTED_BROWSERS)
    dispatch = controller.switch_next()
    assert sorted(dispatch.sent_to) == ["brave", "firefox", "opera"]


def test_all_browsers_selection_with_nothing_connected_explains_why():
    controller = TabController(_Provider(), browsers=SUPPORTED_BROWSERS)
    dispatch = controller.switch_next()
    assert not dispatch.dispatched
    assert dispatch.skipped_reason == "no browser with the Workspace Assistant extension is connected"
