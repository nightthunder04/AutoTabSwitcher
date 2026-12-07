// Pure tab-rotation logic (no chrome.* calls) so it can be unit-tested with Node.
//
// Tabs are visited in a stable order: windows by creation order (window id),
// then tabs by their index within the window. After the last tab the cycle
// wraps around to the first one. Minimised windows are skipped so the
// extension never restores a window the user deliberately minimised.

export const SCOPE_ALL_WINDOWS = "all_windows";
export const SCOPE_CURRENT_WINDOW = "current_window";

function usableWindows(windows) {
  return (windows || [])
    .filter((w) => (w.type === undefined || w.type === "normal") && w.state !== "minimized")
    .filter((w) => Array.isArray(w.tabs) && w.tabs.length > 0)
    .slice()
    .sort((a, b) => a.id - b.id);
}

function sortedTabs(win) {
  return win.tabs.slice().sort((a, b) => a.index - b.index);
}

function findCurrent(windows, focusedWindowId, cursorTabId) {
  // Prefer the tab we activated last, as long as it is still the active tab of
  // its window. This keeps the rotation moving even if the OS refused to bring
  // another browser window to the foreground.
  if (cursorTabId !== null && cursorTabId !== undefined) {
    for (const win of windows) {
      const tab = win.tabs.find((t) => t.id === cursorTabId && t.active);
      if (tab) return { win, tab };
    }
  }
  const win =
    windows.find((w) => w.id === focusedWindowId) || windows.find((w) => w.focused) || windows[0];
  const tab = win.tabs.find((t) => t.active) || sortedTabs(win)[0];
  return { win, tab };
}

/**
 * Decide which tab to activate next.
 * @param {chrome.windows.Window[]} windows  result of chrome.windows.getAll({populate: true})
 * @param {{scope?: string, focusedWindowId?: number|null, cursorTabId?: number|null}} options
 */
export function chooseNextTab(windows, options = {}) {
  const { scope = SCOPE_ALL_WINDOWS, focusedWindowId = null, cursorTabId = null } = options;
  if (!windows || windows.length === 0) {
    return { ok: false, switched: false, error: "no_windows" };
  }
  const candidates = usableWindows(windows);
  if (candidates.length === 0) {
    return { ok: false, switched: false, error: "no_tabs" };
  }

  const current = findCurrent(candidates, focusedWindowId, cursorTabId);
  const pool =
    scope === SCOPE_CURRENT_WINDOW
      ? [current.win]
      : candidates;
  const ordered = pool.flatMap((win) => sortedTabs(win).map((tab) => ({ tab, windowId: win.id })));

  const currentPosition = ordered.findIndex((entry) => entry.tab.id === current.tab.id);
  const nextPosition = (currentPosition + 1) % ordered.length;
  const next = ordered[nextPosition];

  return {
    ok: true,
    switched: ordered.length > 1,
    tabId: next.tab.id,
    windowId: next.windowId,
    windowChanged: next.windowId !== current.win.id,
    tabPosition: nextPosition + 1,
    tabCount: ordered.length,
    windowCount: pool.length,
  };
}
