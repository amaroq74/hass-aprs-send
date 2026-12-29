"""Tests for the setup and options forms."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from custom_components.aprs_beacon.agwpe import AgwpeError
from custom_components.aprs_beacon.aprsis import AprsIsError, AprsIsLoginError
from custom_components.aprs_beacon.const import DOMAIN
from tests.conftest import make_entry, set_weather, setup_entry

LOGIN = "custom_components.aprs_beacon.config_flow.check_login"
CONNECT = "custom_components.aprs_beacon.config_flow.check_connect"
SETUP = "custom_components.aprs_beacon.async_setup_entry"
SEND_PACKET = "custom_components.aprs_beacon.beacon.send_packet"
SEND_FRAME = "custom_components.aprs_beacon.beacon.send_frame"

STATION = {
    "callsign": " n0call-13 ",
    "tocall": "APZHAB",
    "comment": "",
    "aprs_is_host": "rotate.aprs.net",
    "aprs_is_port": 14580,
}
RADIO = {
    "agwpe_host": "127.0.0.1",
    "agwpe_port": 8000,
    "radio_port": 0,
    "path": "wide1-1, wide2-1",
}
SCHEDULE = {
    "interval": {"minutes": 5},
    "rf_period": {"minutes": 20},
    "rf_mode": "period",
    "rf_count": 4,
    "sensor_temperature": "sensor.temp",
    "sensor_humidity": "sensor.hum",
}


@pytest.fixture(autouse=True)
def _patched(request):
    """Patch the network checks; skip the real setup patch for options tests."""
    with (
        patch(LOGIN, new=AsyncMock()) as login,
        patch(CONNECT, new=AsyncMock()) as connect,
    ):
        if request.node.name.startswith("test_options_"):
            yield login, connect
        else:
            with patch(SETUP, return_value=True):
                yield login, connect


async def configure(hass, flow_id, data, *, options=False):
    manager = hass.config_entries.options if options else hass.config_entries.flow
    return await manager.async_configure(flow_id, data)


async def options_configure(hass, flow_id, data):
    return await configure(hass, flow_id, data, options=True)


def field_names(result):
    return {str(key) for key in result["data_schema"].schema}


async def to_radio(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["step_id"] == "user"
    return await configure(hass, result["flow_id"], STATION)


async def to_schedule(hass, radio=RADIO):
    result = await to_radio(hass)
    assert result["step_id"] == "radio"
    return await configure(hass, result["flow_id"], radio)


async def test_full_flow(hass, _patched):
    result = await to_schedule(hass)
    assert result["step_id"] == "schedule"
    assert "rf_period" in field_names(result)
    result = await configure(hass, result["flow_id"], SCHEDULE)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "APRS Beacon N0CALL-13"
    assert result["data"] == {"callsign": "N0CALL-13"}
    options = result["options"]
    assert options["interval"] == 300
    assert options["rf_period"] == 1200
    assert options["path"] == "WIDE1-1,WIDE2-1"
    assert options["agwpe_host"] == "127.0.0.1"
    assert {k for k in options if k.startswith("sensor_")} == {
        "sensor_temperature",
        "sensor_humidity",
    }
    assert "callsign" not in options
    _patched[0].assert_awaited_once_with("rotate.aprs.net", 14580, "N0CALL-13")


async def test_flow_without_rf(hass, _patched):
    result = await to_schedule(hass, RADIO | {"agwpe_host": ""})
    assert result["step_id"] == "schedule"
    assert not field_names(result) & {"rf_mode", "rf_period", "rf_count"}
    result = await configure(hass, result["flow_id"], {"interval": {"minutes": 5}})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"]["agwpe_host"] == ""
    assert result["options"]["rf_mode"] == "period"
    assert result["options"]["rf_period"] == 1200
    _patched[1].assert_not_awaited()


async def test_duplicate_callsign_any_case(hass):
    make_entry().add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await configure(hass, result["flow_id"], STATION)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("exc", "key"),
    [(AprsIsLoginError, "login_failed"), (AprsIsError, "cannot_connect")],
)
async def test_login_errors(hass, _patched, exc, key):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    _patched[0].side_effect = exc("no")
    result = await configure(hass, result["flow_id"], STATION)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": key}
    _patched[0].side_effect = None
    result = await configure(hass, result["flow_id"], STATION)
    assert result["step_id"] == "radio"


async def test_station_field_errors(hass):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await configure(hass, result["flow_id"], STATION | {"callsign": "!!"})
    assert result["errors"] == {"callsign": "invalid_callsign"}
    result = await configure(hass, result["flow_id"], STATION | {"comment": "Café"})
    assert result["errors"] == {"comment": "invalid_comment"}


async def test_radio_errors(hass, _patched):
    result = await to_radio(hass)
    _patched[1].side_effect = AgwpeError("no")
    result = await configure(hass, result["flow_id"], RADIO)
    assert result["errors"] == {"base": "cannot_connect"}
    _patched[1].side_effect = None
    result = await configure(hass, result["flow_id"], RADIO | {"path": "BAD CALL"})
    assert result["errors"] == {"path": "invalid_path"}


@pytest.mark.parametrize(
    ("changes", "errors"),
    [
        ({"rf_period": {"minutes": 17}}, {"base": "rf_period_not_multiple"}),
        (
            {"rf_mode": "count", "rf_count": 1},
            {"base": "rf_too_frequent"},
        ),
        ({"interval": {"minutes": 2}}, {"interval": "invalid_interval"}),
    ],
)
async def test_schedule_errors(hass, changes, errors):
    result = await to_schedule(hass)
    result = await configure(hass, result["flow_id"], SCHEDULE | changes)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == errors


async def test_options_flow_reloads(hass):
    set_weather(hass)
    with patch(SEND_PACKET, new=AsyncMock()), patch(SEND_FRAME, new=AsyncMock()):
        entry = await setup_entry(hass)
        first = entry.runtime_data
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["step_id"] == "init"
        result = await options_configure(
            hass,
            result["flow_id"],
            {
                "tocall": "APZHAB",
                "comment": "hi",
                "aprs_is_host": "rotate.aprs.net",
                "aprs_is_port": 14580,
            },
        )
        assert result["step_id"] == "radio"
        result = await options_configure(hass, result["flow_id"], RADIO)
        assert result["step_id"] == "schedule"
        result = await options_configure(
            hass,
            result["flow_id"],
            SCHEDULE | {"interval": {"minutes": 10}, "rf_period": {"minutes": 20}},
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        assert entry.options["interval"] == 600
        assert entry.options["comment"] == "hi"
        assert entry.runtime_data is not first


async def test_options_clear_rf_and_sensor(hass):
    set_weather(hass)
    with patch(SEND_PACKET, new=AsyncMock()), patch(SEND_FRAME, new=AsyncMock()):
        entry = await setup_entry(hass)
        registry = er.async_get(hass)
        assert registry.async_get_entity_id(
            "switch", DOMAIN, f"{entry.entry_id}_rf_beacon"
        )
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await options_configure(
            hass,
            result["flow_id"],
            {
                "tocall": "APZHAB",
                "aprs_is_host": "rotate.aprs.net",
                "aprs_is_port": 14580,
            },
        )
        result = await options_configure(
            hass,
            result["flow_id"],
            {"agwpe_port": 8000, "radio_port": 0, "path": "WIDE1-1"},
        )
        assert not field_names(result) & {"rf_period"}
        sensors = {
            f"sensor_{f}": f"sensor.test_{f}"
            for f in ("wind_direction", "humidity", "pressure")
        }
        result = await options_configure(
            hass, result["flow_id"], {"interval": {"minutes": 5}} | sensors
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        assert entry.options["agwpe_host"] == ""
        assert "sensor_temperature" not in entry.options
        assert entry.options["comment"] == ""
        assert not registry.async_get_entity_id(
            "switch", DOMAIN, f"{entry.entry_id}_rf_beacon"
        )


async def test_options_empty_path(hass):
    set_weather(hass)
    with patch(SEND_PACKET, new=AsyncMock()), patch(SEND_FRAME, new=AsyncMock()):
        entry = await setup_entry(hass)
        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await options_configure(
            hass,
            result["flow_id"],
            {
                "tocall": "APZHAB",
                "aprs_is_host": "rotate.aprs.net",
                "aprs_is_port": 14580,
            },
        )
        result = await options_configure(
            hass,
            result["flow_id"],
            {"agwpe_host": "127.0.0.1", "agwpe_port": 8000, "radio_port": 0},
        )
        assert result["step_id"] == "schedule"
        result = await options_configure(hass, result["flow_id"], SCHEDULE)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        assert entry.options["path"] == ""


async def test_options_rejected_login_starts_reauth(hass, _patched):
    """Drive it through a real entry: stop, refuse the button, then recover."""
    login, _ = _patched
    set_weather(hass)
    with patch(
        SEND_PACKET, new=AsyncMock(side_effect=AprsIsLoginError("no"))
    ) as packet:
        entry = await setup_entry(hass, agwpe_host="")
        for _ in range(4):
            await entry.runtime_data.async_tick()
        await hass.async_block_till_done()
        assert packet.await_count == 3
        button = er.async_get(hass).async_get_entity_id(
            "button", DOMAIN, f"{entry.entry_id}_send_now"
        )
        with pytest.raises(HomeAssistantError):
            await hass.services.async_call(
                "button", "press", {"entity_id": button}, blocking=True
            )
        assert packet.await_count == 3

    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["step_id"] == "reauth_confirm"
    data = {"aprs_is_host": " noam.example.net ", "aprs_is_port": 14580}
    for error, key in (
        (AprsIsLoginError("no"), "login_failed"),
        (AprsIsError("down"), "cannot_connect"),
    ):
        login.side_effect = error
        result = await configure(hass, flow["flow_id"], data)
        assert result["errors"] == {"base": key}
    login.side_effect = None
    result = await configure(hass, flow["flow_id"], data)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert entry.options["aprs_is_host"] == "noam.example.net"
    assert entry.options["sensor_humidity"]
    assert not entry.runtime_data.login_rejected
    assert not hass.config_entries.flow.async_progress()
