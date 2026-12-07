"""Tab controller: browser selection, dispatch, results, timeouts, disconnects."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import pytest

from app.core.tab_controller import TabController


@dataclass
class FakeLink:
    link_id: str
    browser: Optional[str]
    accept: bool = True
    sent: list[dict] = field(default_factory=list)

    def send(self, message: dict) -> bool:
        if self.accept:
            self.sent.append(message)
        return self.accept


class FakeProvider:
    def __init__(self, *links: FakeLink) -> None:
        self.items = list(links)

    def links(self):
        return list(self.items)


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def make_controller(*links, browsers=("chrome", "edge"), scope="all_windows", clock=None):
    return TabController(FakeProvider(*links), browsers=browsers, tab_scope=scope, clock=clock or FakeClock())


def result_message(request_id: str, **extra) -> dict:
    message = {"type": "switch_result", "requestId": request_id, "ok": True, "switched": True}
    message.update(extra)
    return message


def test_switch_skipped_when_no_browser_connected():
    controller = make_controller()
    dispatch = controller.switch_next()
    assert not dispatch.dispatched
    assert "not connected" in dispatch.skipped_reason


def test_switch_sent_to_every_selected_browser():
    chrome, edge = FakeLink("1", "chrome"), FakeLink("2", "edge")
    controller = make_controller(chrome, edge, scope="current_window")
    dispatch = controller.switch_next()
    assert sorted(dispatch.sent_to) == ["chrome", "edge"]
    for link in (chrome, edge):
        assert link.sent == [{"type": "switch_next", "requestId": dispatch.request_id, "scope": "current_window"}]


@pytest.mark.parametrize("selection, expected", [(["chrome"], ["chrome"]), (["edge"], ["edge"])])
def test_switch_respects_browser_selection(selection, expected):
    chrome, edge = FakeLink("1", "chrome"), FakeLink("2", "edge")
    controller = make_controller(chrome, edge, browsers=selection)
    assert controller.switch_next().sent_to == expected


def test_selected_browser_not_connected_is_skipped_even_if_other_is():
    controller = make_controller(FakeLink("1", "edge"), browsers=["chrome"])
    dispatch = controller.switch_next()
    assert not dispatch.dispatched
    assert "Google Chrome" in dispatch.skipped_reason


def test_failed_send_is_reported():
    controller = make_controller(FakeLink("1", "chrome", accept=False))
    dispatch = controller.switch_next()
    assert dispatch.failed == ["chrome"]
    assert controller.pending_count() == 0


def test_result_is_matched_to_request_and_described():
    chrome = FakeLink("1", "chrome")
    controller = make_controller(chrome)
    dispatch = controller.switch_next()
    result = controller.handle_message(
        chrome, result_message(dispatch.request_id, tabPosition=1, tabCount=5, windowCount=2)
    )
    assert result is not None and result.ok
    assert result.tab_position == 1  # wrapped from the last tab back to the first
    assert result.describe() == "Google Chrome: switched to tab 1 of 5 across 2 windows"
    assert controller.pending_count() == 0
    assert controller.last_results()["chrome"] == result


def test_no_tabs_error_is_reported():
    chrome = FakeLink("1", "chrome")
    controller = make_controller(chrome)
    dispatch = controller.switch_next()
    result = controller.handle_message(
        chrome, {"type": "switch_result", "requestId": dispatch.request_id, "ok": False, "error": "no_tabs"}
    )
    assert not result.ok
    assert result.describe() == "Google Chrome: no browser tabs available"


def test_single_tab_reports_nothing_to_switch():
    chrome = FakeLink("1", "chrome")
    controller = make_controller(chrome)
    dispatch = controller.switch_next()
    result = controller.handle_message(
        chrome, result_message(dispatch.request_id, switched=False, tabPosition=1, tabCount=1)
    )
    assert "only one tab" in result.describe()


def test_unknown_or_duplicate_results_are_ignored():
    chrome = FakeLink("1", "chrome")
    controller = make_controller(chrome)
    dispatch = controller.switch_next()
    assert controller.handle_message(chrome, result_message("bogus")) is None
    assert controller.handle_message(chrome, result_message(dispatch.request_id)) is not None
    assert controller.handle_message(chrome, result_message(dispatch.request_id)) is None
    assert controller.handle_message(chrome, {"type": "pong"}) is None


def test_unanswered_requests_time_out():
    clock = FakeClock()
    chrome = FakeLink("1", "chrome")
    controller = TabController(FakeProvider(chrome), clock=clock, result_timeout_seconds=10)
    controller.switch_next()
    clock.now += 9
    assert controller.expire_pending() == []
    clock.now += 1
    expired = controller.expire_pending()
    assert len(expired) == 1 and expired[0].error == "timeout"
    assert controller.pending_count() == 0


def test_disconnected_browser_pending_requests_are_dropped():
    chrome = FakeLink("1", "chrome")
    provider = FakeProvider(chrome)
    controller = TabController(provider, clock=FakeClock())
    controller.switch_next()
    provider.items.clear()  # browser closed unexpectedly
    controller.forget_link("1")
    assert controller.pending_count() == 0
    assert not controller.switch_next().dispatched


def test_unidentified_links_are_not_targeted():
    controller = make_controller(FakeLink("1", None))
    assert not controller.switch_next().dispatched


def test_empty_browser_selection_rejected():
    with pytest.raises(ValueError):
        make_controller(browsers=[])
