"""APRS validation, passcode and packet text. No Home Assistant imports."""

from __future__ import annotations

import re
from dataclasses import dataclass

_CALLSIGN_RE = re.compile(r"^[A-Z0-9]{1,6}(-([1-9]|1[0-5]))?$")
_TOCALL_RE = re.compile(r"^[A-Z0-9]{1,6}$")

MAX_PATH_ENTRIES = 8
# 256 minus the longest prefix: 20 position + 36 weather + 9 altitude.
MAX_COMMENT_LEN = 191


class InvalidValue(ValueError):
    """A user-supplied value failed validation."""

    def __init__(self, error_key: str) -> None:
        super().__init__(error_key)
        self.error_key = error_key


def normalize_callsign(value: str) -> str:
    """Return the callsign (optional SSID 1-15) uppercased, or raise."""
    call = value.strip().upper()
    if not _CALLSIGN_RE.match(call):
        raise InvalidValue("invalid_callsign")
    return call


def normalize_tocall(value: str) -> str:
    """Return the destination callsign uppercased, or raise."""
    tocall = value.strip().upper()
    if not _TOCALL_RE.match(tocall):
        raise InvalidValue("invalid_tocall")
    return tocall


def parse_path(value: str) -> list[str]:
    """Parse a comma-separated digipeater path."""
    path = [part.strip().upper() for part in value.split(",")]
    path = [part for part in path if part]
    if len(path) > MAX_PATH_ENTRIES or not all(_CALLSIGN_RE.match(p) for p in path):
        raise InvalidValue("invalid_path")
    return path


def format_path(path: list[str]) -> str:
    """Join a digipeater path for display and storage."""
    return ",".join(path)


def validate_comment(value: str) -> str:
    """Return the stripped comment if it is printable ASCII and short enough."""
    comment = value.strip()
    if any(not 0x20 <= ord(ch) <= 0x7E for ch in comment):
        raise InvalidValue("invalid_comment")
    if len(comment) > MAX_COMMENT_LEN:
        raise InvalidValue("comment_too_long")
    return comment


def passcode(callsign: str) -> int:
    """Return the APRS-IS passcode for a callsign (SSID ignored)."""
    base = callsign.upper().split("-")[0]
    code = 0x73E2
    for i, char in enumerate(base):
        code ^= ord(char) << 8 if i % 2 == 0 else ord(char)
    return code & 0x7FFF


@dataclass(frozen=True)
class Weather:
    """Weather values in APRS units; None means unknown."""

    wind_direction: float | None = None  # degrees
    wind_speed: float | None = None  # mph
    wind_gust: float | None = None  # mph
    temperature: float | None = None  # degrees F
    rain_hour: float | None = None  # inches
    rain_24h: float | None = None  # inches
    rain_midnight: float | None = None  # inches
    humidity: float | None = None  # percent
    pressure: float | None = None  # hPa

    def is_empty(self) -> bool:
        """Return True when every value is unknown."""
        return all(getattr(self, name) is None for name in self.__dataclass_fields__)


def _degrees_minutes(value: float) -> tuple[int, float]:
    """Split an absolute coordinate into degrees and minutes, carrying 60."""
    degrees = int(value)
    minutes = round((value - degrees) * 60, 2)
    if minutes >= 60:
        degrees += 1
        minutes = 0.0
    return degrees, minutes


def format_latitude(lat: float) -> str:
    """Format latitude as DDMM.mmN."""
    degrees, minutes = _degrees_minutes(abs(lat))
    return f"{degrees:02d}{minutes:05.2f}{'N' if lat >= 0 else 'S'}"


def format_longitude(lon: float) -> str:
    """Format longitude as DDDMM.mmW."""
    degrees, minutes = _degrees_minutes(abs(lon))
    return f"{degrees:03d}{minutes:05.2f}{'E' if lon >= 0 else 'W'}"


def _clamped(value: float, low: int, high: int) -> int:
    return max(low, min(high, round(value)))


def _required(value: float | None, low: int, high: int) -> str:
    if value is None:
        return "..."
    return f"{_clamped(value, low, high):03d}"


def _optional(
    tag: str, value: float | None, scale: float, low: int, high: int, width: int
) -> str:
    if value is None:
        return ""
    return f"{tag}{_clamped(value * scale, low, high):0{width}d}"


def build_info(
    latitude: float,
    longitude: float,
    elevation_m: float,
    weather: Weather,
    comment: str,
) -> str:
    """Build the APRS info field for a position plus weather report."""
    info = f"!{format_latitude(latitude)}/{format_longitude(longitude)}_"
    info += f"{_required(weather.wind_direction, 0, 360)}/"
    info += f"{_required(weather.wind_speed, 0, 999)}"
    info += f"g{_required(weather.wind_gust, 0, 999)}"
    info += f"t{_required(weather.temperature, -99, 999)}"
    info += _optional("r", weather.rain_hour, 100, 0, 999, 3)
    info += _optional("p", weather.rain_24h, 100, 0, 999, 3)
    info += _optional("P", weather.rain_midnight, 100, 0, 999, 3)
    if weather.humidity is not None:
        humidity = _clamped(weather.humidity, 1, 100)
        info += f"h{humidity % 100:02d}"
    info += _optional("b", weather.pressure, 10, 0, 99999, 5)
    feet = _clamped(elevation_m * 3.28084, -99999, 999999)
    return f"{info}/A={feet:06d}{comment}"


def aprs_is_line(callsign: str, tocall: str, info: str) -> str:
    """Return the line to send to APRS-IS."""
    return f"{callsign}>{tocall},TCPIP*:{info}\r\n"
