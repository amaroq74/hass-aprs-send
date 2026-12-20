# APRS Beacon Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A HACS-installable Home Assistant integration that sends APRS position-plus-weather beacons from HA sensors to APRS-IS on an interval, and every Nth beacon over RF through Dire Wolf's AGWPE port, with an RF on/off switch.

**Architecture:** Three pure modules with no Home Assistant imports: `aprs.py` (validation, passcode, packet text), `aprsis.py` (APRS-IS login and send over asyncio streams) and `agwpe.py` (AGWPE frame building and send). `weather.py` reads and unit-converts sensors into an `aprs.Weather`. `beacon.py` holds one `Beaconer` per config entry: it owns the interval timer, the slot counter, the RF/fallback decision and the last result. Three entities (RF switch, last-beacon sensor, send-now button) sit on top. A three-step config flow and a matching options flow (`OptionsFlowWithReload`) store everything except the callsign in `entry.options`.

**Tech Stack:** Python 3.14, Home Assistant 2026.10.4+, asyncio streams, pytest + `pytest-homeassistant-custom-component==0.13.375`, ruff.

**Spec:** `docs/superpowers/specs/2026-12-19-aprs-beacon-design.md`

## Global Constraints

- Repo root: `/amaroq/home/ryan/projects/hass-aprs-send` (branch `main`). All paths are relative to it. Run commands from the root with `source .venv/bin/activate`.
- Domain `aprs_beacon`; name `APRS Beacon`; code in `custom_components/aprs_beacon/`.
- Manifest: `config_flow: true`, `integration_type: service`, `iot_class: cloud_push`, no `requirements`, `version: 0.1.0`, codeowners `@amaroq74`, documentation `https://github.com/amaroq74/hass-aprs-send`, issue tracker `https://github.com/amaroq74/hass-aprs-send/issues`.
- `hacs.json`: `{"name": "APRS Beacon", "homeassistant": "2026.10.4", "render_readme": true}`.
- Mirror `~/projects/hass-psk-reporter` for tooling, test helpers, `entry.runtime_data`, `has_entity_name`, `OptionsFlowWithReload`. Copy from it when in doubt. GPLv3 `LICENSE` copied from it.
- `aprs.py`, `aprsis.py`, `agwpe.py` must not import `homeassistant`.
- Tests never touch the real network. Fake servers listen on `127.0.0.1` port 0 (the test plugin allows only that host); use the literal `127.0.0.1`, not `localhost`.
- Tests use made-up callsigns (`N0CALL`, `N0CALL-13`) and the made-up location latitude 37.5, longitude -122.0833333, elevation 30 m. Never commit the owner's coordinates or secrets.
- RF must never be sent while the RF switch is off.
- Delivery ends at local commits. Do not push or tag.
- Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Home location whose minutes round up to 60** (latitude 37.999999): must print `3800.00N`, never `3760.00N`. Tested in Task 1 (`test_format_position_minute_carry`).
2. **A sensor reporting `nan` or `inf`**: `float()` accepts these, then `round()` crashes the beacon. Must be treated as unknown. Tested in Task 4 (`test_read_weather_non_finite_is_unknown`).
3. **A comment with non-ASCII or control characters** (`Café`, a tab): would fail to encode at send time, every slot. Must be rejected in the form. Tested in Task 1 (`test_validate_comment_rejects_non_ascii_and_control`).
4. **Clearing a field in the options flow** (emptying the Dire Wolf host, clearing a sensor picker): must actually remove it, not keep the old value. Tested in Task 7 (`test_options_clear_rf_and_sensor`).
5. **Re-adding the same callsign typed differently** (` n0call-13 `): must abort `already_configured`. Tested in Task 7 (`test_duplicate_callsign_any_case`).

---

### Task 1: Tooling and the APRS packet module

**Files:**
- Create: `pyproject.toml`, `requirements_test.txt`, `.gitignore`, `LICENSE`, `hacs.json`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`
- Create: `custom_components/aprs_beacon/__init__.py` (docstring only for now), `custom_components/aprs_beacon/manifest.json`, `custom_components/aprs_beacon/const.py`, `custom_components/aprs_beacon/aprs.py`
- Create: `tests/__init__.py`, `tests/conftest.py`, `tests/test_aprs.py`

**Interfaces:**
- Produces (`const.py`):
  - `DOMAIN = "aprs_beacon"`
  - Keys: `CONF_CALLSIGN = "callsign"`, `CONF_TOCALL = "tocall"`, `CONF_COMMENT = "comment"`, `CONF_IS_HOST = "aprs_is_host"`, `CONF_IS_PORT = "aprs_is_port"`, `CONF_AGW_HOST = "agwpe_host"`, `CONF_AGW_PORT = "agwpe_port"`, `CONF_RADIO_PORT = "radio_port"`, `CONF_PATH = "path"`, `CONF_INTERVAL = "interval"` (seconds), `CONF_RF_MODE = "rf_mode"`, `CONF_RF_PERIOD = "rf_period"` (seconds), `CONF_RF_COUNT = "rf_count"`.
  - `RF_MODE_PERIOD = "period"`, `RF_MODE_COUNT = "count"`.
  - `FIELDS = ("wind_direction", "wind_speed", "wind_gust", "temperature", "rain_hour", "rain_24h", "rain_midnight", "humidity", "pressure")`; sensor option key for a field is `f"sensor_{field}"`.
  - Defaults: `DEFAULT_TOCALL = "APZHAB"`, `DEFAULT_IS_HOST = "rotate.aprs.net"`, `DEFAULT_IS_PORT = 14580`, `DEFAULT_AGW_PORT = 8000`, `DEFAULT_RADIO_PORT = 0`, `DEFAULT_PATH = "WIDE1-1,WIDE2-1"`, `DEFAULT_INTERVAL = 300`, `MIN_INTERVAL = 300`, `MAX_INTERVAL = 3600`, `DEFAULT_RF_MODE = RF_MODE_PERIOD`, `DEFAULT_RF_PERIOD = 1200`, `DEFAULT_RF_COUNT = 4`, `MIN_RF_PERIOD = 600`.
- Produces (`aprs.py`):
  - `class InvalidValue(ValueError)` with attribute `error_key: str`.
  - `def normalize_callsign(value: str) -> str`: strip, uppercase, match `^[A-Z0-9]{1,6}(-([1-9]|1[0-5]))?$`, else `InvalidValue("invalid_callsign")`.
  - `def normalize_tocall(value: str) -> str`: strip, uppercase, match `^[A-Z0-9]{1,6}$`, else `InvalidValue("invalid_tocall")`.
  - `def parse_path(value: str) -> list[str]`: split on commas, strip each, uppercase, drop empties; each must match the callsign pattern; more than 8 → `InvalidValue("invalid_path")`. `""` → `[]`.
  - `def format_path(path: list[str]) -> str`: `",".join(path)`.
  - `MAX_COMMENT_LEN = 191` (256 minus the 65-character longest prefix: 20 position + 36 weather + 9 altitude).
  - `def validate_comment(value: str) -> str`: strip; characters must be printable ASCII `0x20`–`0x7E`, else `InvalidValue("invalid_comment")`; longer than `MAX_COMMENT_LEN` → `InvalidValue("comment_too_long")`.
  - `def passcode(callsign: str) -> int`: the spec's algorithm over the uppercase callsign without SSID.
  - `@dataclass(frozen=True) class Weather` with fields `wind_direction`, `wind_speed`, `wind_gust`, `temperature`, `rain_hour`, `rain_24h`, `rain_midnight`, `humidity`, `pressure`, all `float | None = None`, in APRS units (degrees, mph, °F, inches, inches, inches, %, hPa). Method `def is_empty(self) -> bool` (all `None`).
  - `def format_latitude(lat: float) -> str` (`DDMM.mmN`), `def format_longitude(lon: float) -> str` (`DDDMM.mmW`).
  - `def build_info(latitude: float, longitude: float, elevation_m: float, weather: Weather, comment: str) -> str`.
  - `def aprs_is_line(callsign: str, tocall: str, info: str) -> str`: `f"{callsign}>{tocall},TCPIP*:{info}\r\n"`.
- Produces (`tests/conftest.py`): autouse `_custom_integrations(enable_custom_integrations)` fixture. Later tasks add to it.

- [ ] **Step 1: Tooling**

`python3.14 -m venv .venv`. Copy `pyproject.toml`, `.gitignore`, `requirements_test.txt`, `LICENSE` and both workflows from `~/projects/hass-psk-reporter`, replacing `psk_reporter` with `aprs_beacon` in `release.yml`. Write `hacs.json` and `manifest.json` from Global Constraints. `pip install -r requirements_test.txt`.

- [ ] **Step 2: Write the failing tests in `tests/test_aprs.py`**

- `test_passcode`: `passcode("N0CALL") == 13023`, `passcode("n0call-13") == 13023`.
- `test_normalize_callsign`: `" n0call-13 "` → `"N0CALL-13"`, `"N0CALL"` → `"N0CALL"`; `"N0CALL-16"`, `"N0CALL-0"`, `"TOOLONG1"`, `""`, `"N0 CALL"` raise with `error_key == "invalid_callsign"`.
- `test_normalize_tocall`: `"apzhab"` → `"APZHAB"`; `"APZHAB-1"`, `""` raise `invalid_tocall`.
- `test_parse_path`: `" wide1-1, WIDE2-1 "` → `["WIDE1-1", "WIDE2-1"]`; `""` → `[]`; 9 entries and `"WIDE1-1,BAD CALL"` raise `invalid_path`.
- `test_validate_comment`: `"Test"` → `"Test"`; `"x" * 191` passes; `"x" * 192` raises `comment_too_long`.
- `test_validate_comment_rejects_non_ascii_and_control`: `"Café"` and `"a\tb"` raise `invalid_comment`.
- `test_format_position`: `(37.5, -122.0833333)` → `"3730.00N"`, `"12205.00W"`; `(-33.8675, 151.207)` → `"3352.05S"`, `"15112.42E"`; `(0.0, -0.5)` → `"0000.00N"`, `"00030.00W"`.
- `test_format_position_minute_carry`: `format_latitude(37.999999) == "3800.00N"`, `format_longitude(-122.9999999) == "12300.00W"`.
- `test_build_info_full`: `Weather(220, 4.4, 10.6, 58.4, 0.0, 0.12, 0.05, 87, 1013.3)`, location (37.5, -122.0833333), 30 m, comment `"Test"` → `"!3730.00N/12205.00W_220/004g011t058r000p012P005h87b10133/A=000098Test"`.
- `test_build_info_unknown_fields`: `Weather(temperature=50)` with comment `""` → `"!3730.00N/12205.00W_.../...g...t050/A=000098"` (optional fields left out, required ones `...`).
- `test_build_info_clamping`: parametrized single-field checks on the substring produced: temperature -5 → `t-05`, -12 → `t-12`, -150 → `t-99`, 1200 → `t999`; humidity 100 → `h00`, 0 → `h01`, 55.4 → `h55`; rain_24h 12.0 → `p999`; pressure 200000 → `b99999`; wind_direction 400 → `_360/`, -10 → `_000/`.
- `test_build_info_negative_elevation`: elevation -10 m → contains `/A=-00033`.
- `test_aprs_is_line`: `aprs_is_line("N0CALL-13", "APZHAB", "!x")` → `"N0CALL-13>APZHAB,TCPIP*:!x\r\n"`.

- [ ] **Step 3: Run them to make sure they fail**

Run: `pytest tests/test_aprs.py -v`. Expected: collection error, `aprs` has no such names.

- [ ] **Step 4: Implement `const.py` and `aprs.py`**

Rounding uses Python's `round()`, then clamps to the spec table's ranges. Position: compute minutes from the absolute value, round minutes to 2 places first, and if they reach 60.00 carry one degree. Elevation: `round(elevation_m * 3.28084)`, clamped to -99999…999999, formatted `f"{ft:06d}"`. Packet layout and order exactly as the spec's Packet section.

- [ ] **Step 5: Run the tests and lint**

Run: `pytest tests/test_aprs.py -v && ruff check . && ruff format --check .`. Expected: all pass, no lint findings.

- [ ] **Step 6: Commit**

`git add -A && git commit -m "feat: tooling and APRS packet module"` (with the Co-Authored-By trailer).

---

### Task 2: APRS-IS sender

**Files:**
- Create: `custom_components/aprs_beacon/aprsis.py`, `tests/test_aprsis.py`
- Modify: `tests/conftest.py`

**Interfaces:**
- Consumes: `aprs.passcode`.
- Produces (`aprsis.py`):
  - `SOFTWARE = "HomeAssistant-aprs_beacon 0.1.0"`
  - `class AprsIsError(Exception)`, `class AprsIsLoginError(AprsIsError)`.
  - `async def check_login(host: str, port: int, callsign: str, *, timeout: float = 15.0) -> None`: connect, log in, close.
  - `async def send_packet(host: str, port: int, callsign: str, line: str, *, timeout: float = 15.0) -> None`: connect, log in, write `line`, drain, close.
  - Login line: `f"user {callsign} pass {passcode(callsign)} vers {SOFTWARE}\r\n"`. After sending it, read lines until one starts with `# logresp`. Verified when that line contains ` verified` and not `unverified`; otherwise `AprsIsLoginError`. EOF before a `# logresp` line → `AprsIsError`. `OSError` and `TimeoutError` → `AprsIsError`. The whole exchange is under `asyncio.timeout(timeout)`. The writer is closed on every path.
- Produces (`tests/conftest.py`): `class FakeServer` with `.port: int` and `.received: bytes`, and an async fixture factory `fake_server` that takes a handler `async (reader, writer) -> None`, starts `asyncio.start_server` on `127.0.0.1` port 0, records everything read into `.received`, and closes on teardown. Used again in Tasks 3 and 9's tests.

- [ ] **Step 1: Write the failing tests**

All use a fake server that writes `"# aprsc 2.1.19 test\r\n"` first, then reads the login line, then replies as below:
- `test_send_packet_verified`: reply `"# logresp N0CALL-13 verified, server T2TEST\r\n"` → `received == b"user N0CALL-13 pass 13023 vers HomeAssistant-aprs_beacon 0.1.0\r\nN0CALL-13>APZHAB,TCPIP*:!x\r\n"`.
- `test_send_packet_unverified`: reply `"# logresp N0CALL-13 unverified, server T2TEST\r\n"` → raises `AprsIsLoginError`; `received` is only the login line, and the server then reads EOF (the client closed the connection).
- `test_check_login_verified` / `test_check_login_unverified`: same two replies, no packet written.
- `test_server_closes_before_logresp`: server closes after the banner → `AprsIsError` (not `AprsIsLoginError`).
- `test_server_silent_times_out`: server never writes → with `timeout=0.2`, raises `AprsIsError` within 1 s.
- `test_connection_refused`: start and close a server to get a free port, connect to it → `AprsIsError`.

- [ ] **Step 2: Run them to make sure they fail**

Run: `pytest tests/test_aprsis.py -v`. Expected: import error.

- [ ] **Step 3: Implement `aprsis.py` and the `fake_server` fixture**

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_aprsis.py -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat: APRS-IS sender"`.

---

### Task 3: AGWPE sender

**Files:**
- Create: `custom_components/aprs_beacon/agwpe.py`, `tests/test_agwpe.py`

**Interfaces:**
- Consumes: `fake_server` fixture (Task 2).
- Produces (`agwpe.py`):
  - `class AgwpeError(Exception)`.
  - `def build_frame(radio_port: int, call_from: str, call_to: str, path: list[str], info: str) -> bytes`: header `struct.pack("<B3xBxBx10s10sII", radio_port, kind, 0xF0, call_from, call_to, len(data), 0)` where `kind` is `ord("V")` with a path, `ord("M")` without; `V` data = `bytes([len(path)])` + each digi as 10 bytes NUL-padded + info; `M` data = info. ASCII-encoded, no trailing CR/LF.
  - `async def send_frame(host: str, port: int, frame: bytes, *, timeout: float = 10.0) -> None`: connect, write, drain, close. `OSError`/`TimeoutError` → `AgwpeError`.
  - `async def check_connect(host: str, port: int, *, timeout: float = 10.0) -> None`: connect and close; errors → `AgwpeError`.

- [ ] **Step 1: Write the failing tests**

- `test_build_frame_v`: `build_frame(0, "N0CALL-13", "APZHAB", ["WIDE1-1", "WIDE2-1"], "!x")` equals the literal
  `b"\x00\x00\x00\x00" b"V\x00" b"\xf0\x00" b"N0CALL-13\x00" b"APZHAB\x00\x00\x00\x00" b"\x17\x00\x00\x00" b"\x00\x00\x00\x00" b"\x02" b"WIDE1-1\x00\x00\x00" b"WIDE2-1\x00\x00\x00" b"!x"`.
- `test_build_frame_m`: `build_frame(1, "N0CALL-13", "APZHAB", [], "!x")` equals
  `b"\x01\x00\x00\x00" b"M\x00" b"\xf0\x00" b"N0CALL-13\x00" b"APZHAB\x00\x00\x00\x00" b"\x02\x00\x00\x00" b"\x00\x00\x00\x00" b"!x"`.
- `test_send_frame_delivers_bytes`: fake server reads to EOF → `received == frame`.
- `test_send_frame_connection_refused`: free closed port → `AgwpeError`.
- `test_check_connect`: succeeds against a fake server; refused port → `AgwpeError`.

- [ ] **Step 2: Run them to make sure they fail**

Run: `pytest tests/test_agwpe.py -v`. Expected: import error.

- [ ] **Step 3: Implement `agwpe.py`**

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_agwpe.py -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat: AGWPE sender"`.

---

### Task 4: Reading and converting sensors

**Files:**
- Create: `custom_components/aprs_beacon/weather.py`, `tests/test_weather.py`

**Interfaces:**
- Consumes: `aprs.Weather`, `const.FIELDS`.
- Produces (`weather.py`):
  - `def read_weather(hass: HomeAssistant, sensors: Mapping[str, str], warned: set[str]) -> Weather`: `sensors` maps field name (from `FIELDS`) to entity ID; missing fields are unknown. `warned` holds entity IDs already warned about (owned by the caller, one set per setup).
- Rules, per field:
  - `wind_direction`, `humidity`: no conversion; the unit is ignored and never warned about **(call: these have no converter and `Deg` is normal)**.
  - `wind_speed`, `wind_gust`: `SpeedConverter` to `mph`.
  - `temperature`: `TemperatureConverter` to `°F`.
  - `rain_24h`, `rain_midnight`: `DistanceConverter` to `in`.
  - `rain_hour`: `DistanceConverter` to `in` if the unit is a distance; else `SpeedConverter` to `in/h` if the unit is in its `VALID_UNITS`.
  - `pressure`: `PressureConverter` to `hPa`.
  - Unit missing or not in the converter's `VALID_UNITS`: take the value as already in the APRS unit; log one warning per entity ID (add it to `warned`).
  - State missing, `unknown`, `unavailable`, not parseable as float, or not finite → `None`.

- [ ] **Step 1: Write the failing tests**

Use `hass.states.async_set("sensor.x", value, {"unit_of_measurement": unit})`:
- `test_read_weather_converts`: °C 20 → temperature 68.0; km/h 16.09344 → wind_speed ≈ 10.0; m/s 10 → wind_gust ≈ 22.369; mm 25.4 → rain_24h ≈ 1.0; mm/h 25.4 on rain_hour → ≈ 1.0; hPa 1013 → pressure 1013; inHg 29.92 → pressure ≈ 1013.2 (`pytest.approx(..., abs=0.1)`).
- `test_read_weather_native_units`: °F, mph, in, `%`, `Deg` pass through unchanged.
- `test_read_weather_unknown_unit_warns_once`: rain_hour `0.12` with unit `INPH` → `0.12`; called twice with the same `warned` set → exactly one warning in `caplog` naming `sensor.x`.
- `test_read_weather_unavailable`: states `unavailable`, `unknown`, `abc`, and a missing entity → `None`.
- `test_read_weather_non_finite_is_unknown`: `nan`, `inf`, `-inf` → `None`.
- `test_read_weather_unconfigured_fields`: `sensors={}` → `Weather().is_empty()`.

- [ ] **Step 2: Run them to make sure they fail**

Run: `pytest tests/test_weather.py -v`. Expected: import error.

- [ ] **Step 3: Implement `weather.py`**

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_weather.py -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat: read and convert weather sensors"`.

---

### Task 5: The beacon scheduler

**Files:**
- Create: `custom_components/aprs_beacon/beacon.py`, `tests/test_beacon.py`
- Modify: `tests/conftest.py`

**Interfaces:**
- Consumes: everything from Tasks 1–4. `beacon.py` imports `send_packet` and `send_frame` by name so tests patch `custom_components.aprs_beacon.beacon.send_packet` / `.send_frame`.
- Produces (`beacon.py`):
  - `class ScheduleError(ValueError)` with `error_key: str`.
  - `def rf_every(interval_s: int, mode: str, period_s: int, count: int) -> int`: period mode: `period_s % interval_s != 0` → `ScheduleError("rf_period_not_multiple")`, else `N = period_s // interval_s`; count mode: `N = count`. Then `N < 1` or `N * interval_s < MIN_RF_PERIOD` → `ScheduleError("rf_too_frequent")`.
  - `@dataclass(frozen=True) class BeaconResult`: `time: datetime`, `method: str` (`"rf"` or `"aprs_is"`), `ok: bool`, `error: str | None`, `fallback: bool`, `packet: str | None`.
  - `class Beaconer`:
    - `__init__(self, hass: HomeAssistant, callsign: str, options: Mapping[str, Any]) -> None`
    - `rf_configured: bool` (Dire Wolf host non-empty), `rf_enabled: bool` (default `True`; set by the switch), `last: BeaconResult | None`.
    - `def add_listener(self, callback: Callable[[], None]) -> Callable[[], None]` (returns remover; called after each result).
    - `def start(self) -> None` (`async_track_time_interval` at `options[CONF_INTERVAL]` seconds) and `def stop(self) -> None`.
    - `async def async_tick(self, now: datetime | None = None) -> None`: increments the counter `k` (from 0), RF slot when `rf_configured and k % N == 0`.
    - `async def async_send_now(self) -> None`: one APRS-IS beacon; counter untouched.
  - Behaviour: one beacon at a time (`asyncio.Lock`; a tick or press while locked is logged and skipped). Weather from `read_weather` with one `warned` set per `Beaconer`; `is_empty()` → result `ok=False, error="no weather data"`, nothing sent. Info from `build_info(hass.config.latitude, hass.config.longitude, hass.config.elevation, weather, comment)`. RF slot and `rf_enabled` → `send_frame(host, port, build_frame(radio_port, callsign, tocall, path, info))`; on `AgwpeError` log a warning and fall back. RF slot and not `rf_enabled` → fall back without touching AGWPE. Fallback and other slots → `send_packet(is_host, is_port, callsign, aprs_is_line(callsign, tocall, info))`; `AprsIsError` → `ok=False` with its text. Every attempt records `last` and calls listeners.
- Produces (`tests/conftest.py`): `DEFAULT_OPTIONS` (all spec defaults, `CONF_AGW_HOST: "127.0.0.1"`, interval 300, RF period 1200, and all nine `sensor_<field>` keys pointing at `sensor.test_<field>`); `def set_weather(hass) -> None` (sets those nine sensors to plain values in APRS units); `def make_entry(callsign="N0CALL-13", **overrides) -> MockConfigEntry`; `async def setup_entry(hass, **overrides) -> MockConfigEntry`; `async def advance(hass, freezer, minutes: int) -> None` (as in psk-reporter); an autouse fixture setting `hass.config` latitude 37.5, longitude -122.0833333, elevation 30.

- [ ] **Step 1: Write the failing tests**

Construct `Beaconer(hass, "N0CALL-13", DEFAULT_OPTIONS)` directly, call `async_tick()` by hand, senders patched with `AsyncMock`:
- `test_rf_every`: `(300, "period", 1200, 0) == 4`; `(300, "count", 0, 2) == 2`; `(300, "period", 1000, 0)` raises `rf_period_not_multiple`; `(300, "count", 0, 1)` raises `rf_too_frequent`; `(600, "count", 0, 1) == 1`.
- `test_every_nth_tick_is_rf`: 8 ticks → `send_frame` awaited on ticks 4 and 8, `send_packet` on the other 6; never both on one tick.
- `test_switch_off_never_sends_rf`: `rf_enabled = False`, 8 ticks → `send_frame` never awaited, `send_packet` 8 times, `last.fallback` true after tick 8.
- `test_agwpe_failure_falls_back`: `send_frame` raises `AgwpeError` → tick 4 also awaits `send_packet`; `last.method == "aprs_is"`, `last.fallback`, `last.ok`.
- `test_no_rf_configured`: options with `CONF_AGW_HOST: ""` → 8 ticks, all `send_packet`.
- `test_aprs_is_failure_recorded`: `send_packet` raises `AprsIsError("boom")` → `last.ok is False`, `"boom" in last.error`; the next tick still sends.
- `test_no_weather_skips`: all sensors `unavailable` → nothing sent, `last.error == "no weather data"`.
- `test_overlapping_tick_skipped`: `send_packet` blocks on an `asyncio.Event`; start a tick, run a second tick to completion → `send_packet` awaited once; release.
- `test_send_now_aprs_is_only`: `async_send_now()` three times then 4 ticks → RF only on tick 4.
- `test_packet_sent`: one tick → `send_packet` called with `("rotate.aprs.net", 14580, "N0CALL-13", line)` where `line` starts with `"N0CALL-13>APZHAB,TCPIP*:!3730.00N/12205.00W_"`.

- [ ] **Step 2: Run them to make sure they fail**

Run: `pytest tests/test_beacon.py -v`. Expected: import error.

- [ ] **Step 3: Implement `beacon.py` and the conftest helpers**

- [ ] **Step 4: Run the tests**

Run: `pytest tests/test_beacon.py -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat: beacon scheduler with RF slots and fallback"`.

---

### Task 6: Setup and entities

**Files:**
- Modify: `custom_components/aprs_beacon/__init__.py`
- Create: `custom_components/aprs_beacon/entity.py`, `switch.py`, `sensor.py`, `button.py`, `strings.json`, `translations/en.json`
- Create: `tests/test_init.py`, `tests/test_entities.py`

**Interfaces:**
- Consumes: `Beaconer` (Task 5), conftest helpers.
- Produces:
  - `type AprsBeaconConfigEntry = ConfigEntry[Beaconer]` in `__init__.py`.
  - `async_setup_entry`: build `Beaconer(hass, entry.data[CONF_CALLSIGN], entry.options)`, set `entry.runtime_data`, forward `[SENSOR, BUTTON]` plus `SWITCH` when `rf_configured`; then `beaconer.start()` and `entry.async_on_unload(beaconer.stop)`. When RF is not configured, remove any registry entry for unique ID `f"{entry.entry_id}_rf_beacon"` on the `switch` domain. Nothing is sent at setup.
  - `async_unload_entry`: unload the same platform list.
  - `entity.py`: `class AprsBeaconEntity(Entity)` with `_attr_has_entity_name = True`, device `DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=f"APRS Beacon {callsign}", entry_type=DeviceEntryType.SERVICE)`, unique ID `f"{entry.entry_id}_{key}"`, `translation_key = key`.
  - Switch key `rf_beacon` (name "RF beacon"): `RestoreEntity`; restored `on`/`off` sets `beaconer.rf_enabled`; no prior state → on. Turning on/off sets `beaconer.rf_enabled` and writes state.
  - Sensor key `last_beacon` (name "Last beacon"): `SensorDeviceClass.TIMESTAMP`, value `last.time` (`None` before the first attempt); attributes `method`, `result` (`"ok"` or the error), `fallback`, `packet`; `_unrecorded_attributes = frozenset({"method", "result", "fallback", "packet"})`; updates via `beaconer.add_listener`.
  - Button key `send_now` (name "Send beacon now"): `async_press` awaits `beaconer.async_send_now()`.
  - Entity IDs for `N0CALL-13`: `switch.aprs_beacon_n0call_13_rf_beacon`, `sensor.aprs_beacon_n0call_13_last_beacon`, `button.aprs_beacon_n0call_13_send_beacon_now`.

- [ ] **Step 1: Write the failing tests**

Senders patched with `AsyncMock`, `set_weather(hass)` called, `freezer` used for time:
- `test_setup_creates_entities`: all three entity IDs exist; sensor state `unknown`; switch `on`.
- `test_nothing_sent_at_setup`: after setup and `advance(hass, freezer, 4)` nothing sent; after `advance(..., 1)` one `send_packet`.
- `test_rf_on_fourth_slot_via_timer`: `advance` 5 min four times → `send_frame` once, `send_packet` three times.
- `test_switch_off_via_service`: `switch.turn_off` then four slots → `send_frame` never awaited.
- `test_switch_restores_off`: `mock_restore_cache(hass, [State("switch.aprs_beacon_n0call_13_rf_beacon", "off")])` before setup → switch `off`, `beaconer.rf_enabled is False`.
- `test_last_beacon_sensor`: after one slot, sensor state is the frozen time in ISO format; attributes `method == "aprs_is"`, `result == "ok"`, `fallback is False`, `packet` starts with `"!3730.00N"`.
- `test_button_sends_now`: `button.press` → `send_packet` awaited once, before any slot.
- `test_no_rf_no_switch`: entry with `CONF_AGW_HOST: ""` → no switch entity; and an existing registry entry for that unique ID (created with `entity_registry.async_get_or_create` before setup) is gone after setup.
- `test_unload`: `async_unload` → `ConfigEntryState.NOT_LOADED`; advancing time sends nothing.

- [ ] **Step 2: Run them to make sure they fail**

Run: `pytest tests/test_init.py tests/test_entities.py -v`. Expected: failures (setup not implemented).

- [ ] **Step 3: Implement setup, entities and entity translations**

`strings.json` and `translations/en.json` are identical; this task adds the `entity` section (switch `rf_beacon`, sensor `last_beacon`, button `send_now` names as above). Task 7 adds `config` and `options`.

- [ ] **Step 4: Run the tests**

Run: `pytest -v`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat: integration setup, RF switch, last-beacon sensor, send-now button"`.

---

### Task 7: Config flow and options flow

**Files:**
- Create: `custom_components/aprs_beacon/config_flow.py`, `tests/test_config_flow.py`
- Modify: `strings.json`, `translations/en.json`

**Interfaces:**
- Consumes: `normalize_callsign`, `normalize_tocall`, `parse_path`, `format_path`, `validate_comment`, `InvalidValue` (Task 1); `check_login`, `AprsIsError`, `AprsIsLoginError` (Task 2); `check_connect`, `AgwpeError` (Task 3); `rf_every`, `ScheduleError` (Task 5). `config_flow.py` imports `check_login` and `check_connect` by name so tests patch `custom_components.aprs_beacon.config_flow.check_login` / `.check_connect`.
- Produces:
  - Config flow steps `user` → `radio` → `schedule`; options flow `init` → `radio` → `schedule` (`OptionsFlowWithReload`). Both share schema builders `station_schema(defaults, *, with_callsign: bool)`, `radio_schema(defaults)`, `schedule_schema(defaults, *, rf: bool)` and validators.
  - `user`: callsign (config flow only), tocall, comment (`TextSelector`), `aprs_is_host`, `aprs_is_port`. Field errors from `InvalidValue.error_key` on the field. Unique ID = normalized callsign; `_abort_if_unique_id_configured()`. Then `check_login(host, port, callsign)`: `AprsIsLoginError` → base `login_failed`; `AprsIsError` → base `cannot_connect`.
  - `radio`: `agwpe_host` (optional; empty = no RF), `agwpe_port`, `radio_port`, `path`. Invalid path → `{"path": "invalid_path"}`. With a host, `check_connect` failure → base `cannot_connect`. Path stored as `format_path(parse_path(...))`.
  - `schedule`: `interval` and `rf_period` as `DurationSelector` (stored as whole seconds), `rf_mode` (`SelectSelector`, `period`/`count`, translated), `rf_count` (`NumberSelector` 1–100, box). RF fields only shown when a Dire Wolf host is set. Nine optional `EntitySelector(domain="sensor")` pickers keyed `sensor_<field>`. Interval outside 300–3600 → `{"interval": "invalid_interval"}`; `ScheduleError` → base error with its key.
  - Entry: title `f"APRS Beacon {callsign}"`, `data={CONF_CALLSIGN: callsign}`, `options` = everything else. Options are rebuilt from the submitted forms, never merged with old options, so a cleared field disappears. Defaults/suggested values come from existing options (options flow) or the `DEFAULT_*` constants.
  - Error keys in strings: `invalid_callsign`, `invalid_tocall`, `invalid_comment`, `comment_too_long`, `invalid_path`, `invalid_interval`, `rf_period_not_multiple`, `rf_too_frequent`, `cannot_connect`, `login_failed`; abort `already_configured`. Field labels use the spec's picker labels.

- [ ] **Step 1: Write the failing tests**

`check_login` and `check_connect` patched with `AsyncMock`; `async_setup_entry` patched to return `True` where only the flow is under test:
- `test_full_flow`: callsign `" n0call-13 "`, defaults elsewhere, Dire Wolf host `"127.0.0.1"`, interval `{"minutes": 5}`, RF period `{"minutes": 20}`, two sensors → entry title `"APRS Beacon N0CALL-13"`, `data == {"callsign": "N0CALL-13"}`, options with `interval == 300`, `rf_period == 1200`, `path == "WIDE1-1,WIDE2-1"`, and only the two chosen sensor keys.
- `test_flow_without_rf`: empty host → schedule step has no RF fields; `check_connect` not called; options `agwpe_host == ""`.
- `test_duplicate_callsign_any_case`: existing entry with unique ID `N0CALL-13`; flow with `"n0call-13 "` → abort `already_configured`.
- `test_login_errors`: `check_login` raising `AprsIsLoginError` → `{"base": "login_failed"}`; `AprsIsError` → `{"base": "cannot_connect"}`; then a retry succeeds.
- `test_station_field_errors`: bad callsign → `{"callsign": "invalid_callsign"}`; `"Café"` → `{"comment": "invalid_comment"}`.
- `test_radio_errors`: `check_connect` raising `AgwpeError` → `{"base": "cannot_connect"}`; path `"BAD CALL"` → `{"path": "invalid_path"}`.
- `test_schedule_errors`: RF period 25 min with 5-min interval → `{"base": "rf_period_not_multiple"}`; count mode with count 1 at 5 min → `{"base": "rf_too_frequent"}`; interval 2 min → `{"interval": "invalid_interval"}`.
- `test_options_flow_reloads`: set up an entry (senders patched), change interval to 10 min through the three options steps → options updated, entry reloaded (new `Beaconer` instance).
- `test_options_clear_rf_and_sensor`: options flow submitting an empty host and omitting `sensor_temperature` → options have `agwpe_host == ""` and no `sensor_temperature`; after reload the switch entity is gone.

- [ ] **Step 2: Run them to make sure they fail**

Run: `pytest tests/test_config_flow.py -v`. Expected: failures (no flow).

- [ ] **Step 3: Implement `config_flow.py` and the `config`/`options` strings**

- [ ] **Step 4: Run everything**

Run: `pytest -v && ruff check . && ruff format --check .`. Expected: all pass, clean.

- [ ] **Step 5: Commit**

`git commit -m "feat: config flow and options flow"`.

---

### Task 8: README and final checks

**Files:**
- Create: `README.md`

- [ ] **Step 1: Write `README.md`**

Sections: what it does; install through HACS as a custom repository (`https://github.com/amaroq74/hass-aprs-send`); setup steps and every option with its default; how units are handled, including the unknown-unit assumption; the RF switch and fallback rule; entities; "Replacing the pyscript beacon" with the spec's switchover steps 1–5 in general terms (no owner IPs, coordinates or secrets); license GPLv3.

- [ ] **Step 2: Run the full check**

Run: `pytest -v && ruff check . && ruff format --check . && python -c "import json; json.load(open('custom_components/aprs_beacon/manifest.json')); json.load(open('custom_components/aprs_beacon/strings.json')); json.load(open('hacs.json'))"`. Also `diff custom_components/aprs_beacon/strings.json custom_components/aprs_beacon/translations/en.json`. Expected: all pass; the diff is empty.

- [ ] **Step 3: Commit**

`git commit -m "docs: README"`.

---

### Task 9: Live verification (gated; ask the owner before each send)

No repo files change unless Step 4 applies. Uses source callsign `N6AMQ-13`.

- [ ] **Step 1: Prepare a throwaway script outside the repo**

Write `/tmp/claude-1000/s/325344526353/scratchpad/live_check.py`. It imports `aprs`, `aprsis`, `agwpe` from the repo (put the repo root on `sys.path`) and builds the info field with `build_info(lat, lon, elevation, Weather(), "aprs_beacon test")`: weather all unknown, so no fake readings get logged. Read `latitude`, `longitude` and `elevation` at runtime from `/amaroq/hass/config/.storage/core.config` (`data` key). Never print them or write them into the repo. Two subcommands: `is` sends with `send_packet("rotate.aprs.net", 14580, "N6AMQ-13", aprs_is_line("N6AMQ-13", "APZHAB", info))`; `rf` sends with `send_frame("172.16.20.13", 8000, build_frame(0, "N6AMQ-13", "APZHAB", ["WIDE1-1", "WIDE2-1"], info))`.

- [ ] **Step 2: Ask the owner, then send to APRS-IS**

Ask: "Send one test beacon to APRS-IS as N6AMQ-13 now?" Only on a yes, run `python live_check.py is`. Expected: exits 0 (login `verified`). Ask the owner to confirm the packet shows on aprs.fi for N6AMQ-13.

- [ ] **Step 3: Ask the owner, then send over RF**

Ask: "Send one test frame through Dire Wolf at 172.16.20.13:8000, which keys your transmitter, as N6AMQ-13 now?" Only on a yes, run `python live_check.py rf`. Expected: exits 0. Ask the owner whether Dire Wolf logged and transmitted it, or whether aprs.fi shows it arriving by RF.

- [ ] **Step 4: Only if Dire Wolf ignored the frame**

Change `send_frame` to register first: send an `X` frame (header with kind `ord("X")`, CallFrom = callsign, no data), read the 36-byte reply header plus its data length, and require the first data byte to be `1`, else `AgwpeError("callsign registration refused")`. Then send the frame. `send_frame` gains a `call_from: str` parameter; update its call in `beacon.py`, the fake server in `test_agwpe.py` (reply to `X` with success), and add `test_send_frame_registration_refused`. Run `pytest -v`, ask the owner before repeating Step 3, then commit `fix: register callsign with AGWPE before sending`.

- [ ] **Step 5: Report**

Tell the owner the results of both sends. Delete the scratch script. Remind them that the switchover in the hass repo and pushing to GitHub wait for their go-ahead.
