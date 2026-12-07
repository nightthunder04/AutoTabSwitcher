"""Native messaging host: relays messages between the browser extension and the GUI.

The browser (Chrome, Edge, Firefox, Brave, Opera, ...) starts this process
when the Workspace Assistant extension calls ``runtime.connectNative``. It talks to the browser over stdin/stdout
(length-prefixed JSON) and to the AutoTabSwitcher GUI over a localhost TCP
connection whose port and one-time token the GUI publishes in
``%LOCALAPPDATA%\\AutoTabSwitcher\\bridge.json``.

When the GUI is not running the host keeps the browser connection open and
quietly retries, so the extension never has to deal with a missing app.
The process exits as soon as the browser closes stdin.

Standard library only - keep Qt out of this process.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import sys
import threading
from pathlib import Path
from typing import Any, BinaryIO, Optional

if __package__ in (None, ""):  # executed as a script / frozen entry point
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.browser.native_messaging import (  # noqa: E402
    PROTOCOL_VERSION,
    BridgeLineBuffer,
    ProtocolError,
    encode_bridge_line,
    read_native_message,
    write_native_message,
)
from app.core.paths import bridge_runtime_file  # noqa: E402

logger = logging.getLogger("native_host")

APP_RETRY_INTERVAL_SECONDS = 2.0
APP_CONNECT_TIMEOUT_SECONDS = 3.0

# Only these message types may cross the bridge in each direction.
BROWSER_TO_APP_TYPES = frozenset({"hello", "switch_result", "pong"})
APP_TO_BROWSER_TYPES = frozenset({"switch_next", "ping"})


def read_bridge_endpoint(runtime_file: Path) -> Optional[tuple[int, str]]:
    """Return (port, token) published by the GUI, or None if it is not running."""
    try:
        data = json.loads(runtime_file.read_text(encoding="utf-8"))
        port = int(data["port"])
        token = str(data["token"])
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as error:
        logger.warning("Unreadable bridge runtime file %s: %s", runtime_file, error)
        return None
    if not 0 < port < 65536 or not token:
        return None
    return port, token


class NativeHost:
    def __init__(
        self,
        browser_in: BinaryIO,
        browser_out: BinaryIO,
        runtime_file: Path,
        retry_interval: float = APP_RETRY_INTERVAL_SECONDS,
        launching_browser: Optional[str] = None,
    ) -> None:
        self._browser_in = browser_in
        # Browser identified from the parent process; more reliable than the
        # extension's own guess (Opera/Vivaldi/Brave look like Chrome to it).
        self._launching_browser = launching_browser
        self._browser_out = browser_out
        self._runtime_file = runtime_file
        self._retry_interval = retry_interval
        self._browser_lock = threading.Lock()
        self._app_lock = threading.Lock()
        self._app_socket: Optional[socket.socket] = None
        self._extension_hello: Optional[dict[str, Any]] = None
        self._stopping = threading.Event()

    # ------------------------------------------------------------------ lifecycle
    def run(self) -> int:
        logger.info("Native host started")
        self._send_to_browser({"type": "host_ready", "protocol": PROTOCOL_VERSION, "pid": os.getpid()})
        self._send_to_browser({"type": "app_status", "connected": False})
        app_thread = threading.Thread(target=self._app_connection_loop, name="app-link", daemon=True)
        app_thread.start()
        exit_code = 0
        try:
            while True:
                message = read_native_message(self._browser_in)
                if message is None:
                    logger.info("Browser closed the connection")
                    break
                self._handle_browser_message(message)
        except ProtocolError as error:
            logger.error("Invalid data from browser: %s", error)
            exit_code = 1
        except OSError as error:
            logger.info("Browser pipe closed: %s", error)
        finally:
            self.shutdown()
        return exit_code

    def shutdown(self) -> None:
        self._stopping.set()
        with self._app_lock:
            self._close_app_socket_locked()

    # ------------------------------------------------------------------ browser side
    def _send_to_browser(self, message: dict[str, Any]) -> bool:
        with self._browser_lock:
            try:
                write_native_message(self._browser_out, message)
                return True
            except (OSError, ValueError) as error:
                logger.warning("Could not write to browser: %s", error)
                return False

    def _handle_browser_message(self, message: dict[str, Any]) -> None:
        message_type = message.get("type")
        if message_type == "hello":
            logger.info(
                "Extension hello: browser=%s (process: %s) version=%s",
                message.get("browser"),
                self._launching_browser or "unknown",
                message.get("extensionVersion"),
            )
            if self._launching_browser:
                message = {**message, "browser": self._launching_browser}
        if message_type not in BROWSER_TO_APP_TYPES:
            logger.debug("Ignoring browser message of type %r", message_type)
            return
        with self._app_lock:
            if message_type == "hello":
                self._extension_hello = message
            if self._app_socket is None:
                if message_type != "hello":
                    logger.info("App not connected; dropped %s message", message_type)
                return
            self._send_to_app_locked(message)

    # ------------------------------------------------------------------ app side
    def _app_connection_loop(self) -> None:
        while not self._stopping.is_set():
            endpoint = read_bridge_endpoint(self._runtime_file)
            if endpoint is not None:
                self._serve_app_connection(*endpoint)
            self._stopping.wait(self._retry_interval)

    def _serve_app_connection(self, port: int, token: str) -> None:
        try:
            sock = socket.create_connection(("127.0.0.1", port), timeout=APP_CONNECT_TIMEOUT_SECONDS)
        except OSError as error:
            logger.debug("App not reachable on port %s: %s", port, error)
            return
        sock.settimeout(None)
        with self._app_lock:
            self._app_socket = sock
            auth = {"type": "auth", "token": token, "protocol": PROTOCOL_VERSION, "hostPid": os.getpid()}
            if not self._send_to_app_locked(auth):
                return
            if self._extension_hello is not None:
                self._send_to_app_locked(self._extension_hello)
        logger.info("Connected to AutoTabSwitcher app on port %s", port)
        self._send_to_browser({"type": "app_status", "connected": True})

        buffer = BridgeLineBuffer()
        try:
            while not self._stopping.is_set():
                data = sock.recv(4096)
                if not data:
                    break
                for message in buffer.feed(data):
                    if message.get("type") in APP_TO_BROWSER_TYPES:
                        self._send_to_browser(message)
                    else:
                        logger.debug("Ignoring app message of type %r", message.get("type"))
        except (OSError, ProtocolError) as error:
            logger.info("App connection lost: %s", error)
        finally:
            with self._app_lock:
                if self._app_socket is sock:
                    self._close_app_socket_locked()
        if not self._stopping.is_set():
            logger.info("Disconnected from AutoTabSwitcher app")
            self._send_to_browser({"type": "app_status", "connected": False})

    def _send_to_app_locked(self, message: dict[str, Any]) -> bool:
        if self._app_socket is None:
            return False
        try:
            self._app_socket.sendall(encode_bridge_line(message))
            return True
        except OSError as error:
            logger.info("Could not write to app: %s", error)
            self._close_app_socket_locked()
            return False

    def _close_app_socket_locked(self) -> None:
        if self._app_socket is not None:
            try:
                self._app_socket.close()
            except OSError:
                pass
            self._app_socket = None


def _use_binary_stdio() -> None:
    if sys.platform == "win32":
        import msvcrt

        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
        msvcrt.setmode(sys.stdout.fileno(), os.O_BINARY)


def main() -> int:
    from app.core.logging_setup import configure_logging

    configure_logging("native_host.log", console=False)
    logger.info("Launched with arguments: %s", sys.argv[1:])
    if sys.stdin is None or sys.stdout is None:
        logger.error("Native host requires stdin/stdout pipes from the browser")
        return 1
    _use_binary_stdio()
    from app.browser.process_ancestry import detect_launching_browser

    host = NativeHost(
        sys.stdin.buffer,
        sys.stdout.buffer,
        bridge_runtime_file(),
        launching_browser=detect_launching_browser(),
    )
    return host.run()


if __name__ == "__main__":
    sys.exit(main())
