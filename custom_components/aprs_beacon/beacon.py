"""The beacon scheduler: decides each slot between RF and APRS-IS."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .agwpe import AgwpeError, build_frame, send_frame
from .aprs import aprs_is_line, build_info, parse_path
from .aprsis import AprsIsError, AprsIsLoginError, send_packet
from .const import (
    CONF_AGW_HOST,
    CONF_AGW_PORT,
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
    FIELDS,
    MAX_LOGIN_REJECTIONS,
    MIN_RF_PERIOD,
    RF_MODE_PERIOD,
)
from .weather import read_weather

_LOGGER = logging.getLogger(__name__)


class ScheduleError(ValueError):
    """The beacon schedule is not valid."""

    def __init__(self, error_key: str) -> None:
        super().__init__(error_key)
        self.error_key = error_key


def rf_every(interval_s: int, mode: str, period_s: int, count: int) -> int:
    """Return N, the number of beacon slots per RF beacon."""
    if mode == RF_MODE_PERIOD:
        if period_s % interval_s != 0:
            raise ScheduleError("rf_period_not_multiple")
        every = period_s // interval_s
    else:
        every = count
    if every < 1 or every * interval_s < MIN_RF_PERIOD:
        raise ScheduleError("rf_too_frequent")
    return every


@dataclass(frozen=True)
class BeaconResult:
    """The outcome of one beacon attempt."""

    time: datetime
    method: str  # "rf" or "aprs_is"
    ok: bool
    error: str | None
    fallback: bool
    packet: str | None


class Beaconer:
    """Sends beacons for one config entry."""

    def __init__(
        self,
        hass: HomeAssistant,
        callsign: str,
        options: Mapping[str, Any],
        on_login_rejected: Callable[[], None] | None = None,
    ) -> None:
        self.hass = hass
        self.callsign = callsign
        self._options = options
        self._interval = int(options[CONF_INTERVAL])
        self._sensors = {
            field: options[f"sensor_{field}"]
            for field in FIELDS
            if options.get(f"sensor_{field}")
        }
        self._path = parse_path(options.get(CONF_PATH) or "")
        self._warned: set[str] = set()
        self._lock = asyncio.Lock()
        self._rejections = 0
        self._on_login_rejected = on_login_rejected
        self.login_rejected = False
        self._counter = 0
        self._listeners: list[Callable[[], None]] = []
        self._unsub: Callable[[], None] | None = None
        self.rf_configured = bool(options.get(CONF_AGW_HOST))
        # Stored RF settings are ignored (and may be stale) without a host.
        self._every = (
            rf_every(
                self._interval,
                options[CONF_RF_MODE],
                int(options.get(CONF_RF_PERIOD) or 0),
                int(options.get(CONF_RF_COUNT) or 0),
            )
            if self.rf_configured
            else 0
        )
        # Off until the switch entity sets it, so a disabled switch means no RF.
        self.rf_enabled = False
        self.last: BeaconResult | None = None

    def add_listener(self, callback: Callable[[], None]) -> Callable[[], None]:
        """Call back after each result; return a function that removes it."""
        self._listeners.append(callback)

        def remove() -> None:
            if callback in self._listeners:
                self._listeners.remove(callback)

        return remove

    def start(self) -> None:
        """Start the interval timer. The first beacon is the first tick."""
        self._unsub = async_track_time_interval(
            self.hass, self.async_tick, timedelta(seconds=self._interval)
        )

    def stop(self) -> None:
        """Stop the interval timer."""
        if self._unsub is not None:
            self._unsub()
            self._unsub = None

    async def async_tick(self, now: datetime | None = None) -> None:
        """Send the beacon for one slot."""
        # Slots count from 1, so the first RF beacon is the Nth tick. The counter advances on every tick, even a skipped one, so the RF
        # cadence stays aligned to the wall clock.
        self._counter += 1
        slot = self._counter
        if self._lock.locked():
            _LOGGER.warning("Previous beacon still in progress; skipping this slot")
            return
        async with self._lock:
            await self._beacon(rf_slot=self.rf_configured and slot % self._every == 0)

    async def async_send_now(self) -> None:
        """Send one beacon over APRS-IS; the slot counter is untouched."""
        if self._lock.locked():
            _LOGGER.warning("Beacon already in progress; ignoring request")
            return
        async with self._lock:
            await self._beacon(rf_slot=False)

    async def async_send_rf_now(self) -> None:
        """Send one beacon over RF only; the slot counter is untouched.

        Refused (and recorded) while the RF switch is off; no APRS-IS fallback.
        """
        if not self.rf_configured:
            _LOGGER.warning("RF is not configured; ignoring RF beacon request")
            return
        if self._lock.locked():
            _LOGGER.warning("Beacon already in progress; ignoring request")
            return
        async with self._lock:
            await self._beacon(rf_slot=True, force_rf=True)

    def _record(
        self,
        method: str,
        ok: bool,
        error: str | None,
        fallback: bool,
        packet: str | None,
    ) -> None:
        self.last = BeaconResult(dt_util.utcnow(), method, ok, error, fallback, packet)
        for callback in list(self._listeners):
            callback()

    async def _beacon(self, rf_slot: bool, force_rf: bool = False) -> None:
        options = self._options
        if force_rf and not self.rf_enabled:
            self._record("rf", False, "RF beacon switch is off", False, None)
            return
        weather = read_weather(self.hass, self._sensors, self._warned)
        if weather.is_empty():
            method = "rf" if force_rf else "aprs_is"
            self._record(method, False, "no weather data", False, None)
            return
        config = self.hass.config
        info = build_info(
            config.latitude,
            config.longitude,
            config.elevation,
            weather,
            options.get(CONF_COMMENT) or "",
        )
        tocall = options[CONF_TOCALL]
        fallback = False
        if rf_slot:
            if self.rf_enabled:
                frame = build_frame(
                    int(options[CONF_RADIO_PORT]),
                    self.callsign,
                    tocall,
                    self._path,
                    info,
                )
                try:
                    await send_frame(
                        options[CONF_AGW_HOST], int(options[CONF_AGW_PORT]), frame
                    )
                except AgwpeError as err:
                    if force_rf or self.login_rejected:
                        _LOGGER.warning("RF beacon failed: %s", err)
                        self._record("rf", False, str(err), False, info)
                        return
                    _LOGGER.warning("RF beacon failed, using APRS-IS: %s", err)
                else:
                    self._record("rf", True, None, False, info)
                    return
            fallback = True
        if self.login_rejected:
            return
        line = aprs_is_line(self.callsign, tocall, info)
        try:
            await send_packet(
                options[CONF_IS_HOST], int(options[CONF_IS_PORT]), self.callsign, line
            )
        except AprsIsLoginError as err:
            _LOGGER.warning("APRS-IS beacon failed: %s", err)
            self._record("aprs_is", False, str(err), fallback, info)
            self._login_was_rejected()
        except AprsIsError as err:
            _LOGGER.warning("APRS-IS beacon failed: %s", err)
            self._record("aprs_is", False, str(err), fallback, info)
        else:
            self._rejections = 0
            self._record("aprs_is", True, None, fallback, info)

    def _login_was_rejected(self) -> None:
        """Stop using APRS-IS once the login keeps being rejected.

        The default server name rotates between servers, so one rejection may
        be a fault of a single server. RF beacons go on. Reloading the entry
        starts APRS-IS again.
        """
        self._rejections += 1
        if self._rejections < MAX_LOGIN_REJECTIONS:
            return
        self.login_rejected = True
        _LOGGER.error(
            "APRS-IS rejected the login %s times; no more beacons are sent to it",
            self._rejections,
        )
        if self._on_login_rejected:
            self._on_login_rejected()
