"""Dispatches tab-switch commands to the connected browser extensions.

The controller is transport-agnostic: it talks to objects implementing
:class:`BrowserLink` (one per connected browser) provided by a
:class:`BrowserLinkProvider`. In production these come from
``app.browser.bridge_server``; in tests simple fakes are used.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional, Protocol

logger = logging.getLogger(__name__)

from app.core.browsers import BROWSER_DISPLAY_NAMES, SUPPORTED_BROWSERS  # noqa: E402 (re-exported)

__all__ = ["BROWSER_DISPLAY_NAMES", "SUPPORTED_BROWSERS", "TabController", "SwitchResult", "SwitchDispatch"]
DEFAULT_RESULT_TIMEOUT_SECONDS = 10.0


class BrowserLink(Protocol):
    """A live connection to one browser's extension."""

    @property
    def link_id(self) -> str: ...

    @property
    def browser(self) -> Optional[str]: ...

    def send(self, message: dict) -> bool: ...


class BrowserLinkProvider(Protocol):
    def links(self) -> list[BrowserLink]: ...


@dataclass(frozen=True)
class SwitchResult:
    """Outcome reported by an extension for one switch request."""

    browser: str
    request_id: str
    ok: bool
    switched: bool = False
    tab_position: Optional[int] = None
    tab_count: Optional[int] = None
    window_count: Optional[int] = None
    error: Optional[str] = None

    def describe(self) -> str:
        name = BROWSER_DISPLAY_NAMES.get(self.browser, self.browser)
        if not self.ok:
            return f"{name}: {humanize_error(self.error)}"
        if not self.switched:
            return f"{name}: only one tab open, nothing to switch"
        windows = ""
        if self.window_count and self.window_count > 1:
            windows = f" across {self.window_count} windows"
        return f"{name}: switched to tab {self.tab_position} of {self.tab_count}{windows}"


@dataclass
class SwitchDispatch:
    """What happened when a switch was requested."""

    request_id: str
    sent_to: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    skipped_reason: Optional[str] = None

    @property
    def dispatched(self) -> bool:
        return bool(self.sent_to)


def humanize_error(error: Optional[str]) -> str:
    return {
        "no_tabs": "no browser tabs available",
        "no_windows": "no open browser windows",
        "timeout": "no response from the extension",
    }.get(error or "", error or "unknown error")


class TabController:
    def __init__(
        self,
        link_provider: BrowserLinkProvider,
        browsers: Iterable[str] = SUPPORTED_BROWSERS,
        tab_scope: str = "all_windows",
        clock: Callable[[], float] = time.monotonic,
        result_timeout_seconds: float = DEFAULT_RESULT_TIMEOUT_SECONDS,
    ) -> None:
        self._provider = link_provider
        self._browsers: tuple[str, ...] = ()
        self.set_browsers(browsers)
        self._tab_scope = tab_scope
        self._clock = clock
        self._result_timeout = result_timeout_seconds
        # (request_id, link_id) -> (browser, sent_at)
        self._pending: dict[tuple[str, str], tuple[str, float]] = {}
        self._last_results: dict[str, SwitchResult] = {}

    # ------------------------------------------------------------------ configuration
    @property
    def browsers(self) -> tuple[str, ...]:
        return self._browsers

    def set_browsers(self, browsers: Iterable[str]) -> None:
        selected = tuple(b for b in SUPPORTED_BROWSERS if b in set(browsers))
        if not selected:
            raise ValueError("At least one supported browser must be selected")
        self._browsers = selected

    def set_tab_scope(self, tab_scope: str) -> None:
        self._tab_scope = tab_scope

    # ------------------------------------------------------------------ queries
    def target_links(self) -> list[BrowserLink]:
        return [link for link in self._provider.links() if link.browser in self._browsers]

    def last_results(self) -> dict[str, SwitchResult]:
        return dict(self._last_results)

    def pending_count(self) -> int:
        return len(self._pending)

    # ------------------------------------------------------------------ commands
    def switch_next(self) -> SwitchDispatch:
        dispatch = SwitchDispatch(request_id=uuid.uuid4().hex)
        targets = self.target_links()
        if not targets:
            if set(self._browsers) == set(SUPPORTED_BROWSERS):
                dispatch.skipped_reason = "no browser with the Workspace Assistant extension is connected"
            else:
                names = " or ".join(BROWSER_DISPLAY_NAMES[b] for b in self._browsers)
                dispatch.skipped_reason = f"{names} is not connected"
            logger.warning("Tab switch skipped: %s", dispatch.skipped_reason)
            return dispatch

        message = {"type": "switch_next", "requestId": dispatch.request_id, "scope": self._tab_scope}
        now = self._clock()
        for link in targets:
            browser = link.browser or "unknown"
            if link.send(message):
                self._pending[(dispatch.request_id, link.link_id)] = (browser, now)
                dispatch.sent_to.append(browser)
            else:
                dispatch.failed.append(browser)
        logger.info(
            "Switch request %s sent to %s (failed: %s)",
            dispatch.request_id,
            dispatch.sent_to or "none",
            dispatch.failed or "none",
        )
        return dispatch

    def handle_message(self, link: BrowserLink, message: dict) -> Optional[SwitchResult]:
        """Process a message from an extension; returns a result for switch responses."""
        if message.get("type") != "switch_result":
            return None
        request_id = str(message.get("requestId", ""))
        pending = self._pending.pop((request_id, link.link_id), None)
        if pending is None:
            logger.debug("Ignoring result for unknown or expired request %s", request_id)
            return None
        result = SwitchResult(
            browser=link.browser or pending[0],
            request_id=request_id,
            ok=bool(message.get("ok")),
            switched=bool(message.get("switched")),
            tab_position=_optional_int(message.get("tabPosition")),
            tab_count=_optional_int(message.get("tabCount")),
            window_count=_optional_int(message.get("windowCount")),
            error=message.get("error"),
        )
        self._last_results[result.browser] = result
        log = logger.info if result.ok else logger.warning
        log("Switch result: %s", result.describe())
        return result

    def expire_pending(self) -> list[SwitchResult]:
        """Turn requests that never got an answer into timeout results."""
        now = self._clock()
        expired: list[SwitchResult] = []
        for key, (browser, sent_at) in list(self._pending.items()):
            if now - sent_at >= self._result_timeout:
                del self._pending[key]
                result = SwitchResult(browser=browser, request_id=key[0], ok=False, error="timeout")
                self._last_results[browser] = result
                expired.append(result)
                logger.warning("Switch request %s to %s timed out", key[0], browser)
        return expired

    def forget_link(self, link_id: str) -> None:
        """Drop pending requests for a connection that has gone away."""
        for key in [key for key in self._pending if key[1] == link_id]:
            del self._pending[key]


def _optional_int(value: object) -> Optional[int]:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None
