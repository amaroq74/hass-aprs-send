"""Tests for the APRS-IS sender."""

import asyncio
import time

import pytest

from custom_components.aprs_beacon import aprsis
from custom_components.aprs_beacon.aprs import aprs_is_line

CALL = "N0CALL-13"
LOGIN = b"user N0CALL-13 pass 13023 vers HomeAssistant-aprs_beacon 0.1.0\r\n"
VERIFIED = "# logresp N0CALL-13 verified, server T2TEST\r\n"
UNVERIFIED = "# logresp N0CALL-13 unverified, server T2TEST\r\n"


def _server_replying(reply, eof_flag=None):
    async def handler(reader, writer):
        writer.write(b"# aprsc 2.1.19 test\r\n")
        await writer.drain()
        await reader.readline()
        writer.write(reply.encode())
        await writer.drain()
        # Read until the client closes.
        await reader.read()
        if eof_flag is not None:
            eof_flag.set()

    return handler


async def test_send_packet_verified(fake_server):
    eof = asyncio.Event()
    server = await fake_server(_server_replying(VERIFIED, eof))
    line = aprs_is_line("N0CALL-13", "APZHAB", "!x")
    await aprsis.send_packet("127.0.0.1", server.port, CALL, line)
    await asyncio.wait_for(eof.wait(), 1)
    assert server.received == LOGIN + b"N0CALL-13>APZHAB,TCPIP*:!x\r\n"


async def test_send_packet_unverified(fake_server):
    eof = asyncio.Event()
    server = await fake_server(_server_replying(UNVERIFIED, eof))
    with pytest.raises(aprsis.AprsIsLoginError):
        await aprsis.send_packet("127.0.0.1", server.port, CALL, "x")
    await asyncio.wait_for(eof.wait(), 1)
    assert server.received == LOGIN


async def test_check_login_verified(fake_server):
    eof = asyncio.Event()
    server = await fake_server(_server_replying(VERIFIED, eof))
    await aprsis.check_login("127.0.0.1", server.port, CALL)
    await asyncio.wait_for(eof.wait(), 1)
    assert server.received == LOGIN


async def test_check_login_unverified(fake_server):
    server = await fake_server(_server_replying(UNVERIFIED))
    with pytest.raises(aprsis.AprsIsLoginError):
        await aprsis.check_login("127.0.0.1", server.port, CALL)


async def test_server_closes_before_logresp(fake_server):
    async def handler(reader, writer):
        writer.write(b"# aprsc 2.1.19 test\r\n")
        await writer.drain()
        writer.close()

    server = await fake_server(handler)
    with pytest.raises(aprsis.AprsIsError) as err:
        await aprsis.check_login("127.0.0.1", server.port, CALL)
    assert not isinstance(err.value, aprsis.AprsIsLoginError)


async def test_server_silent_times_out(fake_server):
    async def handler(reader, writer):
        await reader.read()

    server = await fake_server(handler)
    start = time.monotonic()
    with pytest.raises(aprsis.AprsIsError):
        await aprsis.check_login("127.0.0.1", server.port, CALL, timeout=0.2)
    assert time.monotonic() - start < 1


async def test_connection_refused(fake_server):
    async def handler(reader, writer):
        pass

    server = await fake_server(handler)
    port = server.port
    await server.close()
    with pytest.raises(aprsis.AprsIsError):
        await aprsis.check_login("127.0.0.1", port, CALL)


async def test_overlong_line_is_error(fake_server):
    async def handler(reader, writer):
        writer.write(b"x" * 70000)
        await writer.drain()
        await reader.read()

    server = await fake_server(handler)
    with pytest.raises(aprsis.AprsIsError):
        await aprsis.check_login("127.0.0.1", server.port, CALL)
