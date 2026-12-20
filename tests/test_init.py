"""Tests for integration setup and unload."""

from unittest.mock import AsyncMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import Platform
from homeassistant.helpers import entity_registry as er

from custom_components.aprs_beacon.const import CONF_AGW_HOST, DOMAIN

from .conftest import advance, set_weather, setup_entry

SEND_PACKET = "custom_components.aprs_beacon.beacon.send_packet"
SEND_FRAME = "custom_components.aprs_beacon.beacon.send_frame"


async def test_nothing_sent_at_setup(hass, freezer):
    set_weather(hass)
    with (
        patch(SEND_PACKET, new=AsyncMock()) as packet,
        patch(SEND_FRAME, new=AsyncMock()) as frame,
    ):
        await setup_entry(hass)
        await advance(hass, freezer, 4)
        packet.assert_not_awaited()
        await advance(hass, freezer, 1)
        assert packet.await_count == 1
        frame.assert_not_awaited()


async def test_no_rf_no_switch(hass):
    set_weather(hass)
    registry = er.async_get(hass)
    from .conftest import make_entry

    entry = make_entry(**{CONF_AGW_HOST: ""})
    entry.add_to_hass(hass)
    stale = registry.async_get_or_create(
        Platform.SWITCH,
        DOMAIN,
        f"{entry.entry_id}_rf_beacon",
        config_entry=entry,
    )
    with patch(SEND_PACKET, new=AsyncMock()):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert hass.states.get("switch.aprs_beacon_n0call_13_rf_beacon") is None
    assert registry.async_get(stale.entity_id) is None


async def test_no_rf_no_rf_button(hass):
    set_weather(hass)
    registry = er.async_get(hass)
    from .conftest import make_entry

    entry = make_entry(**{CONF_AGW_HOST: ""})
    entry.add_to_hass(hass)
    stale = registry.async_get_or_create(
        Platform.BUTTON,
        DOMAIN,
        f"{entry.entry_id}_send_rf_now",
        config_entry=entry,
    )
    with patch(SEND_PACKET, new=AsyncMock()):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert registry.async_get(stale.entity_id) is None
    assert hass.states.get("button.aprs_beacon_n0call_13_send_rf_beacon_now") is None
    assert hass.states.get("button.aprs_beacon_n0call_13_send_aprs_is_beacon_now")


async def test_unload(hass, freezer):
    set_weather(hass)
    with (
        patch(SEND_PACKET, new=AsyncMock()) as packet,
        patch(SEND_FRAME, new=AsyncMock()),
    ):
        entry = await setup_entry(hass)
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.NOT_LOADED
        await advance(hass, freezer, 10)
        packet.assert_not_awaited()
