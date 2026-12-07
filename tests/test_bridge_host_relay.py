"""Runs the real native host process against the real Qt bridge server.

The test plays the role of the browser: it writes Chrome-framed messages to
the host's stdin and reads its stdout, exactly as Chrome/Edge do.
"""

from __future__ import annotations

import queue
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from app.browser.native_messaging import read_native_message, write_native_message
from app.core.paths import bridge_runtime_file
from app.core.tab_controller import TabController
from tests.conftest import wait_until

ROOT = Path(__file__).resolve().parents[1]


class HostProcess:
    def __init__(self) -> None:
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "app.browser.native_host", "chrome-extension://test/"],
            cwd=ROOT,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.inbox: "queue.Queue[dict]" = queue.Queue()
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self) -> None:
        try:
            while True:
                message = read_native_message(self.proc.stdout)
                if message is None:
                    return
                self.inbox.put(message)
        except Exception:  # process killed mid-message
            return

    def send(self, message: dict) -> None:
        write_native_message(self.proc.stdin, message)

    def expect(self, app, message_type: str, timeout: float = 10.0, **match) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            app.processEvents()
            try:
                message = self.inbox.get(timeout=0.02)
            except queue.Empty:
                continue
            if message.get("type") == message_type and all(message.get(k) == v for k, v in match.items()):
                return message
        raise AssertionError(f"Host never sent {message_type} {match}")

    def close_stdin(self) -> None:
        self.proc.stdin.close()

    def terminate(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(5)
        for stream in (self.proc.stdout, self.proc.stderr):
            stream.close()
        if not self.proc.stdin.closed:
            self.proc.stdin.close()


@pytest.fixture
def bridge(qt_app):
    from app.browser.bridge_server import BrowserBridgeServer

    server = BrowserBridgeServer(bridge_runtime_file())
    messages: list[tuple[object, dict]] = []
    server.message_received.connect(lambda link, message: messages.append((link, message)))
    server.received = messages
    yield server
    server.stop()


@pytest.fixture
def host():
    process = HostProcess()
    yield process
    process.terminate()


def test_full_relay_extension_to_app_and_back(qt_app, bridge, host):
    assert bridge.start()
    host.expect(qt_app, "host_ready")
    host.expect(qt_app, "app_status", connected=True)
    host.send({"type": "hello", "browser": "chrome", "extensionVersion": "1.0.0"})
    assert wait_until(qt_app, lambda: bridge.connected_browsers() == {"chrome": "1.0.0"})

    controller = TabController(bridge, browsers=["chrome"])
    dispatch = controller.switch_next()
    assert dispatch.sent_to == ["chrome"]
    command = host.expect(qt_app, "switch_next", requestId=dispatch.request_id)
    assert command["scope"] == "all_windows"

    host.send(
        {
            "type": "switch_result",
            "requestId": dispatch.request_id,
            "ok": True,
            "switched": True,
            "tabPosition": 1,
            "tabCount": 3,
            "windowCount": 1,
        }
    )
    assert wait_until(qt_app, lambda: len(bridge.received) == 1)
    link, message = bridge.received[0]
    result = controller.handle_message(link, message)
    assert result.ok and result.tab_position == 1 and result.tab_count == 3

    # Browser closes: host must exit and the app must notice the disconnect.
    host.close_stdin()
    assert host.proc.wait(10) == 0
    assert wait_until(qt_app, lambda: bridge.links() == [])
    assert not controller.switch_next().dispatched


def test_host_waits_for_app_then_connects_and_replays_hello(qt_app, bridge, host):
    host.expect(qt_app, "host_ready")
    host.expect(qt_app, "app_status", connected=False)
    host.send({"type": "hello", "browser": "edge", "extensionVersion": "1.0.0"})
    time.sleep(0.5)
    assert host.proc.poll() is None, "host must keep running while the app is absent"

    assert bridge.start()  # app starts later
    host.expect(qt_app, "app_status", connected=True)
    assert wait_until(qt_app, lambda: "edge" in bridge.connected_browsers())


def test_app_shutdown_is_reported_to_extension_and_host_reconnects(qt_app, bridge, host):
    assert bridge.start()
    host.expect(qt_app, "app_status", connected=True)
    host.send({"type": "hello", "browser": "chrome", "extensionVersion": "1.0.0"})
    assert wait_until(qt_app, lambda: bool(bridge.links()))

    bridge.stop()
    assert not bridge_runtime_file().exists()
    host.expect(qt_app, "app_status", connected=False)
    assert host.proc.poll() is None

    assert bridge.start()  # app restarted: new port and token
    host.expect(qt_app, "app_status", connected=True)
    assert wait_until(qt_app, lambda: "chrome" in bridge.connected_browsers())


def test_host_ignores_disallowed_message_types(qt_app, bridge, host):
    assert bridge.start()
    host.expect(qt_app, "app_status", connected=True)
    host.send({"type": "hello", "browser": "chrome", "extensionVersion": "1.0.0"})
    assert wait_until(qt_app, lambda: bool(bridge.links()))
    host.send({"type": "exfiltrate", "data": "x"})
    host.send({"type": "pong"})
    assert wait_until(qt_app, lambda: len(bridge.received) == 1)
    assert bridge.received[0][1]["type"] == "pong"


def test_bridge_rejects_wrong_token(qt_app, bridge):
    assert bridge.start()
    client = socket.create_connection(("127.0.0.1", bridge.port), timeout=5)
    client.sendall(b'{"type":"auth","token":"wrong"}\n{"type":"hello","browser":"chrome"}\n')
    client.setblocking(False)

    def closed_by_server() -> bool:
        try:
            return client.recv(1) == b""
        except BlockingIOError:
            return False
        except OSError:
            return True

    assert wait_until(qt_app, closed_by_server)
    assert bridge.links() == []
    client.close()


def test_bridge_publishes_endpoint_only_on_localhost(qt_app, bridge):
    import json

    assert bridge.start()
    data = json.loads(bridge_runtime_file().read_text(encoding="utf-8"))
    assert data["port"] == bridge.port
    assert len(data["token"]) == 64
    with pytest.raises(OSError):
        # Not reachable on a non-loopback interface name.
        address = socket.gethostbyname(socket.gethostname())
        if address.startswith("127."):
            pytest.skip("No non-loopback address available")
        socket.create_connection((address, bridge.port), timeout=1).close()


def test_destroying_server_right_after_a_disconnect_is_safe(qt_app):
    """Regression: a server freed while a closed connection awaited cleanup aborted the process."""
    from app.browser.bridge_server import BrowserBridgeServer

    def connect_disconnect_and_drop_server() -> None:
        server = BrowserBridgeServer(bridge_runtime_file())
        assert server.start()
        host = HostProcess()
        try:
            host.expect(qt_app, "app_status", connected=True)
            host.send({"type": "hello", "browser": "chrome", "extensionVersion": "1.0.0"})
            assert wait_until(qt_app, lambda: bool(server.links()))
            host.close_stdin()
            host.proc.wait(10)
            assert wait_until(qt_app, lambda: server.links() == [])
        finally:
            host.terminate()
        server.stop()
        # ``server`` is released here, with no further event processing.

    connect_disconnect_and_drop_server()
    deadline = time.monotonic() + 1.0
    while time.monotonic() < deadline:  # a crash would abort the test process here
        qt_app.processEvents()
        time.sleep(0.02)


def test_unknown_browser_is_accepted_as_other_chromium(qt_app, bridge, host):
    assert bridge.start()
    host.expect(qt_app, "app_status", connected=True)
    host.send({"type": "hello", "browser": "some-new-browser", "extensionVersion": "1.1.0"})
    assert wait_until(qt_app, lambda: bridge.connected_browsers() == {"chromium": "1.1.0"})
