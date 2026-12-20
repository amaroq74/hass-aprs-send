"""Tests for the AGWPE frame builder and sender."""

import asyncio
from unittest.mock import patch

import pytest

from custom_components.aprs_beacon import agwpe


def test_build_frame_v():
    frame = agwpe.build_frame(0, "N0CALL-13", "APZHAB", ["WIDE1-1", "WIDE2-1"], "!x")
    assert frame == (
        b"\x00\x00\x00\x00"
        b"V\x00"
        b"\xf0\x00"
        b"N0CALL-13\x00"
        b"APZHAB\x00\x00\x00\x00"
        b"\x17\x00\x00\x00"
        b"\x00\x00\x00\x00"
        b"\x02"
        b"WIDE1-1\x00\x00\x00"
        b"WIDE2-1\x00\x00\x00"
        b"!x"
    )


def test_build_frame_m():
    frame = agwpe.build_frame(1, "N0CALL-13", "APZHAB", [], "!x")
    assert frame == (
        b"\x01\x00\x00\x00"
        b"M\x00"
        b"\xf0\x00"
        b"N0CALL-13\x00"
        b"APZHAB\x00\x00\x00\x00"
        b"\x02\x00\x00\x00"
        b"\x00\x00\x00\x00"
        b"!x"
    )


async def _read_to_eof(reader, writer):
    await reader.read()


async def _closed_port(fake_server):
    server = await fake_server(_read_to_eof)
    port = server.port
    await server.close()
    return port


async def test_send_frame_delivers_bytes(fake_server):
    done = asyncio.Event()

    async def handler(reader, writer):
        await reader.read()
        done.set()

    server = await fake_server(handler)
    frame = agwpe.build_frame(0, "N0CALL-13", "APZHAB", ["WIDE1-1"], "!x")
    await agwpe.send_frame("127.0.0.1", server.port, frame)
    await asyncio.wait_for(done.wait(), 1)
    assert server.received == frame


async def test_send_frame_connection_refused(fake_server):
    port = await _closed_port(fake_server)
    with pytest.raises(agwpe.AgwpeError):
        await agwpe.send_frame("127.0.0.1", port, b"x")


async def test_check_connect(fake_server):
    server = await fake_server(_read_to_eof)
    await agwpe.check_connect("127.0.0.1", server.port)
    port = await _closed_port(fake_server)
    with pytest.raises(agwpe.AgwpeError):
        await agwpe.check_connect("127.0.0.1", port)


async def test_check_connect_malformed_host():
    # The test harness blocks DNS, so raise what the resolver raises for "a..b".
    with (
        patch.object(
            asyncio, "open_connection", side_effect=UnicodeError("label empty")
        ),
        pytest.raises(agwpe.AgwpeError),
    ):
        await agwpe.check_connect("a..b", 8000)
