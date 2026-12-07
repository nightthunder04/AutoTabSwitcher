// Workspace Assistant - background script (service worker in Chromium
// browsers, event page in Firefox).
//
// Connects to the AutoTabSwitcher native messaging host and activates the next
// tab whenever the desktop app asks for it. The extension never reads page
// content, URLs, titles or history: it only uses tab/window ids and positions
// (which is why the "tabs" permission is not requested).

import { chooseNextTab } from "./tab_rotation.js";

// Firefox exposes the promise-based `browser` namespace; Chromium browsers use
// `chrome` (also promise-based for Manifest V3 calls without a callback).
const api = globalThis.browser ?? globalThis.chrome;

const HOST_NAME = "com.autotabswitcher.host";
const RECONNECT_ALARM = "workspace-assistant-reconnect";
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

// Best-effort guess; the native host replaces it with the browser it detects
// from its parent process, which is authoritative.
function detectBrowser() {
  const ua = navigator.userAgent || "";
  const brands = ((navigator.userAgentData && navigator.userAgentData.brands) || []).map((b) => b.brand);
  const hasBrand = (pattern) => brands.some((brand) => pattern.test(brand));
  if (/\bFirefox\//.test(ua)) return "firefox";
  if (hasBrand(/Edge/i) || /\bEdg\//.test(ua)) return "edge";
  if (hasBrand(/Opera/i) || /\bOPR\//.test(ua)) return "opera";
  if (hasBrand(/Brave/i) || navigator.brave) return "brave";
  if (hasBrand(/Vivaldi/i) || /\bVivaldi\//.test(ua)) return "vivaldi";
  if (hasBrand(/Google Chrome/i)) return "chrome";
  return hasBrand(/Chromium/i) ? "chromium" : "chrome";
}

function post(targetPort, message) {
  try {
    targetPort.postMessage(message);
    return true;
  } catch (error) {
    console.warn("Workspace Assistant: could not post message", error);
    return false;
  }
}

function connect() {
  if (port) return;
  clearTimeout(retryTimer);
  retryTimer = null;

  let newPort;
  try {
    newPort = api.runtime.connectNative(HOST_NAME);
  } catch (error) {
    status.lastError = String((error && error.message) || error);
    scheduleReconnect();
    return;
  }
  port = newPort;
  newPort.onMessage.addListener((message) => handleHostMessage(newPort, message));
  newPort.onDisconnect.addListener((closedPort) => {
    // Chromium reports the reason in runtime.lastError, Firefox in port.error.
    const reason =
      (api.runtime.lastError && api.runtime.lastError.message) ||
      (closedPort && closedPort.error && closedPort.error.message);
    if (port === newPort) port = null;
    status.hostConnected = false;
    status.appConnected = false;
    status.lastError = reason || "Native host disconnected";
    console.warn("Workspace Assistant: native host disconnected:", status.lastError);
    scheduleReconnect();
  });
  post(newPort, {
    type: "hello",
    browser: status.browser,
    extensionVersion: api.runtime.getManifest().version,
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
  const windows = await api.windows.getAll({ populate: true, windowTypes: ["normal"] });
  let focusedWindowId = null;
  try {
    const focused = await api.windows.getLastFocused({ windowTypes: ["normal"] });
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

  await api.tabs.update(plan.tabId, { active: true });
  if (plan.windowChanged) {
    try {
      await api.windows.update(plan.windowId, { focused: true });
    } catch (error) {
      console.warn("Workspace Assistant: could not focus window", error);
    }
  }
  cursorTabId = plan.tabId;
  return summary;
}

api.runtime.onMessage.addListener((message, _sender, sendResponse) => {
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

api.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === RECONNECT_ALARM) connect();
});
api.runtime.onStartup.addListener(connect);
api.runtime.onInstalled.addListener(connect);
api.alarms.create(RECONNECT_ALARM, { periodInMinutes: 1 });

connect();
