"""Catalogue of the browsers the Workspace Assistant extension can run in.

Every Chromium-based browser (Chrome, Edge, Brave, Opera, Vivaldi, ...) loads the
same unpacked extension; Firefox loads it too thanks to the cross-browser
manifest. This module is the single source of truth for browser identifiers,
display names and the executable names used to recognise which browser
launched the native messaging host. No Qt imports.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BrowserInfo:
    browser_id: str
    display_name: str
    executables: tuple[str, ...]
    extensions_page: str


BROWSERS: tuple[BrowserInfo, ...] = (
    BrowserInfo("chrome", "Google Chrome", ("chrome.exe",), "chrome://extensions"),
    BrowserInfo("edge", "Microsoft Edge", ("msedge.exe",), "edge://extensions"),
    BrowserInfo("firefox", "Mozilla Firefox", ("firefox.exe",), "about:debugging#/runtime/this-firefox"),
    BrowserInfo("brave", "Brave", ("brave.exe",), "brave://extensions"),
    BrowserInfo("opera", "Opera", ("opera.exe",), "opera://extensions"),
    BrowserInfo("vivaldi", "Vivaldi", ("vivaldi.exe",), "vivaldi://extensions"),
    BrowserInfo("chromium", "Other Chromium browser", ("chromium.exe",), "chrome://extensions"),
)

SUPPORTED_BROWSERS: tuple[str, ...] = tuple(info.browser_id for info in BROWSERS)
BROWSER_DISPLAY_NAMES: dict[str, str] = {info.browser_id: info.display_name for info in BROWSERS}
EXECUTABLE_TO_BROWSER: dict[str, str] = {
    exe: info.browser_id for info in BROWSERS for exe in info.executables
}
FALLBACK_BROWSER = "chromium"


def display_name(browser_id: str) -> str:
    return BROWSER_DISPLAY_NAMES.get(browser_id, browser_id)


def normalize_browser_id(value: object) -> str:
    """Map whatever an extension reports onto a known identifier."""
    if isinstance(value, str) and value in BROWSER_DISPLAY_NAMES:
        return value
    return FALLBACK_BROWSER
