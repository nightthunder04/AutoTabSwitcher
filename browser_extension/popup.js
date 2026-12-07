const api = globalThis.browser ?? globalThis.chrome;

const BROWSER_NAMES = {
  chrome: "Google Chrome",
  edge: "Microsoft Edge",
  firefox: "Mozilla Firefox",
  brave: "Brave",
  opera: "Opera",
  vivaldi: "Vivaldi",
  chromium: "Chromium browser",
};

function setPill(element, ok, okText, badText) {
  element.textContent = ok ? okText : badText;
  element.classList.toggle("ok", ok);
  element.classList.toggle("bad", !ok);
}

function describeSwitch(status) {
  const result = status.lastSwitch;
  if (!result) return "None yet";
  const time = new Date(status.lastSwitchAt).toLocaleTimeString();
  if (!result.ok) return `Failed (${result.error}) at ${time}`;
  if (!result.switched) return `Only one tab open (${time})`;
  return `Tab ${result.tabPosition} of ${result.tabCount} at ${time}`;
}

function render(status) {
  if (!status) return;
  document.getElementById("browser").textContent = BROWSER_NAMES[status.browser] || status.browser;
  setPill(document.getElementById("host"), status.hostConnected, "Connected", "Not connected");
  setPill(document.getElementById("app"), status.appConnected, "Running", "Not running");
  document.getElementById("last-switch").textContent = describeSwitch(status);

  const hint = document.getElementById("hint");
  if (!status.hostConnected) {
    hint.textContent =
      "Start the AutoTabSwitcher desktop app once so it can register its native host, then click Reconnect." +
      (status.lastError ? ` (${status.lastError})` : "");
    hint.hidden = false;
  } else if (!status.appConnected) {
    hint.textContent = "The desktop app is not running. Tabs will rotate once it is started.";
    hint.hidden = false;
  } else {
    hint.hidden = true;
  }
}

function request(type) {
  api.runtime
    .sendMessage({ type })
    .then(render)
    .catch(() => {}); // background not ready yet; the next poll retries
}

document.getElementById("reconnect").addEventListener("click", () => {
  request("reconnect");
  setTimeout(() => request("get_status"), 1000);
});

request("get_status");
setInterval(() => request("get_status"), 2000);
