"""Local TCP bridge between the GUI and native host processes.

The server listens on 127.0.0.1 with an OS-assigned port and a random token,
both published in ``bridge.json`` for the native host to read. A connecting
host must send ``{"type": "auth", "token": ...}`` first, otherwise it is
disconnected. Everything runs on the Qt event loop - no blocking calls.
"""

from __future__ import annotations

import hmac
import itertools
import json
import logging
import os
import secrets
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QHostAddress, QTcpServer, QTcpSocket

from app.browser.native_messaging import (
    PROTOCOL_VERSION,
    BridgeLineBuffer,
    ProtocolError,
    encode_bridge_line,
)
from app.core.browsers import SUPPORTED_BROWSERS, normalize_browser_id

logger = logging.getLogger(__name__)

AUTH_TIMEOUT_MS = 5000
_link_counter = itertools.count(1)


class BrowserConnection(QObject):
    """One native host connection (i.e. one browser instance).

    Connections are owned by Python (no Qt parent, never ``deleteLater``): the
    server drops its reference on a later event-loop turn, once the socket has
    finished emitting its signals. Mixing Qt parent ownership with a pending
    ``deleteLater`` on a Python subclass aborted the process when the parent was
    destroyed first (reproduced and covered by the test-suite).
    """

    message_received = Signal(object, dict)
    identified = Signal(object)
    closed = Signal(object)

    def __init__(self, socket: QTcpSocket, token: str, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._socket = socket
        self._socket.setParent(self)
        self._token = token
        self._buffer = BridgeLineBuffer()
        self._authenticated = False
        self._closed = False
        self._link_id = f"link-{next(_link_counter)}"
        self._browser: Optional[str] = None
        self._extension_version: Optional[str] = None
        self._host_pid: Optional[int] = None
        self._socket.readyRead.connect(self._on_ready_read)
        self._socket.disconnected.connect(self._on_disconnected)
        self._socket.errorOccurred.connect(self._on_error)
        # A child timer dies with the connection, so it can never fire on a deleted object.
        self._auth_timer = QTimer(self)
        self._auth_timer.setSingleShot(True)
        self._auth_timer.timeout.connect(self._enforce_auth_timeout)
        self._auth_timer.start(AUTH_TIMEOUT_MS)

    @property
    def link_id(self) -> str:
        return self._link_id

    @property
    def browser(self) -> Optional[str]:
        return self._browser

    @property
    def extension_version(self) -> Optional[str]:
        return self._extension_version

    @property
    def is_ready(self) -> bool:
        return self._authenticated and self._browser is not None and not self._closed

    def send(self, message: dict) -> bool:
        if not self._authenticated or self._closed:
            return False
        if self._socket.state() != QTcpSocket.SocketState.ConnectedState:
            return False
        data = encode_bridge_line(message)
        return self._socket.write(data) == len(data)

    def close(self) -> None:
        if not self._closed:
            self._socket.abort()
            self._mark_closed()

    def dispose(self) -> None:
        """Detach all signal connections once the connection is finished."""
        for signal in (self.message_received, self.identified, self.closed):
            try:
                signal.disconnect()
            except (RuntimeError, TypeError):
                pass  # nothing connected

    def _on_ready_read(self) -> None:
        data = bytes(self._socket.readAll().data())
        try:
            messages = self._buffer.feed(data)
        except ProtocolError as error:
            logger.warning("%s sent invalid data (%s); closing", self._link_id, error)
            self.close()
            return
        for message in messages:
            if self._closed:
                return
            self._handle_message(message)

    def _handle_message(self, message: dict) -> None:
        if not self._authenticated:
            token = str(message.get("token", ""))
            if message.get("type") == "auth" and hmac.compare_digest(token, self._token):
                self._authenticated = True
                self._auth_timer.stop()
                self._host_pid = message.get("hostPid")
                logger.info("%s authenticated (native host pid %s)", self._link_id, self._host_pid)
            else:
                logger.warning("%s failed authentication; closing", self._link_id)
                self.close()
            return

        if message.get("type") == "hello":
            reported = message.get("browser")
            browser = normalize_browser_id(reported)
            if reported not in SUPPORTED_BROWSERS:
                logger.info("%s reported unknown browser %r; treating as %s", self._link_id, reported, browser)
            first_hello = self._browser is None
            self._browser = browser
            self._extension_version = str(message.get("extensionVersion") or "")
            logger.info(
                "%s identified as %s (extension %s)", self._link_id, browser, self._extension_version
            )
            if first_hello:
                self.identified.emit(self)
            return
        self.message_received.emit(self, message)

    def _enforce_auth_timeout(self) -> None:
        if not self._authenticated and not self._closed:
            logger.warning("%s did not authenticate in time; closing", self._link_id)
            self.close()

    def _on_error(self, error: QTcpSocket.SocketError) -> None:
        if error != QTcpSocket.SocketError.RemoteHostClosedError:
            logger.info("%s socket error: %s", self._link_id, self._socket.errorString())

    def _on_disconnected(self) -> None:
        self._mark_closed()

    def _mark_closed(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._auth_timer.stop()
        logger.info("%s (%s) disconnected", self._link_id, self._browser or "unidentified")
        self.closed.emit(self)


class BrowserBridgeServer(QObject):
    """Accepts native host connections and exposes the identified browsers."""

    links_changed = Signal()
    message_received = Signal(object, dict)
    link_closed = Signal(str)

    def __init__(self, runtime_file: Path, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._runtime_file = runtime_file
        self._server = QTcpServer(self)
        self._server.newConnection.connect(self._on_new_connection)
        self._token = ""
        self._connections: list[BrowserConnection] = []
        self._retired: list[BrowserConnection] = []
        self._release_timer = QTimer(self)  # child: dies with the server
        self._release_timer.setSingleShot(True)
        self._release_timer.setInterval(0)
        self._release_timer.timeout.connect(self._release_retired)

    @property
    def port(self) -> int:
        return int(self._server.serverPort())

    @property
    def is_listening(self) -> bool:
        return self._server.isListening()

    def start(self) -> bool:
        if self._server.isListening():
            return True
        if not self._server.listen(QHostAddress(QHostAddress.SpecialAddress.LocalHost), 0):
            logger.error("Bridge server could not listen: %s", self._server.errorString())
            return False
        self._token = secrets.token_hex(32)
        try:
            self._write_runtime_file()
        except OSError as error:
            logger.error("Could not publish bridge endpoint: %s", error)
            self._server.close()
            return False
        logger.info("Bridge server listening on 127.0.0.1:%s", self.port)
        return True

    def stop(self) -> None:
        for connection in list(self._connections):
            connection.close()
        self._connections.clear()
        self._release_retired()
        if self._server.isListening():
            self._server.close()
            logger.info("Bridge server stopped")
        self._remove_runtime_file()

    def links(self) -> list[BrowserConnection]:
        return [connection for connection in self._connections if connection.is_ready]

    def connected_browsers(self) -> dict[str, str]:
        """Map of browser -> extension version for every identified connection."""
        return {link.browser: link.extension_version or "" for link in self.links() if link.browser}

    def broadcast(self, message: dict) -> int:
        return sum(1 for link in self.links() if link.send(message))

    # ------------------------------------------------------------------ internals
    def _on_new_connection(self) -> None:
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            if socket is None:
                break
            connection = BrowserConnection(socket, self._token)
            connection.identified.connect(self._on_connection_identified)
            connection.message_received.connect(self.message_received)
            connection.closed.connect(self._on_connection_closed)
            self._connections.append(connection)
            logger.info("Native host connected as %s", connection.link_id)

    def _on_connection_closed(self, connection: BrowserConnection) -> None:
        was_ready = connection.browser is not None
        if connection in self._connections:
            self._connections.remove(connection)
        # Still inside the socket's own signal: keep the object alive until the
        # next event-loop turn, then let Python release it.
        self._retired.append(connection)
        self._release_timer.start()
        self.link_closed.emit(connection.link_id)
        if was_ready:
            self.links_changed.emit()

    def _on_connection_identified(self, _connection: BrowserConnection) -> None:
        self.links_changed.emit()

    def _release_retired(self) -> None:
        retired, self._retired = self._retired, []
        for connection in retired:
            connection.dispose()

    def _write_runtime_file(self) -> None:
        self._runtime_file.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "port": self.port,
            "token": self._token,
            "pid": os.getpid(),
            "protocol": PROTOCOL_VERSION,
        }
        temp_path = self._runtime_file.with_suffix(".tmp")
        temp_path.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(temp_path, self._runtime_file)

    def _remove_runtime_file(self) -> None:
        try:
            data = json.loads(self._runtime_file.read_text(encoding="utf-8"))
            if data.get("pid") != os.getpid():
                return  # belongs to another instance; leave it alone
            self._runtime_file.unlink()
        except (OSError, ValueError):
            pass
