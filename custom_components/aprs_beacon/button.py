"""The send-now button."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AprsBeaconConfigEntry
from .entity import AprsBeaconEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AprsBeaconConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the send-now button."""
    async_add_entities([SendNowButton(entry)])


class SendNowButton(AprsBeaconEntity, ButtonEntity):
    """Sends one beacon over APRS-IS immediately."""

    def __init__(self, entry: AprsBeaconConfigEntry) -> None:
        super().__init__(entry, "send_now")

    async def async_press(self) -> None:
        await self.beaconer.async_send_now()
