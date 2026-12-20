"""The last-beacon sensor."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AprsBeaconConfigEntry
from .entity import AprsBeaconEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AprsBeaconConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the last-beacon sensor."""
    async_add_entities([LastBeaconSensor(entry)])


class LastBeaconSensor(AprsBeaconEntity, SensorEntity):
    """Time and outcome of the most recent beacon attempt."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_should_poll = False
    _unrecorded_attributes = frozenset({"method", "result", "fallback", "packet"})

    def __init__(self, entry: AprsBeaconConfigEntry) -> None:
        super().__init__(entry, "last_beacon")

    @property
    def native_value(self) -> datetime | None:
        last = self.beaconer.last
        return last.time if last else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        last = self.beaconer.last
        if last is None:
            return None
        return {
            "method": last.method,
            "result": "ok" if last.ok else last.error,
            "fallback": last.fallback,
            "packet": last.packet,
        }

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.beaconer.add_listener(self.async_write_ha_state))
