"""AGWPE frame building and sending over asyncio streams."""

import asyncio
import struct

_HEADER = "<B3xBxBx10s10sII"


class AgwpeError(Exception):
    """Could not talk to the AGWPE server."""


def build_frame(
    radio_port: int, call_from: str, call_to: str, path: list[str], info: str
) -> bytes:
    """Build an AGWPE unproto frame: 'V' with a digipeater path, else 'M'."""
    if path:
        kind = ord("V")
        data = bytes([len(path)])
        for digi in path:
            data += digi.encode("ascii").ljust(10, b"\x00")
        data += info.encode("ascii")
    else:
        kind = ord("M")
        data = info.encode("ascii")
    header = struct.pack(
        _HEADER,
        radio_port,
        kind,
        0xF0,
        call_from.encode("ascii"),
        call_to.encode("ascii"),
        len(data),
        0,
    )
    return header + data


async def _session(host: str, port: int, frame: bytes | None, timeout: float) -> None:
    writer = None
    try:
        async with asyncio.timeout(timeout):
            _reader, writer = await asyncio.open_connection(host, port)
            if frame is not None:
                writer.write(frame)
                await writer.drain()
    except (OSError, TimeoutError, ValueError) as err:
        raise AgwpeError(f"{type(err).__name__}: {err}") from err
    finally:
        if writer is not None:
            writer.close()
            try:
                async with asyncio.timeout(1):
                    await writer.wait_closed()
            except OSError, TimeoutError:
                pass


async def send_frame(
    host: str, port: int, frame: bytes, *, timeout: float = 10.0
) -> None:
    """Connect, send one frame, and close."""
    await _session(host, port, frame, timeout)


async def check_connect(host: str, port: int, *, timeout: float = 10.0) -> None:
    """Connect and close."""
    await _session(host, port, None, timeout)
