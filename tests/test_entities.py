"""Tests for the switch, sensor and button entities."""

from unittest.mock import AsyncMock, patch

from homeassistant.core import State
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import mock_restore_cache

from .conftest import advance, set_weather, setup_entry

SEND_PACKET = "custom_components.aprs_beacon.beacon.send_packet"
SEND_FRAME = "custom_components.aprs_beacon.beacon.send_frame"
SWITCH = "switch.aprs_beacon_n0call_13_rf_beacon"
SENSOR = "sensor.aprs_beacon_n0call_13_last_beacon"
BUTTON = "button.aprs_beacon_n0call_13_send_aprs_is_beacon_now"
RF_BUTTON = "button.aprs_beacon_n0call_13_send_rf_beacon_now"


def _senders():
    return (
        patch(SEND_PACKET, new=AsyncMock()),
        patch(SEND_FRAME, new=AsyncMock()),
    )


async def test_setup_creates_entities(hass):
    set_weather(hass)
    p, f = _senders()
    with p, f:
        await setup_entry(hass)
    assert hass.states.get(SENSOR).state == "unknown"
    assert hass.states.get(SWITCH).state == "on"
    assert hass.states.get(BUTTON).name.endswith("Send APRS-IS beacon now")
    assert hass.states.get(RF_BUTTON).name.endswith("Send RF beacon now")


async def test_rf_on_fourth_slot_via_timer(hass, freezer):
    set_weather(hass)
    p, f = _senders()
    with p as packet, f as frame:
        await setup_entry(hass)
        for _ in range(4):
            await advance(hass, freezer, 5)
    assert frame.await_count == 1
    assert packet.await_count == 3


async def test_switch_off_via_service(hass, freezer):
    set_weather(hass)
    p, f = _senders()
    with p as packet, f as frame:
        await setup_entry(hass)
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": SWITCH}, blocking=True
        )
        assert hass.states.get(SWITCH).state == "off"
        for _ in range(4):
            await advance(hass, freezer, 5)
    frame.assert_not_awaited()
    assert packet.await_count == 4


async def test_switch_turn_on_again(hass):
    set_weather(hass)
    p, f = _senders()
    with p, f:
        entry = await setup_entry(hass)
        for service, expected in (("turn_off", False), ("turn_on", True)):
            await hass.services.async_call(
                "switch", service, {"entity_id": SWITCH}, blocking=True
            )
            assert entry.runtime_data.rf_enabled is expected


async def test_switch_restores_off(hass):
    set_weather(hass)
    mock_restore_cache(hass, [State(SWITCH, "off")])
    p, f = _senders()
    with p, f:
        entry = await setup_entry(hass)
    assert hass.states.get(SWITCH).state == "off"
    assert entry.runtime_data.rf_enabled is False


async def test_last_beacon_sensor(hass, freezer):
    set_weather(hass)
    p, f = _senders()
    with p, f:
        await setup_entry(hass)
        await advance(hass, freezer, 5)
    state = hass.states.get(SENSOR)
    assert state.state == dt_util.utcnow().replace(microsecond=0).isoformat()
    assert state.attributes["method"] == "aprs_is"
    assert state.attributes["result"] == "ok"
    assert state.attributes["fallback"] is False
    assert state.attributes["packet"].startswith("!3730.00N")


async def test_button_sends_now(hass):
    set_weather(hass)
    p, f = _senders()
    with p as packet, f:
        await setup_entry(hass)
        await hass.services.async_call(
            "button", "press", {"entity_id": BUTTON}, blocking=True
        )
    assert packet.await_count == 1


async def test_switch_off_survives_reload(hass, freezer):
    set_weather(hass)
    p, f = _senders()
    with p as packet, f as frame:
        entry = await setup_entry(hass)
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": SWITCH}, blocking=True
        )
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert hass.states.get(SWITCH).state == "off"
        for _ in range(8):
            await advance(hass, freezer, 5)
    frame.assert_not_awaited()
    assert packet.await_count == 8
    assert hass.states.get(SWITCH).state == "off"


async def test_rf_button_sends_rf(hass):
    set_weather(hass)
    p, f = _senders()
    with p as packet, f as frame:
        await setup_entry(hass)
        await hass.services.async_call(
            "button", "press", {"entity_id": RF_BUTTON}, blocking=True
        )
    assert frame.await_count == 1
    assert packet.await_count == 0


async def test_rf_button_switch_off_refuses(hass):
    set_weather(hass)
    p, f = _senders()
    with p as packet, f as frame:
        await setup_entry(hass)
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": SWITCH}, blocking=True
        )
        await hass.services.async_call(
            "button", "press", {"entity_id": RF_BUTTON}, blocking=True
        )
    assert frame.await_count == 0
    assert packet.await_count == 0
    attrs = hass.states.get(SENSOR).attributes
    assert attrs["result"] == "RF beacon switch is off"
    assert attrs["method"] == "rf"
