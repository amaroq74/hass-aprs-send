"""Tests for the APRS packet module."""

import pytest

from custom_components.aprs_beacon.aprs import (
    InvalidValue,
    Weather,
    aprs_is_line,
    build_info,
    format_latitude,
    format_longitude,
    normalize_callsign,
    normalize_tocall,
    parse_path,
    passcode,
    validate_comment,
)

LAT, LON, ELEV = 37.5, -122.0833333, 30


def test_passcode():
    assert passcode("N0CALL") == 13023
    assert passcode("n0call-13") == 13023


def test_normalize_callsign():
    assert normalize_callsign(" n0call-13 ") == "N0CALL-13"
    assert normalize_callsign("N0CALL") == "N0CALL"
    for bad in ("N0CALL-16", "N0CALL-0", "TOOLONG1", "", "N0 CALL"):
        with pytest.raises(InvalidValue) as err:
            normalize_callsign(bad)
        assert err.value.error_key == "invalid_callsign"


def test_normalize_tocall():
    assert normalize_tocall("apzhab") == "APZHAB"
    for bad in ("APZHAB-1", ""):
        with pytest.raises(InvalidValue) as err:
            normalize_tocall(bad)
        assert err.value.error_key == "invalid_tocall"


def test_parse_path():
    assert parse_path(" wide1-1, WIDE2-1 ") == ["WIDE1-1", "WIDE2-1"]
    assert parse_path("") == []
    for bad in (",".join(["WIDE1-1"] * 9), "WIDE1-1,BAD CALL"):
        with pytest.raises(InvalidValue) as err:
            parse_path(bad)
        assert err.value.error_key == "invalid_path"


def test_validate_comment():
    assert validate_comment("Test") == "Test"
    assert validate_comment("x" * 191) == "x" * 191
    with pytest.raises(InvalidValue) as err:
        validate_comment("x" * 192)
    assert err.value.error_key == "comment_too_long"


def test_validate_comment_rejects_non_ascii_and_control():
    for bad in ("Café", "a\tb"):
        with pytest.raises(InvalidValue) as err:
            validate_comment(bad)
        assert err.value.error_key == "invalid_comment"


def test_format_position():
    assert format_latitude(37.5) == "3730.00N"
    assert format_longitude(-122.0833333) == "12205.00W"
    assert format_latitude(-33.8675) == "3352.05S"
    assert format_longitude(151.207) == "15112.42E"
    assert format_latitude(0.0) == "0000.00N"
    assert format_longitude(-0.5) == "00030.00W"


def test_format_position_minute_carry():
    assert format_latitude(37.999999) == "3800.00N"
    assert format_longitude(-122.9999999) == "12300.00W"


def test_build_info_full():
    weather = Weather(220, 4.4, 10.6, 58.4, 0.0, 0.12, 0.05, 87, 1013.3)
    assert (
        build_info(LAT, LON, ELEV, weather, "Test")
        == "!3730.00N/12205.00W_220/004g011t058r000p012P005h87b10133/A=000098Test"
    )


def test_build_info_unknown_fields():
    assert (
        build_info(LAT, LON, ELEV, Weather(temperature=50), "")
        == "!3730.00N/12205.00W_.../...g...t050/A=000098"
    )


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("temperature", -5, "t-05"),
        ("temperature", -12, "t-12"),
        ("temperature", -150, "t-99"),
        ("temperature", 1200, "t999"),
        ("humidity", 100, "h00"),
        ("humidity", 0, "h01"),
        ("humidity", 55.4, "h55"),
        ("rain_24h", 12.0, "p999"),
        ("pressure", 200000, "b99999"),
        ("wind_direction", 400, "_360/"),
        ("wind_direction", -10, "_000/"),
    ],
)
def test_build_info_clamping(field, value, expected):
    info = build_info(LAT, LON, ELEV, Weather(**{field: value}), "")
    assert expected in info


def test_build_info_negative_elevation():
    assert "/A=-00033" in build_info(LAT, LON, -10, Weather(temperature=50), "")


def test_aprs_is_line():
    assert aprs_is_line("N0CALL-13", "APZHAB", "!x") == "N0CALL-13>APZHAB,TCPIP*:!x\r\n"
