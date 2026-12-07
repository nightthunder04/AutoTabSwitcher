git# AutoTabSwitcher

A Windows desktop app that rotates through your open browser tabs while the computer is idle. It works with **Microsoft Edge**, **Google Chrome**, **Mozilla Firefox**, **Brave**, **Opera**, **Vivaldi** and other Chromium-based browsers, through a companion extension called **Workspace Assistant**. It's useful for wall displays, dashboards and status screens.

* The app watches system-wide keyboard and mouse **inactivity**. The default threshold is 30 minutes.
* Once the threshold is reached, it switches to the next tab, then keeps switching on an interval (default 5 minutes). It cycles through every tab and wraps back to the first.
* Any keyboard or mouse input **pauses switching immediately**. Switching resumes only after the full idle threshold passes again.
* It never opens or closes tabs, and never reads page content, URLs, titles or history.

![Dashboard (light)](docs/screenshots/dashboard_light.png)

| Dark theme | Narrow window | Browser extension popup |
|---|---|---|
| ![Dark](docs/screenshots/dashboard_dark.png) | ![Compact](docs/screenshots/dashboard_compact.png) | ![Popup](docs/screenshots/extension_popup.png) |

---

## Contents

1. [How it works](#how-it-works)
2. [Requirements](#requirements)
3. [Install and run from source](#install-and-run-from-source)
4. [Install the browser extension](#install-the-browser-extension)
5. [Native Messaging configuration](#native-messaging-configuration)
6. [Using the app](#using-the-app)
7. [Testing](#testing)
8. [Build the Windows executable](#build-the-windows-executable)
9. [Troubleshooting](#troubleshooting)
10. [Privacy and security](#privacy-and-security)
11. [Project structure](#project-structure)

---

## How it works

```
 ┌───────────────────────── AutoTabSwitcher.exe (PySide6) ─────────────────────────┐
 │ IdleMonitor ──► SwitchScheduler ──► TabController ──► BrowserBridgeServer        │
 │ (GetLastInputInfo)  (state machine)   (which browsers)   (127.0.0.1, random port │
 │                                                             + one-time token)    │
 └────────────────────────────────────────────────────────────────▲────────────────┘
                                                                  │ newline-delimited JSON
                                        bridge.json (port, token) │ over localhost TCP
 ┌──────────── started by the browser (any supported) ───────┐    │
 │ AutoTabSwitcherHost.exe  (native messaging host, stdio) ──┼────┘
 └──────────────────────────────▲────────────────────────────┘
                                │ Native Messaging (length-prefixed JSON on stdin/stdout)
 ┌──────────────────────────────┴────────────────────────────┐
 │ Workspace Assistant (Manifest V3 extension)                │
 │ windows.getAll + tabs.update(active: true)                 │
 └────────────────────────────────────────────────────────────┘
```

* **Idle detection:** `GetLastInputInfo` (Win32, via `ctypes`) returns the time of the last keyboard or mouse input in the session. A 1-second timer samples it. Only that one timestamp is read.
* **Scheduling:** `SwitchScheduler` is a pure state machine (`Stopped → Monitoring → Switching`, plus `Paused`). It holds the only "next switch" deadline, so two switching timers can never run at once. After a sleep or hibernation it doesn't fire a burst of catch-up switches.
* **Browser identification:** the native host finds out which browser started it by walking its parent processes (`msedge.exe`, `firefox.exe`, `brave.exe`, `opera.exe`, ...). Only process ids and executable names are read.
* **Native Messaging:** the browser starts the native host process itself, so the host can't be the GUI. Instead, the small host process relays messages to the GUI over a token-authenticated localhost socket. If the GUI isn't running, the host waits quietly and connects when it starts.
* **Tab order:** windows in creation order, then tabs left to right. After the last tab of the last window it wraps to the first. Minimised windows are skipped. Rotation can cover **all windows** or **the current window only**.

## Requirements

* Windows 10 or 11
* Python **3.12+** (when running from source)
* One or more of: Microsoft Edge, Google Chrome, Brave, Opera, Vivaldi (Chromium 121 or newer), or Mozilla Firefox 121 or newer

## Install and run from source

```powershell
git clone <your-repo-url> AutoTabSwitcher
cd AutoTabSwitcher
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt     # or requirements.txt for runtime only
python -m app.main
```

On first launch the app registers its native messaging host for every supported browser automatically. This is per user and needs no admin rights. See [Native Messaging configuration](#native-messaging-configuration).

Command-line options:

| Command | Purpose |
|---|---|
| `python -m app.main` | Start the dashboard |
| `python -m app.main --minimized` | Start hidden in the tray (used by "Start with Windows") |
| `python -m app.main --register-host` | (Re-)register the native messaging host and exit |
| `python -m app.main --unregister-host` | Remove the registration and exit |
| `python -m app.main --quit` | Ask the running instance to exit cleanly |

Only one instance runs at a time. Starting it again brings the existing window to the front.

## Install the browser extension

The extension is called **Workspace Assistant** and lives in [`browser_extension/`](browser_extension). The same folder works in every supported browser. Load it in each browser you want tabs to rotate in.

**Chromium-based browsers (Edge, Chrome, Brave, Opera, Vivaldi)**

| Browser | Extensions page | Developer mode switch |
|---|---|---|
| Microsoft Edge | `edge://extensions` | left sidebar |
| Google Chrome | `chrome://extensions` | top right |
| Brave | `brave://extensions` | top right |
| Opera | `opera://extensions` | top right |
| Vivaldi | `vivaldi://extensions` | top right |

1. Open the extensions page from the table.
2. Turn on **Developer mode**.
3. Click **Load unpacked** and select the `browser_extension` folder. For the packaged build, that's `dist\AutoTabSwitcher\browser_extension`.

In these browsers the extension ID is always **`cknmhofndjicmjfdpehhljocapahkgkp`**, because the manifest carries a fixed public key. That's the ID the native host allows.

**Mozilla Firefox**

1. Open `about:debugging#/runtime/this-firefox`.
2. Click **Load Temporary Add-on...** and select `browser_extension\manifest.json`.

Firefox identifies the add-on as **`workspace-assistant@autotabswitcher.local`**. Release builds of Firefox remove unsigned add-ons when they restart. To keep it installed permanently, do one of these:
* Sign it as an unlisted add-on on addons.mozilla.org (`web-ext sign --channel=unlisted`).
* Use Firefox Developer Edition or Nightly with `xpinstall.signatures.required` set to `false`.

**Check it works**

The dashboard has **Open extension folder** and **Copy extension ID** links to help with this. Click the extension's toolbar icon to see its status:

* **Native host: Connected** means registration works.
* **Desktop app: Running** means the app is reachable.

In the app, set **Browser** to **All browsers** to rotate tabs in every connected browser, or pick one browser.

Permissions requested: `nativeMessaging` and `alarms` only. The extension does **not** request the `tabs` permission, so it can't see URLs or titles.

> **Tested so far:** Edge and Chrome, end to end (see [Testing](#testing)). Brave, Opera and Vivaldi use the same Chromium extension and registration path. Firefox has its own manifest and registry key. These four are covered by unit tests but haven't yet been run end to end on a real install.

## Native Messaging configuration

The app does this automatically at startup (and whenever the **Register native host** link is clicked). To do it by hand:

```powershell
python -m app.main --register-host          # from source
dist\AutoTabSwitcher\AutoTabSwitcher.exe --register-host   # packaged build
```

What gets created:

| Item | Location |
|---|---|
| Host manifest (Chromium browsers) | `%LOCALAPPDATA%\AutoTabSwitcher\native_host\com.autotabswitcher.host.json` |
| Host manifest (Firefox) | `%LOCALAPPDATA%\AutoTabSwitcher\native_host\com.autotabswitcher.host.firefox.json` |
| Host launcher (source) | `%LOCALAPPDATA%\AutoTabSwitcher\native_host\autotabswitcher_host.bat` |
| Host launcher (packaged) | `AutoTabSwitcherHost.exe` next to `AutoTabSwitcher.exe` |
| Chrome, Opera, Vivaldi | `HKCU\Software\Google\Chrome\NativeMessagingHosts\com.autotabswitcher.host` |
| Edge | `HKCU\Software\Microsoft\Edge\NativeMessagingHosts\com.autotabswitcher.host` |
| Brave | `HKCU\Software\BraveSoftware\Brave-Browser\NativeMessagingHosts\com.autotabswitcher.host` |
| Other Chromium builds | `HKCU\Software\Chromium\NativeMessagingHosts\com.autotabswitcher.host` |
| Firefox | `HKCU\Software\Mozilla\NativeMessagingHosts\com.autotabswitcher.host` |

Example manifests:

```json
{
  "name": "com.autotabswitcher.host",
  "description": "AutoTabSwitcher native messaging host (Workspace Assistant extension)",
  "path": "C:\\...\\AutoTabSwitcherHost.exe",
  "type": "stdio",
  "allowed_origins": ["chrome-extension://cknmhofndjicmjfdpehhljocapahkgkp/"]
}
```

Firefox's manifest is the same except that it lists `"allowed_extensions": ["workspace-assistant@autotabswitcher.local"]` instead of `allowed_origins`.

If you switch between running from source and the packaged build, the app re-points the registration at its own host on the next start.

## Using the app

| Control | What it does |
|---|---|
| **Start Monitoring** | Begin watching for inactivity (shows **Resume** when paused) |
| **Pause** | Freeze monitoring; no tabs are switched |
| **Stop** | Stop monitoring and reset the session counters |
| **Current idle time** | Time since the last keyboard or mouse input (live) |
| **Switching starts in** | Countdown to the idle threshold |
| **Next tab switch** | Countdown to the next switch |
| **Browser connections** | Each connected browser, host registration, last result |

Settings are saved to `%APPDATA%\AutoTabSwitcher\settings.json`. Shipped defaults are in [`app/config/settings.json`](app/config/settings.json).

| Setting | Default | Notes |
|---|---|---|
| Idle threshold | 30 minutes | Seconds or minutes; minimum 5 s (handy for testing) |
| Switching interval | 5 minutes | Seconds or minutes; minimum 5 s |
| Browser | All browsers | Or one of Edge, Chrome, Firefox, Brave, Opera, Vivaldi. Each browser rotates its own tabs |
| Rotate tabs in | All windows | Or "Current window only" |
| Theme | Match Windows | Light / Dark |
| Start automatically with Windows | off | `HKCU\...\CurrentVersion\Run` entry, starts with `--minimized` |
| Minimize to system tray | on | Close or minimise hides to tray; quit from the tray menu |
| Begin monitoring when the app launches | off | Useful together with autostart |

## Testing

```powershell
pytest                    # fast unit + component tests (default)
pytest -m integration     # real Windows input: SendInput -> GetLastInputInfo -> scheduler
pytest -m browser         # real Chrome AND Edge, real extension, real native host
node --test tests/js      # extension tab-rotation logic
```

* The **unit tests** use a simulated clock, so the 30-minute and 5-minute timings run instantly.
* The **integration tests** inject harmless input: a 0-pixel mouse move and the F24 key. They skip themselves if the PC is in active use.
* The **browser tests** start Chrome and Edge headless with temporary profiles. They load the extension through the DevTools protocol (`--remote-debugging-pipe` + `Extensions.loadUnpacked`, which current Chrome requires because `--load-extension` was removed). They also register the native host for the current user, exactly as the app does. Close the AutoTabSwitcher app before running them.

How each required scenario is covered:

| # | Scenario | Test(s) |
|---|---|---|
| 1 | App starts and detects inactivity | `test_scheduler::test_detects_inactivity_and_counts_down`, `test_idle_monitor::test_real_idle_time_*` |
| 2 | Switching starts after 30 min | `test_scheduler::test_switching_starts_exactly_at_idle_threshold` |
| 3 | Tabs switch every 5 min | `test_scheduler::test_tabs_switch_every_interval_while_idle` |
| 4 | Mouse movement pauses switching | `test_monitoring_service::test_real_input_pauses_switching[mouse]`, `test_browser_e2e::test_full_workflow_*` |
| 5 | Keyboard input pauses switching | `test_monitoring_service::test_real_input_pauses_switching[keyboard]`, `test_idle_monitor::test_keyboard_input_resets_idle_time` |
| 6 | Inactivity timer resets | `test_scheduler::test_idle_timer_resets_after_activity_and_full_threshold_is_required_again` |
| 7 | Last tab wraps to first | `test_browser_e2e::test_switches_tabs_sequentially_and_wraps_to_first[chrome/edge]`, `test_rotates_across_multiple_windows`, `tests/js` |
| 8 | Browser closes unexpectedly | `test_browser_e2e::test_browser_closing_unexpectedly_is_handled[chrome/edge]`, `test_bridge_host_relay::test_full_relay_*` |
| 9 | App paused and restarted | `test_scheduler::test_pause_freezes_switching_and_resume_continues`, `test_stop_resets_session_and_restart_works`, `test_bridge_host_relay::test_app_shutdown_*` |
| 10 | Settings persist after restart | `test_settings_store::test_settings_persist_after_restart` |

**Manual check with short timings:** set Idle threshold = 10 seconds and Switching interval = 5 seconds, press Start Monitoring, then leave the PC alone. Tabs start rotating after 10 s. Moving the mouse stops it at once.

## Build the Windows executable

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1
```

This produces `dist\AutoTabSwitcher\`:

```
AutoTabSwitcher.exe       dashboard (windowed)
AutoTabSwitcherHost.exe   native messaging host (console subsystem: browsers need its stdio)
browser_extension\        load this folder as an unpacked extension
_internal\                shared runtime
```

Copy the whole folder wherever you like and run `AutoTabSwitcher.exe`. It registers `AutoTabSwitcherHost.exe` with every supported browser on first start. The build is defined in [`AutoTabSwitcher.spec`](AutoTabSwitcher.spec).

## Troubleshooting

| Symptom | Fix |
|---|---|
| Popup shows **Native host: Not connected** with "Specified native messaging host not found" | Start the app once, or run `--register-host`, then click **Reconnect** in the popup. |
| Popup shows "Access to the specified native messaging host is forbidden" | The extension ID doesn't match. Load the folder from this repo unchanged: the `key` in `manifest.json` fixes the ID. |
| Popup shows **Desktop app: Not running** | Start AutoTabSwitcher. The host reconnects within ~2 seconds. |
| Firefox: the extension disappears after restarting Firefox | Release Firefox only keeps unsigned add-ons until it restarts. See [Install the browser extension](#install-the-browser-extension) for permanent options. |
| A Chromium browser shows up as "Other Chromium browser" | The host didn't recognise the browser's executable. Switching still works. Pick **All browsers** in Settings. |
| Dashboard says the browser is **Not connected** | Make sure the extension is installed and enabled in that browser. Check the popup status. |
| Dashboard shows "Registered for a different install" | You moved or rebuilt the app. Click **Register native host**. |
| Tabs never rotate | The PC must be idle for the full threshold. Check **Current idle time**. Apps that inject input (remote desktop tools, mouse jigglers, some games) keep resetting it. |
| Another browser window doesn't come to the front | Windows sometimes refuses to let background apps take focus. The tab is still activated inside its window. Use "Current window only" if you rotate one window. |
| Native messaging blocked on a managed PC | Your organisation's browser policy (`NativeMessagingBlocklist` / `NativeMessagingUserLevelHosts`) prevents per-user hosts. Ask your administrator. |
| Something else | Logs: `%LOCALAPPDATA%\AutoTabSwitcher\logs\app.log` (dashboard) and `native_host.log` (host). |

To remove everything: turn off "Start with Windows", run `--unregister-host`, remove the extension, then delete `%APPDATA%\AutoTabSwitcher` and `%LOCALAPPDATA%\AutoTabSwitcher`.

## Privacy and security

* The app reads only the **timestamp** of the last input. It never reads keystrokes, key codes, mouse coordinates or screenshots.
* The extension never reads URLs, titles, page content or history (it has no `tabs` permission). It only uses tab and window IDs and positions.
* All communication is local:
  * browser ⇄ host over stdio;
  * host ⇄ app over `127.0.0.1` only, using a random port and a 256-bit one-time token (`bridge.json`, per user).
  * Only the message types `hello`, `switch_result`, `pong`, `switch_next` and `ping` are relayed.
* Nothing here bypasses workplace monitoring or security controls. It only activates browser tabs.

## Project structure

```
AutoTabSwitcher/
├── app/
│   ├── main.py                    entry point, CLI, single-instance guard
│   ├── application.py             composition root (wires everything together)
│   ├── ui/
│   │   ├── dashboard.py           status, live timers, controls, connections, activity
│   │   ├── settings.py            settings card
│   │   ├── main_window.py         window + system tray
│   │   ├── widgets.py, theme.py, icons.py, formatting.py
│   ├── core/
│   │   ├── idle_monitor.py        GetLastInputInfo via ctypes
│   │   ├── scheduler.py           idle/switch state machine (pure, testable)
│   │   ├── tab_controller.py      dispatches switch commands, tracks results
│   │   ├── browsers.py            supported browsers (ids, names, executables)
│   │   ├── monitoring_service.py  1-second Qt timer gluing the above
│   │   ├── autostart.py           "Start with Windows"
│   │   ├── paths.py, logging_setup.py
│   ├── browser/
│   │   ├── native_messaging.py    wire formats (native messaging + bridge)
│   │   ├── native_host.py         the native messaging host process
│   │   ├── bridge_server.py       localhost bridge inside the GUI
│   │   ├── host_registration.py   manifests + HKCU registry for every browser
│   │   └── process_ancestry.py    which browser launched the host (parent process)
│   └── config/
│       ├── settings.json          shipped defaults
│       └── settings_store.py      settings model + persistence
├── browser_extension/             "Workspace Assistant" MV3 extension for Chromium + Firefox
├── tests/                         pytest suites (+ tests/integration, tests/js)
├── scripts/                       build_exe.ps1, generate_icons.py, capture_screenshots.py
├── assets/                        application icon
├── docs/screenshots/
├── AutoTabSwitcher.spec           PyInstaller build
├── requirements.txt / requirements-dev.txt
└── pytest.ini
```

Screenshots are produced by `python scripts/capture_screenshots.py` (the real dashboard widgets) and by a headless browser for the popup.
# AutoTabSwitcher
