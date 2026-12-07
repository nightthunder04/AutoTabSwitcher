"""Wire formats used between the extension, the native host and the GUI.

* Browser <-> native host: Chrome Native Messaging framing - each message is a
  UTF-8 JSON document preceded by its length as a 32-bit little-endian integer.
* Native host <-> GUI: newline-delimited JSON over a localhost TCP socket.

Standard library only (imported by the native host process).
"""

from __future__ import annotations

import json
import struct
from typing import Any, BinaryIO, Optional

PROTOCOL_VERSION = 1

# Chrome limits messages *to* the browser to 1 MB; ours are tiny.
MAX_NATIVE_MESSAGE_BYTES = 1024 * 1024
MAX_BRIDGE_LINE_BYTES = 64 * 1024

_LENGTH_PREFIX = struct.Struct("<I")


class ProtocolError(ValueError):
    """Raised when a peer sends malformed data."""


# --------------------------------------------------------------------------- native messaging
def encode_native_message(message: dict[str, Any]) -> bytes:
    payload = json.dumps(message, separators=(",", ":")).encode("utf-8")
    if len(payload) > MAX_NATIVE_MESSAGE_BYTES:
        raise ProtocolError(f"Native message too large: {len(payload)} bytes")
    return _LENGTH_PREFIX.pack(len(payload)) + payload


def read_native_message(stream: BinaryIO) -> Optional[dict[str, Any]]:
    """Read one message; return None on a clean end-of-stream (browser disconnected)."""
    header = _read_exact(stream, _LENGTH_PREFIX.size)
    if header is None:
        return None
    (length,) = _LENGTH_PREFIX.unpack(header)
    if length > MAX_NATIVE_MESSAGE_BYTES:
        raise ProtocolError(f"Native message length {length} exceeds limit")
    payload = _read_exact(stream, length)
    if payload is None:
        raise ProtocolError("Stream ended in the middle of a message")
    return _decode_object(payload)


def write_native_message(stream: BinaryIO, message: dict[str, Any]) -> None:
    stream.write(encode_native_message(message))
    stream.flush()


def _read_exact(stream: BinaryIO, size: int) -> Optional[bytes]:
    if size == 0:
        return b""
    chunks: list[bytes] = []
    remaining = size
    while remaining:
        chunk = stream.read(remaining)
        if not chunk:
            if not chunks:
                return None
            raise ProtocolError("Unexpected end of stream")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


# --------------------------------------------------------------------------- local bridge
def encode_bridge_line(message: dict[str, Any]) -> bytes:
    return json.dumps(message, separators=(",", ":")).encode("utf-8") + b"\n"


def decode_bridge_line(line: bytes) -> dict[str, Any]:
    return _decode_object(line.strip())


class BridgeLineBuffer:
    """Accumulates socket data and yields complete newline-delimited messages."""

    def __init__(self, max_line_bytes: int = MAX_BRIDGE_LINE_BYTES) -> None:
        self._buffer = bytearray()
        self._max = max_line_bytes

    def feed(self, data: bytes) -> list[dict[str, Any]]:
        self._buffer.extend(data)
        messages: list[dict[str, Any]] = []
        while True:
            newline = self._buffer.find(b"\n")
            if newline < 0:
                break
            line = bytes(self._buffer[:newline])
            del self._buffer[: newline + 1]
            if line.strip():
                messages.append(decode_bridge_line(line))
        if len(self._buffer) > self._max:
            self._buffer.clear()
            raise ProtocolError("Bridge line exceeds maximum length")
        return messages


def _decode_object(payload: bytes) -> dict[str, Any]:
    try:
        value = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ProtocolError(f"Invalid JSON message: {error}") from error
    if not isinstance(value, dict):
        raise ProtocolError("Message must be a JSON object")
    return value
