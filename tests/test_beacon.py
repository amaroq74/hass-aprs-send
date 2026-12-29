"""Tests for the beacon scheduler."""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.aprs_beacon.agwpe import AgwpeError
from custom_components.aprs_beacon.aprsis import AprsIsError, AprsIsLoginError
from custom_components.aprs_beacon.beacon import Beaconer, ScheduleError, rf_every
from custom_components.aprs_beacon.const import (
    CONF_AGW_HOST,
    CONF_INTERVAL,
    CONF_IS_HOST,
    CONF_IS_PORT,
)

from .conftest import DEFAULT_OPTIONS, set_weather

MODULE = "custom_components.aprs_beacon.beacon"


@pytest.fixture
def senders():
    with (
        patch(f"{MODULE}.send_packet", new=AsyncMock()) as packet,
        patch(f"{MODULE}.send_frame", new=AsyncMock()) as frame,
    ):
        yield packet, frame


def test_rf_every():
    assert rf_every(300, "period", 1200, 0) == 4
    assert rf_every(300, "count", 0, 2) == 2
    assert rf_every(600, "count", 0, 1) == 1
    with pytest.raises(ScheduleError) as err:
        rf_every(300, "period", 1000, 0)
    assert err.value.error_key == "rf_period_not_multiple"
    with pytest.raises(ScheduleError) as err:
        rf_every(300, "count", 0, 1)
    assert err.value.error_key == "rf_too_frequent"


async def test_every_nth_tick_is_rf(hass, senders):
    packet, frame = senders
    set_weather(hass)
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS)
    beaconer.rf_enabled = True
    for tick in range(1, 9):
        packet_before, frame_before = packet.await_count, frame.await_count
        await beaconer.async_tick()
        sent_packet = packet.await_count - packet_before
        sent_frame = frame.await_count - frame_before
        assert sent_packet + sent_frame == 1
        assert sent_frame == (1 if tick % 4 == 0 else 0)
    assert frame.await_count == 2
    assert packet.await_count == 6
    assert beaconer.last.method == "rf"
    assert not beaconer.last.fallback


async def test_switch_off_never_sends_rf(hass, senders):
    packet, frame = senders
    set_weather(hass)
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS)
    assert beaconer.rf_enabled is False
    for _ in range(8):
        await beaconer.async_tick()
    assert frame.await_count == 0
    assert packet.await_count == 8
    assert beaconer.last.fallback


async def test_agwpe_failure_falls_back(hass, senders):
    packet, frame = senders
    frame.side_effect = AgwpeError("down")
    set_weather(hass)
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS)
    beaconer.rf_enabled = True
    for _ in range(4):
        await beaconer.async_tick()
    assert frame.await_count == 1
    assert packet.await_count == 4
    assert beaconer.last.method == "aprs_is"
    assert beaconer.last.fallback
    assert beaconer.last.ok


async def test_no_rf_configured(hass, senders):
    packet, frame = senders
    set_weather(hass)
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS | {CONF_AGW_HOST: ""})
    assert not beaconer.rf_configured
    for _ in range(8):
        await beaconer.async_tick()
    assert frame.await_count == 0
    assert packet.await_count == 8
    assert not beaconer.last.fallback


async def test_aprs_is_failure_recorded(hass, senders):
    packet, _ = senders
    packet.side_effect = [AprsIsError("boom"), None]
    set_weather(hass)
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS)
    await beaconer.async_tick()
    assert beaconer.last.ok is False
    assert "boom" in beaconer.last.error
    await beaconer.async_tick()
    assert beaconer.last.ok
    assert packet.await_count == 2


async def test_repeated_login_rejection_stops_aprs_is(hass, senders):
    packet, frame = senders
    packet.side_effect = AprsIsLoginError("login not verified")
    set_weather(hass)
    rejected = []
    beaconer = Beaconer(
        hass, "N0CALL-13", DEFAULT_OPTIONS, on_login_rejected=lambda: rejected.append(1)
    )
    beaconer.rf_enabled = True
    for _ in range(2):
        await beaconer.async_tick()
    assert not beaconer.login_rejected
    assert rejected == []
    for _ in range(6):
        await beaconer.async_tick()
    assert beaconer.login_rejected
    assert rejected == [1]
    assert packet.await_count == 3
    assert frame.await_count == 2  # RF goes on
    frame.side_effect = AgwpeError("down")
    for _ in range(4):
        await beaconer.async_tick()
    assert packet.await_count == 3  # no fallback to APRS-IS
    assert beaconer.last.method == "rf"
    assert "down" in beaconer.last.error


async def test_accepted_login_resets_rejections(hass, senders):
    packet, _ = senders
    bad = AprsIsLoginError("login not verified")
    packet.side_effect = [bad, bad, None, bad, bad]
    set_weather(hass)
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS | {CONF_AGW_HOST: ""})
    for _ in range(5):
        await beaconer.async_tick()
    assert packet.await_count == 5
    assert not beaconer.login_rejected


async def test_network_failures_never_stop_aprs_is(hass, senders):
    packet, _ = senders
    packet.side_effect = AprsIsError("boom")
    set_weather(hass)
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS | {CONF_AGW_HOST: ""})
    for _ in range(5):
        await beaconer.async_tick()
    assert packet.await_count == 5
    assert not beaconer.login_rejected


async def test_no_weather_skips(hass, senders):
    packet, frame = senders
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS)
    calls = []
    beaconer.add_listener(lambda: calls.append(1))
    await beaconer.async_tick()
    assert packet.await_count == 0
    assert frame.await_count == 0
    assert beaconer.last.ok is False
    assert beaconer.last.error == "no weather data"
    assert calls == [1]


async def test_overlapping_tick_skipped(hass, senders):
    packet, _ = senders
    release = asyncio.Event()
    started = asyncio.Event()

    async def block(*args, **kwargs):
        started.set()
        await release.wait()

    packet.side_effect = block
    set_weather(hass)
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS)
    first = asyncio.create_task(beaconer.async_tick())
    await started.wait()
    await beaconer.async_tick()
    assert packet.await_count == 1
    release.set()
    await first


async def test_send_now_aprs_is_only(hass, senders):
    packet, frame = senders
    set_weather(hass)
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS)
    beaconer.rf_enabled = True
    for _ in range(3):
        await beaconer.async_send_now()
    assert frame.await_count == 0
    for _ in range(4):
        await beaconer.async_tick()
    assert frame.await_count == 1
    assert packet.await_count == 3 + 3


async def test_packet_sent(hass, senders):
    packet, _ = senders
    set_weather(hass)
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS)
    await beaconer.async_tick()
    args = packet.await_args.args
    assert args[:3] == ("rotate.aprs.net", 14580, "N0CALL-13")
    assert args[3].startswith("N0CALL-13>APZHAB,TCPIP*:!3730.00N/12205.00W_")


async def test_no_rf_ignores_incompatible_schedule(hass, senders):
    packet, frame = senders
    set_weather(hass)
    options = DEFAULT_OPTIONS | {CONF_AGW_HOST: "", CONF_INTERVAL: 420}
    beaconer = Beaconer(hass, "N0CALL-13", options)
    for _ in range(3):
        await beaconer.async_tick()
    assert packet.await_count == 3
    assert frame.await_count == 0


async def test_last_packet_is_info_field(hass, senders):
    set_weather(hass)
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS)
    await beaconer.async_tick()
    assert beaconer.last.packet.startswith("!3730.00N")
    assert "\r\n" not in beaconer.last.packet


async def test_real_aprs_is_line_has_single_crlf(hass, fake_server):
    async def handler(reader, writer):
        writer.write(b"# test\r\n")
        await reader.readline()
        writer.write(b"# logresp N0CALL-13 verified, server T2TEST\r\n")
        await writer.drain()
        await reader.read()

    server = await fake_server(handler)
    set_weather(hass)
    options = DEFAULT_OPTIONS | {
        CONF_AGW_HOST: "",
        CONF_IS_HOST: "127.0.0.1",
        CONF_IS_PORT: server.port,
    }
    beaconer = Beaconer(hass, "N0CALL-13", options)
    await beaconer.async_tick()
    assert beaconer.last.ok
    await asyncio.sleep(0.1)
    assert beaconer.last.packet is not None
    assert server.received.endswith(beaconer.last.packet.encode() + b"\r\n")
    assert not server.received.endswith(b"\r\n\r\n")


def _rf_beaconer(hass, **overrides):
    set_weather(hass)
    beaconer = Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS | overrides)
    beaconer.rf_enabled = True
    return beaconer


async def test_send_rf_now_sends_frame(hass, senders):
    packet, frame = senders
    beaconer = _rf_beaconer(hass)
    await beaconer.async_send_rf_now()
    assert frame.await_count == 1
    assert packet.await_count == 0
    assert beaconer.last.method == "rf"
    assert beaconer.last.ok is True
    assert beaconer.last.packet.startswith("!3730.00N")


async def test_send_rf_now_switch_off_refuses(hass, senders):
    packet, frame = senders
    beaconer = _rf_beaconer(hass)
    beaconer.rf_enabled = False
    await beaconer.async_send_rf_now()
    assert frame.await_count == 0
    assert packet.await_count == 0
    assert beaconer.last.method == "rf"
    assert beaconer.last.ok is False
    assert beaconer.last.error == "RF beacon switch is off"


async def test_send_rf_now_agwpe_failure_no_fallback(hass, senders):
    packet, frame = senders
    frame.side_effect = AgwpeError("down")
    beaconer = _rf_beaconer(hass)
    await beaconer.async_send_rf_now()
    assert packet.await_count == 0
    assert beaconer.last.method == "rf"
    assert beaconer.last.ok is False
    assert "down" in beaconer.last.error
    assert beaconer.last.fallback is False


async def test_send_rf_now_keeps_counter(hass, senders):
    packet, frame = senders
    beaconer = _rf_beaconer(hass)
    for _ in range(3):
        await beaconer.async_send_rf_now()
    for _ in range(4):
        await beaconer.async_tick()
    assert frame.await_count == 4
    assert packet.await_count == 3


async def test_send_rf_now_skipped_while_busy(hass, senders):
    packet, frame = senders
    release = asyncio.Event()
    started = asyncio.Event()

    async def block(*args, **kwargs):
        started.set()
        await release.wait()

    packet.side_effect = block
    beaconer = _rf_beaconer(hass)
    first = asyncio.create_task(beaconer.async_tick())
    await started.wait()
    await beaconer.async_send_rf_now()
    assert frame.await_count == 0
    release.set()
    await first


async def test_send_rf_now_without_rf_configured(hass, senders):
    packet, frame = senders
    beaconer = _rf_beaconer(hass, **{CONF_AGW_HOST: ""})
    await beaconer.async_send_rf_now()
    assert frame.await_count == 0
    assert packet.await_count == 0
