// Run with: node --test tests/js
import assert from "node:assert/strict";
import test from "node:test";

import { chooseNextTab } from "../../browser_extension/tab_rotation.js";

function win(id, tabIds, activeId, extra = {}) {
  return {
    id,
    type: "normal",
    state: "normal",
    focused: false,
    tabs: tabIds.map((tabId, index) => ({ id: tabId, index, active: tabId === activeId })),
    ...extra,
  };
}

test("advances to the next tab in the focused window", () => {
  const plan = chooseNextTab([win(1, [10, 11, 12], 10)], { focusedWindowId: 1 });
  assert.equal(plan.tabId, 11);
  assert.equal(plan.tabPosition, 2);
  assert.equal(plan.tabCount, 3);
  assert.equal(plan.switched, true);
  assert.equal(plan.windowChanged, false);
});

test("wraps from the last tab back to the first", () => {
  const plan = chooseNextTab([win(1, [10, 11, 12], 12)], { focusedWindowId: 1 });
  assert.equal(plan.tabId, 10);
  assert.equal(plan.tabPosition, 1);
});

test("all-windows scope moves into the next window and wraps around windows", () => {
  const windows = [win(1, [10, 11], 11), win(2, [20, 21], 21)];
  const intoSecond = chooseNextTab(windows, { focusedWindowId: 1 });
  assert.deepEqual([intoSecond.tabId, intoSecond.windowId, intoSecond.windowChanged], [20, 2, true]);
  assert.equal(intoSecond.windowCount, 2);
  assert.equal(intoSecond.tabCount, 4);

  const backToFirst = chooseNextTab(windows, { focusedWindowId: 2 });
  assert.deepEqual([backToFirst.tabId, backToFirst.windowId], [10, 1]);
});

test("current-window scope never leaves the window", () => {
  const windows = [win(1, [10, 11], 11), win(2, [20, 21], 20)];
  const plan = chooseNextTab(windows, { scope: "current_window", focusedWindowId: 1 });
  assert.equal(plan.tabId, 10);
  assert.equal(plan.windowCount, 1);
  assert.equal(plan.tabCount, 2);
});

test("cursor keeps the rotation moving if the OS refused to focus the other window", () => {
  // We activated tab 20 in window 2, but window 1 is still reported as focused.
  const windows = [win(1, [10, 11], 11), win(2, [20, 21], 20)];
  const plan = chooseNextTab(windows, { focusedWindowId: 1, cursorTabId: 20 });
  assert.equal(plan.tabId, 21);
});

test("stale cursor (user changed tabs) falls back to the focused window", () => {
  const windows = [win(1, [10, 11, 12], 12)];
  const plan = chooseNextTab(windows, { focusedWindowId: 1, cursorTabId: 10 });
  assert.equal(plan.tabId, 10); // from active tab 12, wrapping to 10
});

test("tab order follows tab index, not array order", () => {
  const w = win(1, [], null);
  w.tabs = [
    { id: 30, index: 2, active: false },
    { id: 10, index: 0, active: true },
    { id: 20, index: 1, active: false },
  ];
  assert.equal(chooseNextTab([w], { focusedWindowId: 1 }).tabId, 20);
});

test("minimised windows are skipped", () => {
  const windows = [win(1, [10, 11], 11), win(2, [20], 20, { state: "minimized" }), win(3, [30], 30)];
  const plan = chooseNextTab(windows, { focusedWindowId: 1 });
  assert.equal(plan.tabId, 30);
  assert.equal(plan.windowCount, 2);
});

test("single tab reports nothing to switch", () => {
  const plan = chooseNextTab([win(1, [10], 10)], { focusedWindowId: 1 });
  assert.equal(plan.ok, true);
  assert.equal(plan.switched, false);
});

test("no windows and no usable tabs are reported as errors", () => {
  assert.equal(chooseNextTab([], {}).error, "no_windows");
  assert.equal(chooseNextTab([win(1, [10], 10, { state: "minimized" })], {}).error, "no_tabs");
  assert.equal(chooseNextTab([{ id: 1, type: "normal", tabs: [] }], {}).error, "no_tabs");
});

test("unknown focused window falls back to a focused or first window", () => {
  const windows = [win(1, [10, 11], 10), win(2, [20, 21], 20, { focused: true })];
  assert.equal(chooseNextTab(windows, { focusedWindowId: 99 }).tabId, 21);
});
