"""Tests for reading and converting weather sensors."""

import logging

import pytest

from custom_components.aprs_beacon.aprs import Weather
from custom_components.aprs_beacon.weather import read_weather


def _set(hass, entity, value, unit=None):
    attrs = {"unit_of_measurement": unit} if unit else {}
    hass.states.async_set(entity, value, attrs)


async def test_read_weather_converts(hass):
    _set(hass, "sensor.t", "20", "°C")
    _set(hass, "sensor.ws", "16.09344", "km/h")
    _set(hass, "sensor.wg", "10", "m/s")
    _set(hass, "sensor.r24", "25.4", "mm")
    _set(hass, "sensor.rh", "25.4", "mm/h")
    _set(hass, "sensor.p1", "1013", "hPa")
    sensors = {
        "temperature": "sensor.t",
        "wind_speed": "sensor.ws",
        "wind_gust": "sensor.wg",
        "rain_24h": "sensor.r24",
        "rain_hour": "sensor.rh",
        "pressure": "sensor.p1",
    }
    w = read_weather(hass, sensors, set())
    assert w.temperature == pytest.approx(68.0)
    assert w.wind_speed == pytest.approx(10.0, abs=0.01)
    assert w.wind_gust == pytest.approx(22.369, abs=0.01)
    assert w.rain_24h == pytest.approx(1.0, abs=0.001)
    assert w.rain_hour == pytest.approx(1.0, abs=0.001)
    assert w.pressure == pytest.approx(1013, abs=0.1)
    _set(hass, "sensor.p2", "29.92", "inHg")
    w = read_weather(hass, {"pressure": "sensor.p2"}, set())
    assert w.pressure == pytest.approx(1013.2, abs=0.1)


async def test_read_weather_rain_hour_distance(hass):
    _set(hass, "sensor.rh", "25.4", "mm")
    w = read_weather(hass, {"rain_hour": "sensor.rh"}, set())
    assert w.rain_hour == pytest.approx(1.0, abs=0.001)


async def test_read_weather_native_units(hass):
    _set(hass, "sensor.t", "70", "°F")
    _set(hass, "sensor.ws", "5", "mph")
    _set(hass, "sensor.r", "0.3", "in")
    _set(hass, "sensor.h", "55", "%")
    _set(hass, "sensor.d", "180", "Deg")
    sensors = {
        "temperature": "sensor.t",
        "wind_speed": "sensor.ws",
        "rain_midnight": "sensor.r",
        "humidity": "sensor.h",
        "wind_direction": "sensor.d",
    }
    w = read_weather(hass, sensors, set())
    assert w.temperature == pytest.approx(70)
    assert w.wind_speed == pytest.approx(5)
    assert w.rain_midnight == pytest.approx(0.3)
    assert w.humidity == 55
    assert w.wind_direction == 180


async def test_read_weather_unknown_unit_warns_once(hass, caplog):
    _set(hass, "sensor.x", "0.12", "INPH")
    warned: set[str] = set()
    with caplog.at_level(logging.WARNING):
        for _ in range(2):
            w = read_weather(hass, {"rain_hour": "sensor.x"}, warned)
            assert w.rain_hour == pytest.approx(0.12)
    msgs = [r for r in caplog.records if "sensor.x" in r.getMessage()]
    assert len(msgs) == 1


async def test_read_weather_unavailable(hass):
    _set(hass, "sensor.a", "unavailable", "°F")
    _set(hass, "sensor.b", "unknown", "°F")
    _set(hass, "sensor.c", "abc", "°F")
    sensors = {
        "temperature": "sensor.a",
        "humidity": "sensor.b",
        "pressure": "sensor.c",
        "wind_speed": "sensor.missing",
    }
    assert read_weather(hass, sensors, set()).is_empty()


@pytest.mark.parametrize("value", ["nan", "inf", "-inf"])
async def test_read_weather_non_finite_is_unknown(hass, value):
    _set(hass, "sensor.t", value, "°F")
    _set(hass, "sensor.h", value)
    w = read_weather(hass, {"temperature": "sensor.t", "humidity": "sensor.h"}, set())
    assert w.is_empty()


async def test_read_weather_unconfigured_fields(hass):
    assert read_weather(hass, {}, set()) == Weather()
    assert read_weather(hass, {}, set()).is_empty()
