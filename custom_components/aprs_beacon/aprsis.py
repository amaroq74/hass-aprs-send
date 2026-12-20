"""APRS-IS login and packet sending over asyncio streams."""

import asyncio

from .aprs import passcode

SOFTWARE = "HomeAssistant-aprs_beacon 0.1.0"


class AprsIsError(Exception):
    """Could not talk to the APRS-IS server."""


class AprsIsLoginError(AprsIsError):
    """The server did not verify the login."""


async def _session(
    host: str, port: int, callsign: str, line: str | None, timeout: float
) -> None:
    writer = None
    try:
        async with asyncio.timeout(timeout):
            reader, writer = await asyncio.open_connection(host, port)
            writer.write(
                f"user {callsign} pass {passcode(callsign)} vers {SOFTWARE}\r\n".encode()
            )
            await writer.drain()
            while True:
                raw = await reader.readline()
                if not raw:
                    raise AprsIsError("connection closed before login response")
                text = raw.decode("ascii", "replace").strip()
                if text.startswith("# logresp"):
                    break
            if " verified" not in text or "unverified" in text:
                raise AprsIsLoginError(f"login not verified: {text}")
            if line is not None:
                writer.write(f"{line}\r\n".encode())
                await writer.drain()
    except (OSError, TimeoutError, ValueError) as err:
        raise AprsIsError(f"{type(err).__name__}: {err}") from err
    finally:
        if writer is not None:
            writer.close()
            try:
                async with asyncio.timeout(1):
                    await writer.wait_closed()
            except OSError, TimeoutError:
                pass


async def check_login(
    host: str, port: int, callsign: str, *, timeout: float = 15.0
) -> None:
    """Connect, log in, and close."""
    await _session(host, port, callsign, None, timeout)


async def send_packet(
    host: str, port: int, callsign: str, line: str, *, timeout: float = 15.0
) -> None:
    """Connect, log in, send one packet line, and close."""
    await _session(host, port, callsign, line, timeout)
