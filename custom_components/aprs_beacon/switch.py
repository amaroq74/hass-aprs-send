"""The RF beacon switch."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity, async_get

from . import AprsBeaconConfigEntry
from .entity import AprsBeaconEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AprsBeaconConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the RF switch."""
    async_add_entities([RfBeaconSwitch(entry)])


class RfBeaconSwitch(AprsBeaconEntity, SwitchEntity, RestoreEntity):
    """Allows RF beacons to be paused while the radio is in use."""

    def __init__(self, entry: AprsBeaconConfigEntry) -> None:
        super().__init__(entry, "rf_beacon")

    @property
    def is_on(self) -> bool:
        return self.beaconer.rf_enabled

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None:
            self.beaconer.rf_enabled = last.state != STATE_OFF
        else:
            self.beaconer.rf_enabled = True

    async def async_turn_on(self, **kwargs: Any) -> None:
        self.beaconer.rf_enabled = True
        self.async_write_ha_state()
        await async_get(self.hass).async_dump_states()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self.beaconer.rf_enabled = False
        self.async_write_ha_state()
        await async_get(self.hass).async_dump_states()
