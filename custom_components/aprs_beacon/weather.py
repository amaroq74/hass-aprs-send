"""Read Home Assistant sensors and convert them to APRS units."""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping

from homeassistant.const import (
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfVolumetricFlux,
)
from homeassistant.core import HomeAssistant
from homeassistant.util.unit_conversion import (
    BaseUnitConverter,
    DistanceConverter,
    PressureConverter,
    SpeedConverter,
    TemperatureConverter,
)

from .aprs import Weather
from .const import FIELDS

_LOGGER = logging.getLogger(__name__)

# field -> (converter, APRS unit); fields not listed take the value as is.
_CONVERSIONS: dict[str, tuple[type[BaseUnitConverter], str]] = {
    "wind_speed": (SpeedConverter, UnitOfSpeed.MILES_PER_HOUR),
    "wind_gust": (SpeedConverter, UnitOfSpeed.MILES_PER_HOUR),
    "temperature": (TemperatureConverter, UnitOfTemperature.FAHRENHEIT),
    "rain_24h": (DistanceConverter, UnitOfLength.INCHES),
    "rain_midnight": (DistanceConverter, UnitOfLength.INCHES),
    "pressure": (PressureConverter, UnitOfPressure.HPA),
}


def _converter(
    field: str, unit: str | None
) -> tuple[type[BaseUnitConverter], str] | None:
    """Return the converter and target unit for a field, or None."""
    if field == "rain_hour":
        if unit in DistanceConverter.VALID_UNITS:
            return DistanceConverter, UnitOfLength.INCHES
        return SpeedConverter, UnitOfVolumetricFlux.INCHES_PER_HOUR
    return _CONVERSIONS.get(field)


def _read_field(
    hass: HomeAssistant, field: str, entity_id: str, warned: set[str]
) -> float | None:
    state = hass.states.get(entity_id)
    if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
        return None
    try:
        value = float(state.state)
    except TypeError, ValueError:
        return None
    if not math.isfinite(value):
        return None

    conversion = _converter(field, state.attributes.get("unit_of_measurement"))
    if conversion is None:
        return value
    converter, target = conversion
    unit = state.attributes.get("unit_of_measurement")
    if unit is None or unit not in converter.VALID_UNITS:
        if entity_id not in warned:
            warned.add(entity_id)
            _LOGGER.warning(
                "%s has unit %r that cannot be converted for %s; using the value as %s",
                entity_id,
                unit,
                field,
                target,
            )
        return value
    converted = converter.convert(value, unit, target)
    return converted if math.isfinite(converted) else None


def read_weather(
    hass: HomeAssistant, sensors: Mapping[str, str], warned: set[str]
) -> Weather:
    """Read the configured sensors into a Weather in APRS units."""
    values = {
        field: _read_field(hass, field, sensors[field], warned)
        for field in FIELDS
        if sensors.get(field)
    }
    return Weather(**values)
