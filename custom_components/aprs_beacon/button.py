"""The send-now buttons: one for APRS-IS, one for RF."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AprsBeaconConfigEntry
from .const import DOMAIN
from .entity import AprsBeaconEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AprsBeaconConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the send-now buttons; the RF one only when Dire Wolf is configured."""
    buttons: list[ButtonEntity] = [SendNowButton(entry)]
    if entry.runtime_data.rf_configured:
        buttons.append(SendRfNowButton(entry))
    async_add_entities(buttons)


class SendNowButton(AprsBeaconEntity, ButtonEntity):
    """Sends one beacon over APRS-IS immediately."""

    def __init__(self, entry: AprsBeaconConfigEntry) -> None:
        super().__init__(entry, "send_now")

    async def async_press(self) -> None:
        if self.beaconer.login_rejected:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="login_rejected"
            )
        await self.beaconer.async_send_now()


class SendRfNowButton(AprsBeaconEntity, ButtonEntity):
    """Sends one beacon over RF immediately, unless the RF switch is off."""

    def __init__(self, entry: AprsBeaconConfigEntry) -> None:
        super().__init__(entry, "send_rf_now")

    async def async_press(self) -> None:
        await self.beaconer.async_send_rf_now()
