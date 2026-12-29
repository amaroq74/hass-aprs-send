"""Setup and options forms."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import probatio
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    DurationSelector,
    DurationSelectorConfig,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
)

from .agwpe import AgwpeError, check_connect
from .aprs import (
    InvalidValue,
    format_path,
    normalize_callsign,
    normalize_tocall,
    parse_path,
    validate_comment,
)
from .aprsis import AprsIsError, AprsIsLoginError, check_login
from .beacon import ScheduleError, rf_every
from .const import (
    CONF_AGW_HOST,
    CONF_AGW_PORT,
    CONF_CALLSIGN,
    CONF_COMMENT,
    CONF_INTERVAL,
    CONF_IS_HOST,
    CONF_IS_PORT,
    CONF_PATH,
    CONF_RADIO_PORT,
    CONF_RF_COUNT,
    CONF_RF_MODE,
    CONF_RF_PERIOD,
    CONF_TOCALL,
    DEFAULT_AGW_PORT,
    DEFAULT_INTERVAL,
    DEFAULT_IS_HOST,
    DEFAULT_IS_PORT,
    DEFAULT_PATH,
    DEFAULT_RADIO_PORT,
    DEFAULT_RF_COUNT,
    DEFAULT_RF_MODE,
    DEFAULT_RF_PERIOD,
    DEFAULT_TOCALL,
    DOMAIN,
    FIELDS,
    MAX_INTERVAL,
    MIN_INTERVAL,
    RF_MODE_COUNT,
    RF_MODE_PERIOD,
)

DEFAULTS: dict[str, Any] = {
    CONF_TOCALL: DEFAULT_TOCALL,
    CONF_COMMENT: "",
    CONF_IS_HOST: DEFAULT_IS_HOST,
    CONF_IS_PORT: DEFAULT_IS_PORT,
    CONF_AGW_HOST: "",
    CONF_AGW_PORT: DEFAULT_AGW_PORT,
    CONF_RADIO_PORT: DEFAULT_RADIO_PORT,
    CONF_PATH: DEFAULT_PATH,
    CONF_INTERVAL: DEFAULT_INTERVAL,
    CONF_RF_MODE: DEFAULT_RF_MODE,
    CONF_RF_PERIOD: DEFAULT_RF_PERIOD,
    CONF_RF_COUNT: DEFAULT_RF_COUNT,
}


def _suggest(key: str, value: Any) -> probatio.Optional:
    """Return an optional key that pre-fills a value the user can clear."""
    if value in (None, ""):
        return probatio.Optional(key)
    return probatio.Optional(key, description={"suggested_value": value})


def _port() -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(min=1, max=65535, step=1, mode=NumberSelectorMode.BOX)
    )


def _to_duration(seconds: int) -> dict[str, int]:
    """Show whole seconds as a duration selector value."""
    return {
        "hours": seconds // 3600,
        "minutes": seconds % 3600 // 60,
        "seconds": seconds % 60,
    }


def _to_seconds(value: dict[str, Any]) -> int:
    """Convert a duration selector value to whole seconds."""
    return int(
        value.get("days", 0) * 86400
        + value.get("hours", 0) * 3600
        + value.get("minutes", 0) * 60
        + value.get("seconds", 0)
    )


def station_schema(defaults: dict[str, Any], *, with_callsign: bool) -> probatio.Schema:
    """Return the callsign, destination, comment and APRS-IS server form."""
    schema: dict[Any, Any] = {}
    if with_callsign:
        schema[
            probatio.Required(CONF_CALLSIGN, default=defaults.get(CONF_CALLSIGN, ""))
        ] = TextSelector()
    schema[probatio.Required(CONF_TOCALL, default=defaults[CONF_TOCALL])] = (
        TextSelector()
    )
    schema[_suggest(CONF_COMMENT, defaults[CONF_COMMENT])] = TextSelector()
    schema[probatio.Required(CONF_IS_HOST, default=defaults[CONF_IS_HOST])] = (
        TextSelector()
    )
    schema[probatio.Required(CONF_IS_PORT, default=defaults[CONF_IS_PORT])] = _port()
    return probatio.Schema(schema)


def radio_schema(defaults: dict[str, Any]) -> probatio.Schema:
    """Return the Dire Wolf and digipeater path form."""
    return probatio.Schema(
        {
            _suggest(CONF_AGW_HOST, defaults[CONF_AGW_HOST]): TextSelector(),
            probatio.Required(CONF_AGW_PORT, default=defaults[CONF_AGW_PORT]): _port(),
            probatio.Required(
                CONF_RADIO_PORT, default=defaults[CONF_RADIO_PORT]
            ): NumberSelector(
                NumberSelectorConfig(
                    min=0, max=255, step=1, mode=NumberSelectorMode.BOX
                )
            ),
            _suggest(CONF_PATH, defaults[CONF_PATH]): TextSelector(),
        }
    )


def schedule_schema(defaults: dict[str, Any], *, rf: bool) -> probatio.Schema:
    """Return the timing and weather sensor form."""
    duration = DurationSelector(DurationSelectorConfig(enable_day=False))
    schema: dict[Any, Any] = {
        probatio.Required(
            CONF_INTERVAL, default=_to_duration(defaults[CONF_INTERVAL])
        ): duration
    }
    if rf:
        schema[probatio.Required(CONF_RF_MODE, default=defaults[CONF_RF_MODE])] = (
            SelectSelector(
                SelectSelectorConfig(
                    options=[RF_MODE_PERIOD, RF_MODE_COUNT],
                    translation_key=CONF_RF_MODE,
                )
            )
        )
        schema[
            probatio.Required(
                CONF_RF_PERIOD, default=_to_duration(defaults[CONF_RF_PERIOD])
            )
        ] = duration
        schema[probatio.Required(CONF_RF_COUNT, default=defaults[CONF_RF_COUNT])] = (
            NumberSelector(
                NumberSelectorConfig(
                    min=1, max=100, step=1, mode=NumberSelectorMode.BOX
                )
            )
        )
    for field in FIELDS:
        key = f"sensor_{field}"
        schema[_suggest(key, defaults.get(key))] = EntitySelector(
            EntitySelectorConfig(domain="sensor")
        )
    return probatio.Schema(schema)


class _BeaconFlow:
    """The three form steps shared by the setup and options flows."""

    _with_callsign: bool
    _opts: dict[str, Any]
    _shown: dict[str, Any]

    # Provided by the Home Assistant flow base class.
    hass: Any

    def _callsign(self) -> str:
        raise NotImplementedError

    def _initial(self) -> dict[str, Any]:
        """Return the values the first form opens with."""
        return {}

    async def _finish(self) -> ConfigFlowResult:
        raise NotImplementedError

    def _defaults(self, user_input: dict[str, Any] | None) -> dict[str, Any]:
        """Combine defaults, earlier values and the last submission."""
        return DEFAULTS | self._initial() | self._opts | (user_input or {})

    async def _step_station(
        self, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            station: dict[str, Any] = {}
            if self._with_callsign:
                try:
                    station[CONF_CALLSIGN] = normalize_callsign(
                        user_input[CONF_CALLSIGN]
                    )
                except InvalidValue as err:
                    errors[CONF_CALLSIGN] = err.error_key
            try:
                station[CONF_TOCALL] = normalize_tocall(user_input[CONF_TOCALL])
            except InvalidValue as err:
                errors[CONF_TOCALL] = err.error_key
            try:
                station[CONF_COMMENT] = validate_comment(
                    user_input.get(CONF_COMMENT, "")
                )
            except InvalidValue as err:
                errors[CONF_COMMENT] = err.error_key
            station[CONF_IS_HOST] = user_input[CONF_IS_HOST].strip()
            station[CONF_IS_PORT] = int(user_input[CONF_IS_PORT])
            if not errors:
                callsign = station.pop(CONF_CALLSIGN, None)
                if callsign is not None:
                    await self._claim(callsign)
                else:
                    callsign = self._callsign()
                try:
                    await check_login(
                        station[CONF_IS_HOST], station[CONF_IS_PORT], callsign
                    )
                except AprsIsLoginError:
                    errors["base"] = "login_failed"
                except AprsIsError:
                    errors["base"] = "cannot_connect"
                else:
                    self._opts.update(station)
                    self._pending_callsign = callsign
                    return await self.async_step_radio()
        return self._show(
            self._station_step,
            station_schema(
                self._defaults(user_input), with_callsign=self._with_callsign
            ),
            errors,
        )

    async def _claim(self, callsign: str) -> None:
        """Reserve the callsign as unique ID (setup flow only)."""

    @property
    def _station_step(self) -> str:
        return "user" if self._with_callsign else "init"

    def _show(
        self, step_id: str, schema: probatio.Schema, errors: dict[str, str]
    ) -> ConfigFlowResult:
        return self.async_show_form(  # type: ignore[attr-defined]
            step_id=step_id, data_schema=schema, errors=errors
        )

    async def async_step_radio(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the Dire Wolf server and digipeater path."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input.get(CONF_AGW_HOST, "").strip()
            port = int(user_input[CONF_AGW_PORT])
            radio = {
                CONF_AGW_HOST: host,
                CONF_AGW_PORT: port,
                CONF_RADIO_PORT: int(user_input[CONF_RADIO_PORT]),
            }
            try:
                radio[CONF_PATH] = format_path(
                    parse_path(user_input.get(CONF_PATH, ""))
                )
            except InvalidValue as err:
                errors[CONF_PATH] = err.error_key
            if not errors and host:
                try:
                    await check_connect(host, port)
                except AgwpeError:
                    errors["base"] = "cannot_connect"
            if not errors:
                self._opts.update(radio)
                return await self.async_step_schedule()
        return self._show("radio", radio_schema(self._defaults(user_input)), errors)

    async def async_step_schedule(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the beacon timing and the weather sensors."""
        errors: dict[str, str] = {}
        rf = bool(self._opts.get(CONF_AGW_HOST))
        if user_input is not None:
            interval = _to_seconds(user_input[CONF_INTERVAL])
            schedule: dict[str, Any] = {CONF_INTERVAL: interval}
            if not rf:
                # Keep RF values so a later RF re-enable starts from them.
                for key in (CONF_RF_MODE, CONF_RF_PERIOD, CONF_RF_COUNT):
                    schedule[key] = self._defaults(None)[key]
            else:
                schedule[CONF_RF_MODE] = user_input[CONF_RF_MODE]
                schedule[CONF_RF_PERIOD] = _to_seconds(user_input[CONF_RF_PERIOD])
                schedule[CONF_RF_COUNT] = int(user_input[CONF_RF_COUNT])
            if not MIN_INTERVAL <= interval <= MAX_INTERVAL:
                errors[CONF_INTERVAL] = "invalid_interval"
            elif rf:
                try:
                    rf_every(
                        interval,
                        schedule[CONF_RF_MODE],
                        schedule[CONF_RF_PERIOD],
                        schedule[CONF_RF_COUNT],
                    )
                except ScheduleError as err:
                    errors["base"] = err.error_key
            if not errors:
                for key in [k for k in self._opts if k.startswith("sensor_")]:
                    del self._opts[key]
                self._opts.update(schedule)
                for field in FIELDS:
                    key = f"sensor_{field}"
                    if user_input.get(key):
                        self._opts[key] = user_input[key]
                return await self._finish()
            shown = {
                k: v
                for k, v in user_input.items()
                if k not in (CONF_INTERVAL, CONF_RF_PERIOD)
            } | {
                CONF_INTERVAL: interval,
                CONF_RF_PERIOD: _to_seconds(user_input.get(CONF_RF_PERIOD, {}))
                or self._defaults(None)[CONF_RF_PERIOD],
            }
            defaults = self._defaults(None) | shown
        else:
            defaults = self._defaults(None)
        return self._show("schedule", schedule_schema(defaults, rf=rf), errors)


class AprsBeaconConfigFlow(_BeaconFlow, ConfigFlow, domain=DOMAIN):
    """Add a beaconing station."""

    VERSION = 1
    _with_callsign = True

    def __init__(self) -> None:
        """Start with no collected values."""
        self._opts = {}
        self._pending_callsign = ""

    def _callsign(self) -> str:
        return self._pending_callsign

    async def _claim(self, callsign: str) -> None:
        await self.async_set_unique_id(callsign)
        self._abort_if_unique_id_configured()

    async def _finish(self) -> ConfigFlowResult:
        return self.async_create_entry(
            title=f"APRS Beacon {self._pending_callsign}",
            data={CONF_CALLSIGN: self._pending_callsign},
            options=self._opts,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the station details."""
        return await self._step_station(user_input)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start when the APRS-IS server keeps rejecting the login."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Check the login, on another server if given, and reload the entry.

        The passcode follows from the callsign, so only the server can change.
        """
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        callsign = entry.data[CONF_CALLSIGN]
        shown = {**entry.options, **(user_input or {})}
        if user_input is not None:
            server = {
                CONF_IS_HOST: user_input[CONF_IS_HOST].strip(),
                CONF_IS_PORT: int(user_input[CONF_IS_PORT]),
            }
            try:
                await check_login(server[CONF_IS_HOST], server[CONF_IS_PORT], callsign)
            except AprsIsLoginError:
                errors["base"] = "login_failed"
            except AprsIsError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    entry, options={**entry.options, **server}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=probatio.Schema(
                {
                    probatio.Required(
                        CONF_IS_HOST, default=shown[CONF_IS_HOST]
                    ): TextSelector(),
                    probatio.Required(
                        CONF_IS_PORT, default=shown[CONF_IS_PORT]
                    ): _port(),
                }
            ),
            description_placeholders={"callsign": callsign},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> AprsBeaconOptionsFlow:
        """Return the options form."""
        return AprsBeaconOptionsFlow()


class AprsBeaconOptionsFlow(_BeaconFlow, OptionsFlowWithReload):
    """Change a station's settings."""

    _with_callsign = False

    def __init__(self) -> None:
        """Start with no collected values."""
        self._opts = {}

    def _callsign(self) -> str:
        return self.config_entry.data[CONF_CALLSIGN]

    def _initial(self) -> dict[str, Any]:
        return dict(self.config_entry.options)

    async def _finish(self) -> ConfigFlowResult:
        return self.async_create_entry(data=self._opts)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the station details."""
        return await self._step_station(user_input)
