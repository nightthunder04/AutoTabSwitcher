"""End-to-end tests with a real Chrome / Edge, the real extension, the real
native messaging host (launched by the browser itself) and the real bridge.

Run with:  pytest -m browser

These tests register the native messaging host for the current user (exactly
what the app does on first launch) and open browsers with temporary profiles
in headless mode, so your own browser windows and profiles are untouched.
"""

from __future__ import annotations

import sys
import time

import pytest

from app.core.paths import DATA_DIR_ENV_VAR, bridge_runtime_file, extension_dir
from app.core.scheduler import SchedulerState
from app.core.tab_controller import SwitchResult, TabController
from tests.conftest import wait_until

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(sys.platform != "win32", reason="Windows only"),
]

LINK_TIMEOUT = 30.0
RESULT_TIMEOUT = 15.0
BROWSERS = ["chrome", "edge"]


def data_url(title: str) -> str:
    return f"data:text/html,<title>{title}</title><h1>{title}</h1>"


@pytest.fixture
def real_install(monkeypatch):
    """Use the real per-user locations, as the installed app and the browser do."""
    monkeypatch.delenv(DATA_DIR_ENV_VAR, raising=False)
    if bridge_runtime_file().exists():
        pytest.skip("The AutoTabSwitcher app appears to be running; close it first")
    from app.browser.host_registration import NativeHostRegistrar

    registrar = NativeHostRegistrar()
    statuses = registrar.register()
    assert all(status.registered for status in statuses), statuses
    return registrar


@pytest.fixture
def bridge(qt_app, real_install):
    from app.browser.bridge_server import BrowserBridgeServer

    server = BrowserBridgeServer(bridge_runtime_file())
    yield server
    server.stop()


def launch(browser_name: str):
    from tests.integration.cdp_browser import CdpBrowser, find_browser

    if find_browser(browser_name) is None:
        pytest.skip(f"{browser_name} is not installed")
    browser = CdpBrowser(browser_name)
    print(f"\n{browser_name}: {browser.version()}")
    extension_id = browser.load_extension(extension_dir())
    assert extension_id == "cknmhofndjicmjfdpehhljocapahkgkp"
    return browser


class ResultCollector:
    def __init__(self, bridge, controller: TabController) -> None:
        self.results: list[SwitchResult] = []
        self._controller = controller
        bridge.message_received.connect(self._on_message)

    def _on_message(self, link, message) -> None:
        result = self._controller.handle_message(link, message)
        if result is not None:
            self.results.append(result)

    def switch_and_wait(self, qt_app) -> SwitchResult:
        before = len(self.results)
        dispatch = self._controller.switch_next()
        assert dispatch.dispatched, dispatch.skipped_reason
        assert wait_until(qt_app, lambda: len(self.results) > before, RESULT_TIMEOUT), "no switch_result"
        return self.results[-1]


def ordered_tabs(state: list[dict]) -> list[int]:
    return [tab["id"] for window in sorted(state, key=lambda w: w["id"]) for tab in sorted(window["tabs"], key=lambda t: t["index"])]


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_switches_tabs_sequentially_and_wraps_to_first(qt_app, bridge, browser_name):
    assert bridge.start()
    browser = launch(browser_name)
    try:
        for number in range(1, 4):
            browser.open_tab(data_url(f"Tab {number}"))
        assert wait_until(qt_app, lambda: browser_name in bridge.connected_browsers(), LINK_TIMEOUT)

        controller = TabController(bridge, browsers=[browser_name], tab_scope="current_window")
        collector = ResultCollector(bridge, controller)
        state = browser.window_state()
        assert len(state) == 1
        order = ordered_tabs(state)
        assert len(order) == 4
        position = order.index(browser.active_tab_ids()[0])

        for _ in range(len(order) + 1):  # one full cycle plus one: proves the wrap-around
            result = collector.switch_and_wait(qt_app)
            position = (position + 1) % len(order)
            assert result.ok and result.switched
            assert (result.tab_position, result.tab_count) == (position + 1, len(order))
            assert browser.active_tab_ids() == [order[position]], "browser's real active tab"
        assert len(browser.window_state()[0]["tabs"]) == 4, "no tabs may be opened or closed"
    finally:
        browser.close()


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_rotates_across_multiple_windows(qt_app, bridge, browser_name):
    assert bridge.start()
    browser = launch(browser_name)
    try:
        browser.open_tab(data_url("W1 Tab 2"))
        browser.open_tab(data_url("W2 Tab 1"), new_window=True)
        assert wait_until(qt_app, lambda: len(browser.window_state()) == 2, 10)
        second_window = max(w["id"] for w in browser.window_state())
        # add a second tab to the second window through the extension's own API
        browser.evaluate_in_extension(
            f"chrome.tabs.create({{windowId: {second_window}, url: 'about:blank', active: false}}).then(() => 'ok')"
        )
        assert wait_until(qt_app, lambda: browser_name in bridge.connected_browsers(), LINK_TIMEOUT)

        controller = TabController(bridge, browsers=[browser_name], tab_scope="all_windows")
        collector = ResultCollector(bridge, controller)
        order = ordered_tabs(browser.window_state())
        assert len(order) == 4

        visited = []
        for _ in range(len(order) * 2):
            result = collector.switch_and_wait(qt_app)
            assert result.ok and result.switched
            assert result.window_count == 2 and result.tab_count == 4
            target = order[result.tab_position - 1]
            assert target in browser.active_tab_ids()
            visited.append(result.tab_position)
        # consecutive positions, wrapping around after the last tab of the last window
        for previous, current in zip(visited, visited[1:]):
            assert current == previous % len(order) + 1
        assert sorted(set(visited)) == [1, 2, 3, 4]
    finally:
        browser.close()


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_extension_waits_for_app_and_connects_when_it_starts(qt_app, bridge, browser_name):
    browser = launch(browser_name)  # app (bridge) not running yet
    try:
        time.sleep(3)
        assert not bridge.is_listening
        assert bridge.start()
        assert wait_until(qt_app, lambda: browser_name in bridge.connected_browsers(), LINK_TIMEOUT)
    finally:
        browser.close()


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_browser_closing_unexpectedly_is_handled(qt_app, bridge, browser_name):
    assert bridge.start()
    browser = launch(browser_name)
    try:
        assert wait_until(qt_app, lambda: browser_name in bridge.connected_browsers(), LINK_TIMEOUT)
        browser.kill()
        assert wait_until(qt_app, lambda: bridge.links() == [], 20), "host must exit when the browser dies"
        dispatch = TabController(bridge, browsers=[browser_name]).switch_next()
        assert not dispatch.dispatched and "not connected" in dispatch.skipped_reason
    finally:
        browser.close()


def test_full_workflow_idle_switching_and_input_pause_with_real_chrome(qt_app, bridge):
    """Real idle detection -> scheduler -> bridge -> host -> extension -> real tabs,
    then real (injected) mouse input pauses switching."""
    from app.config.settings_store import AppSettings
    from app.core.idle_monitor import WindowsIdleMonitor
    from app.core.monitoring_service import MonitoringService
    from tests.input_injection import simulate_mouse_nudge

    assert bridge.start()
    browser = launch("chrome")
    try:
        for number in range(1, 3):
            browser.open_tab(data_url(f"Tab {number}"))
        assert wait_until(qt_app, lambda: "chrome" in bridge.connected_browsers(), LINK_TIMEOUT)

        settings = AppSettings(idle_threshold_seconds=3, switch_interval_seconds=2, browser_selection="chrome")
        controller = TabController(bridge)
        service = MonitoringService(WindowsIdleMonitor(), controller, settings)
        results: list[SwitchResult] = []
        service.switch_result.connect(results.append)
        bridge.message_received.connect(service.handle_browser_message)
        service.activate()
        service.start_monitoring()

        if not wait_until(qt_app, lambda: len(results) >= 2, 40):
            pytest.skip("Machine is in active use; idle threshold never reached")
        assert service.state is SchedulerState.SWITCHING
        assert all(result.ok and result.switched for result in results)

        simulate_mouse_nudge()
        assert wait_until(qt_app, lambda: service.state is SchedulerState.MONITORING, 3)
        count = len(results)
        wait_until(qt_app, lambda: False, 2.5)  # threshold (3s) not reached again yet
        assert len(results) == count, "switching must pause after user input"
        service.shutdown()
    finally:
        browser.close()
