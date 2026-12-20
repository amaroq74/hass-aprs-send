"""APRS Beacon integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .beacon import Beaconer
from .const import CONF_CALLSIGN, DOMAIN

type AprsBeaconConfigEntry = ConfigEntry[Beaconer]


def _platforms(beaconer: Beaconer) -> list[Platform]:
    platforms = [Platform.SENSOR, Platform.BUTTON]
    if beaconer.rf_configured:
        platforms.append(Platform.SWITCH)
    return platforms


async def async_setup_entry(hass: HomeAssistant, entry: AprsBeaconConfigEntry) -> bool:
    """Create the beaconer, add the entities and start the timer."""
    beaconer = Beaconer(hass, entry.data[CONF_CALLSIGN], entry.options)
    entry.runtime_data = beaconer
    if not beaconer.rf_configured:
        registry = er.async_get(hass)
        entity_id = registry.async_get_entity_id(
            Platform.SWITCH, DOMAIN, f"{entry.entry_id}_rf_beacon"
        )
        if entity_id:
            registry.async_remove(entity_id)
    await hass.config_entries.async_forward_entry_setups(entry, _platforms(beaconer))
    beaconer.start()
    entry.async_on_unload(beaconer.stop)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AprsBeaconConfigEntry) -> bool:
    """Unload the entities and stop the timer."""
    return await hass.config_entries.async_unload_platforms(
        entry, _platforms(entry.runtime_data)
    )
