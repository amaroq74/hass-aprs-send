"""Base entity for APRS Beacon."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from . import AprsBeaconConfigEntry
from .const import DOMAIN


class AprsBeaconEntity(Entity):
    """An entity belonging to one beacon device."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: AprsBeaconConfigEntry, key: str) -> None:
        self.beaconer = entry.runtime_data
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=f"APRS Beacon {self.beaconer.callsign}",
            entry_type=DeviceEntryType.SERVICE,
        )
