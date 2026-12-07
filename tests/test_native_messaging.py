"""Wire-format encoding/decoding."""

from __future__ import annotations

import io
import struct

import pytest

from app.browser.native_messaging import (
    MAX_NATIVE_MESSAGE_BYTES,
    BridgeLineBuffer,
    ProtocolError,
    encode_bridge_line,
    encode_native_message,
    read_native_message,
)


def test_native_message_round_trip():
    stream = io.BytesIO(encode_native_message({"type": "hello", "browser": "chrome"}) * 2)
    assert read_native_message(stream) == {"type": "hello", "browser": "chrome"}
    assert read_native_message(stream) == {"type": "hello", "browser": "chrome"}
    assert read_native_message(stream) is None  # clean EOF


def test_native_message_uses_little_endian_length_prefix():
    data = encode_native_message({"a": 1})
    (length,) = struct.unpack("<I", data[:4])
    assert length == len(data) - 4


def test_truncated_native_message_raises():
    data = encode_native_message({"type": "x"})[:-2]
    with pytest.raises(ProtocolError):
        read_native_message(io.BytesIO(data))


def test_oversized_length_rejected():
    with pytest.raises(ProtocolError):
        read_native_message(io.BytesIO(struct.pack("<I", MAX_NATIVE_MESSAGE_BYTES + 1)))


def test_non_object_json_rejected():
    payload = b"[1,2]"
    with pytest.raises(ProtocolError):
        read_native_message(io.BytesIO(struct.pack("<I", len(payload)) + payload))


def test_bridge_buffer_handles_split_and_joined_lines():
    buffer = BridgeLineBuffer()
    data = encode_bridge_line({"n": 1}) + encode_bridge_line({"n": 2})
    assert buffer.feed(data[:5]) == []
    assert buffer.feed(data[5:]) == [{"n": 1}, {"n": 2}]


def test_bridge_buffer_rejects_runaway_line():
    buffer = BridgeLineBuffer(max_line_bytes=16)
    with pytest.raises(ProtocolError):
        buffer.feed(b"x" * 32)
