// AutoTabSwitcher Connector - service worker.
//
// Connects to the AutoTabSwitcher native messaging host and activates the next
// tab whenever the desktop app asks for it. The extension never reads page
// content, URLs, titles or history: it only uses tab/window ids and positions
// (which is why the "tabs" permission is not requested).

import { chooseNextTab } from "./tab_rotation.js";

const HOST_NAME = "com.autotabswitcher.host";
const RECONNECT_ALARM = "autotabswitcher-reconnect";
const MIN_RETRY_MS = 2000;
const MAX_RETRY_MS = 60000;

let port = null;
let retryDelayMs = MIN_RETRY_MS;
let retryTimer = null;
let cursorTabId = null;

const status = {
  browser: detectBrowser(),
  hostConnected: false,
  appConnected: false,
  lastError: null,
  lastSwitch: null,
  lastSwitchAt: null,
};

function detectBrowser() {
  const brands = (navigator.userAgentData && navigator.userAgentData.brands) || [];
  const isEdge =
    brands.some((b) => /Edge/i.test(b.brand)) || /\bEdg\//.test(navigator.userAgent);
  return isEdge ? "edge" : "chrome";
}

function post(targetPort, message) {
  try {
    targetPort.postMessage(message);
    return true;
  } catch (error) {
    console.warn("AutoTabSwitcher: could not post message", error);
    return false;
  }
}

function connect() {
  if (port) return;
  clearTimeout(retryTimer);
  retryTimer = null;

  let newPort;
  try {
    newPort = chrome.runtime.connectNative(HOST_NAME);
  } catch (error) {
    status.lastError = String((error && error.message) || error);
    scheduleReconnect();
    return;
  }
  port = newPort;
  newPort.onMessage.addListener((message) => handleHostMessage(newPort, message));
  newPort.onDisconnect.addListener(() => {
    const reason = chrome.runtime.lastError && chrome.runtime.lastError.message;
    if (port === newPort) port = null;
    status.hostConnected = false;
    status.appConnected = false;
    status.lastError = reason || "Native host disconnected";
    console.warn("AutoTabSwitcher: native host disconnected:", status.lastError);
    scheduleReconnect();
  });
  post(newPort, {
    type: "hello",
    browser: status.browser,
    extensionVersion: chrome.runtime.getManifest().version,
  });
}

function scheduleReconnect() {
  if (retryTimer) return;
  retryTimer = setTimeout(() => {
    retryTimer = null;
    connect();
  }, retryDelayMs);
  retryDelayMs = Math.min(retryDelayMs * 2, MAX_RETRY_MS);
}

function handleHostMessage(sourcePort, message) {
  if (!message || typeof message !== "object") return;
  switch (message.type) {
    case "host_ready":
      status.hostConnected = true;
      status.lastError = null;
      retryDelayMs = MIN_RETRY_MS;
      break;
    case "app_status":
      status.appConnected = Boolean(message.connected);
      break;
    case "switch_next":
      handleSwitchRequest(sourcePort, message);
      break;
    case "ping":
      post(sourcePort, { type: "pong", requestId: message.requestId });
      break;
    default:
      break;
  }
}

async function handleSwitchRequest(sourcePort, message) {
  let result;
  try {
    result = await switchToNextTab(message.scope);
  } catch (error) {
    result = { ok: false, switched: false, error: String((error && error.message) || error) };
  }
  status.lastSwitch = result;
  status.lastSwitchAt = Date.now();
  post(sourcePort, { type: "switch_result", requestId: message.requestId, ...result });
}

async function switchToNextTab(scope) {
  const windows = await chrome.windows.getAll({ populate: true, windowTypes: ["normal"] });
  let focusedWindowId = null;
  try {
    const focused = await chrome.windows.getLastFocused({ windowTypes: ["normal"] });
    focusedWindowId = focused ? focused.id : null;
  } catch (_error) {
    focusedWindowId = null; // no normal window has been focused yet
  }

  const plan = chooseNextTab(windows, { scope, focusedWindowId, cursorTabId });
  const summary = {
    ok: plan.ok,
    switched: Boolean(plan.switched),
    tabPosition: plan.tabPosition,
    tabCount: plan.tabCount,
    windowCount: plan.windowCount,
    error: plan.error,
    scope,
  };
  if (!plan.ok || !plan.switched) return summary;

  await chrome.tabs.update(plan.tabId, { active: true });
  if (plan.windowChanged) {
    try {
      await chrome.windows.update(plan.windowId, { focused: true });
    } catch (error) {
      console.warn("AutoTabSwitcher: could not focus window", error);
    }
  }
  cursorTabId = plan.tabId;
  return summary;
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message && message.type === "get_status") {
    sendResponse({ ...status, portOpen: Boolean(port) });
  } else if (message && message.type === "reconnect") {
    retryDelayMs = MIN_RETRY_MS;
    clearTimeout(retryTimer);
    retryTimer = null;
    connect();
    sendResponse({ ...status, portOpen: Boolean(port) });
  }
  return false;
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === RECONNECT_ALARM) connect();
});
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
chrome.alarms.create(RECONNECT_ALARM, { periodInMinutes: 1 });

connect();
