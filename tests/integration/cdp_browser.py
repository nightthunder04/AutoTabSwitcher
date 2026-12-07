"""Launches a real Chrome/Edge with a throw-away profile and drives it over the
DevTools protocol (``--remote-debugging-pipe``), which is the supported way to
load an unpacked extension automatically in current branded Chrome builds.

Used only by the browser end-to-end tests.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Optional

BROWSER_EXECUTABLES = {
    "chrome": [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    ],
    "edge": [
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
    ],
}

WINDOW_STATE_SCRIPT = """
(async () => {
  const windows = await chrome.windows.getAll({ populate: true, windowTypes: ["normal"] });
  return JSON.stringify(windows.map((w) => ({
    id: w.id,
    focused: w.focused,
    tabs: w.tabs.map((t) => ({ id: t.id, index: t.index, active: t.active })),
  })));
})()
"""


def find_browser(browser: str) -> Optional[Path]:
    for candidate in BROWSER_EXECUTABLES[browser]:
        if candidate.is_file():
            return candidate
    return None


class CdpError(RuntimeError):
    pass


class CdpBrowser:
    def __init__(self, browser: str, headless: bool = True) -> None:
        if sys.platform != "win32":
            raise OSError("Windows only")
        import msvcrt

        executable = find_browser(browser)
        if executable is None:
            raise FileNotFoundError(f"{browser} is not installed")
        self.browser = browser
        self.profile_dir = tempfile.mkdtemp(prefix=f"ats-{browser}-")
        to_browser_read, self._to_browser_write = os.pipe()
        self._from_browser_read, from_browser_write = os.pipe()
        read_handle = msvcrt.get_osfhandle(to_browser_read)
        write_handle = msvcrt.get_osfhandle(from_browser_write)
        os.set_handle_inheritable(read_handle, True)
        os.set_handle_inheritable(write_handle, True)
        startup = subprocess.STARTUPINFO()
        startup.lpAttributeList = {"handle_list": [read_handle, write_handle]}
        args = [
            str(executable),
            f"--user-data-dir={self.profile_dir}",
            "--remote-debugging-pipe",
            f"--remote-debugging-io-pipes={read_handle},{write_handle}",
            "--enable-unsafe-extension-debugging",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-features=msEdgeFRE,EdgeEnclave",
            "about:blank",
        ]
        if headless:
            args.insert(1, "--headless=new")
        self.process = subprocess.Popen(args, startupinfo=startup, close_fds=True)
        os.close(to_browser_read)
        os.close(from_browser_write)

        self._buffer = b""
        self._responses: dict[int, dict] = {}
        self._condition = threading.Condition()
        self._next_id = 0
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self.extension_id: Optional[str] = None

    # ------------------------------------------------------------------ protocol
    def _read_loop(self) -> None:
        while True:
            try:
                data = os.read(self._from_browser_read, 65536)
            except OSError:
                return
            if not data:
                return
            self._buffer += data
            while b"\0" in self._buffer:
                raw, self._buffer = self._buffer.split(b"\0", 1)
                message = json.loads(raw)
                if "id" in message:
                    with self._condition:
                        self._responses[message["id"]] = message
                        self._condition.notify_all()

    def call(self, method: str, params: Optional[dict] = None, session_id: Optional[str] = None, timeout: float = 20.0) -> dict:
        self._next_id += 1
        message_id = self._next_id
        message: dict[str, Any] = {"id": message_id, "method": method, "params": params or {}}
        if session_id:
            message["sessionId"] = session_id
        os.write(self._to_browser_write, json.dumps(message).encode("utf-8") + b"\0")
        deadline = time.monotonic() + timeout
        with self._condition:
            while message_id not in self._responses:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CdpError(f"Timed out waiting for {method}")
                self._condition.wait(remaining)
            response = self._responses.pop(message_id)
        if "error" in response:
            raise CdpError(f"{method} failed: {response['error']}")
        return response.get("result", {})

    # ------------------------------------------------------------------ helpers
    def version(self) -> str:
        return self.call("Browser.getVersion")["product"]

    def load_extension(self, path: Path) -> str:
        self.extension_id = self.call("Extensions.loadUnpacked", {"path": str(path)})["id"]
        # The service worker needs a moment to start; wait until it answers.
        self.evaluate_in_extension("1 + 1", attempts=10)
        return self.extension_id

    def open_tab(self, url: str, new_window: bool = False) -> str:
        return self.call("Target.createTarget", {"url": url, "newWindow": new_window})["targetId"]

    def _extension_worker_session(self) -> str:
        targets = self.call("Target.getTargets")["targetInfos"]
        prefix = f"chrome-extension://{self.extension_id}/"
        for target in targets:
            if target["type"] == "service_worker" and target["url"].startswith(prefix):
                result = self.call("Target.attachToTarget", {"targetId": target["targetId"], "flatten": True})
                return result["sessionId"]
        raise CdpError("Extension service worker not found")

    def evaluate_in_extension(self, expression: str, attempts: int = 3) -> Any:
        """Evaluate in the extension's service worker, re-attaching if it was (re)starting."""
        last_error: Optional[CdpError] = None
        for _ in range(attempts):
            try:
                return self._evaluate_once(expression)
            except CdpError as error:
                last_error = error
                time.sleep(0.5)
        raise last_error or CdpError("Evaluation failed")

    def _evaluate_once(self, expression: str) -> Any:
        session = self._extension_worker_session()
        try:
            result = self.call(
                "Runtime.evaluate",
                {"expression": expression, "awaitPromise": True, "returnByValue": True},
                session_id=session,
                timeout=5,
            )
        finally:
            try:
                self.call("Target.detachFromTarget", {"sessionId": session}, timeout=5)
            except CdpError:
                pass
        if "exceptionDetails" in result:
            raise CdpError(f"Evaluation failed: {result['exceptionDetails']}")
        return result["result"].get("value")

    def window_state(self) -> list[dict]:
        """Independent view of windows/tabs, read through the browser's own APIs."""
        return json.loads(self.evaluate_in_extension(WINDOW_STATE_SCRIPT))

    def active_tab_ids(self) -> list[int]:
        return [tab["id"] for window in self.window_state() for tab in window["tabs"] if tab["active"]]

    def kill(self) -> None:
        """Simulate the browser closing unexpectedly."""
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait(15)

    def close(self) -> None:
        if self.process.poll() is None:
            try:
                self.call("Browser.close", timeout=5)
                self.process.wait(15)
            except (CdpError, OSError, subprocess.TimeoutExpired):
                self.kill()
        for fd in (self._to_browser_write, self._from_browser_read):
            try:
                os.close(fd)
            except OSError:
                pass
        shutil.rmtree(self.profile_dir, ignore_errors=True)
