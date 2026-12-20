"""Shared fixtures and helpers."""

import asyncio
from datetime import timedelta
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.aprs_beacon.const import (
    CONF_AGW_HOST,
    CONF_AGW_PORT,
    CONF_CALLSIGN,
    CONF_COMMENT,
    CONF_INTERVAL,
    CONF_IS_HOST,
    CONF_IS_PORT,
    CONF_PATH,
    CONF_RADIO_PORT,
    CONF_RF_COUNT,
    CONF_RF_MODE,
    CONF_RF_PERIOD,
    CONF_TOCALL,
    DEFAULT_AGW_PORT,
    DEFAULT_INTERVAL,
    DEFAULT_IS_HOST,
    DEFAULT_IS_PORT,
    DEFAULT_PATH,
    DEFAULT_RADIO_PORT,
    DEFAULT_RF_COUNT,
    DEFAULT_RF_MODE,
    DEFAULT_RF_PERIOD,
    DEFAULT_TOCALL,
    DOMAIN,
    FIELDS,
)

DEFAULT_OPTIONS: dict[str, Any] = {
    CONF_TOCALL: DEFAULT_TOCALL,
    CONF_COMMENT: "",
    CONF_IS_HOST: DEFAULT_IS_HOST,
    CONF_IS_PORT: DEFAULT_IS_PORT,
    CONF_AGW_HOST: "127.0.0.1",
    CONF_AGW_PORT: DEFAULT_AGW_PORT,
    CONF_RADIO_PORT: DEFAULT_RADIO_PORT,
    CONF_PATH: DEFAULT_PATH,
    CONF_INTERVAL: DEFAULT_INTERVAL,
    CONF_RF_MODE: DEFAULT_RF_MODE,
    CONF_RF_PERIOD: DEFAULT_RF_PERIOD,
    CONF_RF_COUNT: DEFAULT_RF_COUNT,
    **{f"sensor_{field}": f"sensor.test_{field}" for field in FIELDS},
}

_WEATHER_VALUES = {
    "wind_direction": ("180", "°"),
    "wind_speed": ("5", "mph"),
    "wind_gust": ("10", "mph"),
    "temperature": ("68", "°F"),
    "rain_hour": ("0", "in/h"),
    "rain_24h": ("0.1", "in"),
    "rain_midnight": ("0.2", "in"),
    "humidity": ("50", "%"),
    "pressure": ("1013", "hPa"),
}


@pytest.fixture(autouse=True)
def _home_location(hass):
    """Give every test a made-up home location."""
    hass.config.latitude = 37.5
    hass.config.longitude = -122.0833333
    hass.config.elevation = 30


def set_weather(hass: HomeAssistant) -> None:
    """Set the nine weather sensors to plain values in APRS units."""
    for field, (value, unit) in _WEATHER_VALUES.items():
        hass.states.async_set(
            f"sensor.test_{field}", value, {"unit_of_measurement": unit}
        )


def make_entry(callsign: str = "N0CALL-13", **overrides: Any) -> MockConfigEntry:
    """Return a config entry for a callsign."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"APRS Beacon {callsign}",
        data={CONF_CALLSIGN: callsign},
        options=DEFAULT_OPTIONS | overrides,
        unique_id=callsign,
    )


async def setup_entry(hass: HomeAssistant, **overrides: Any) -> MockConfigEntry:
    """Add and set up a config entry for N0CALL-13."""
    entry = make_entry(**overrides)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def advance(hass: HomeAssistant, freezer, minutes: int) -> None:
    """Move the clock forward and run every timer that is due."""
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    """Let Home Assistant load this integration in every test."""


class FakeServer:
    """A listening TCP server on 127.0.0.1 that records what it reads."""

    def __init__(self):
        self.port = 0
        self.received = b""
        self._server = None
        self._writers = []

    async def start(self, handler):
        async def _on_connect(reader, writer):
            self._writers.append(writer)
            real_feed = reader.feed_data

            def feed_data(data):
                self.received += data
                real_feed(data)

            reader.feed_data = feed_data
            try:
                await handler(reader, writer)
            finally:
                writer.close()

        self._server = await asyncio.start_server(_on_connect, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def close(self):
        self._server.close()
        for writer in self._writers:
            writer.close()
        await self._server.wait_closed()


@pytest.fixture
async def fake_server(socket_enabled):
    """Factory: start a FakeServer running the given async handler."""
    servers = []

    async def factory(handler):
        server = FakeServer()
        await server.start(handler)
        servers.append(server)
        return server

    yield factory
    for server in servers:
        await server.close()
