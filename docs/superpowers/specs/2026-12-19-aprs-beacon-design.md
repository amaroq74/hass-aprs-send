# APRS Weather Beacon for Home Assistant: Design

Status: draft 2026-12-19, awaiting owner approval. Items marked **(call)** were decided by the author,
not requested by the owner.

## Intent

A Home Assistant custom integration that sends APRS position-plus-weather
beacons for the owner's station, built from Home Assistant sensors. It
replaces `post_aprs` and its two triggers in the owner's pyscript
(`/amaroq/hass/config/pyscript/post_weather.py`).

Why: beacons go out often over TCP/IP (APRS-IS) so weather changes are
logged, and less often over RF through Dire Wolf so the station is on the
air. The radio is sometimes needed for other things, so RF beacons can be
switched off from Home Assistant without stopping weather reporting.

## Goals

- Periodic weather beacons to APRS-IS at a configurable interval.
- Optional RF beacons through Dire Wolf's AGWPE port, at a configurable lower
  rate, set either as a period or as "every Nth beacon".
- Every weather value comes from a sensor chosen in the UI.
- An entity that turns RF beacons on and off. When an RF beacon is due but
  cannot go out, it goes to APRS-IS instead.
- Configurable: source callsign, tocall, comment, APRS-IS server, AGWPE host
  and port, radio port, digipeater path, intervals.
- APRS-IS passcode computed from the callsign.
- Position from Home Assistant's home location.
- Set up in the UI (config flow), no YAML. Installable through HACS as a
  custom repository at `github.com/amaroq74/hass-aprs-send`.

## Non-goals

- Weather Underground posting. It stays in the pyscript.
- Receiving APRS, messaging, or acting as an iGate or digipeater.
- Tracking a moving position (beyond reading the home location each beacon).
- Position ambiguity.
- Retries within a slot. A failed beacon waits for the next slot.

## Anti-goals

- Transmitting on RF while the RF switch is off. This must never happen.
- Sending both RF and APRS-IS in the same slot, or sending more often than
  configured.
- Sending a malformed packet (a weather field wider than its slot, a 3-digit
  humidity, an info field over 256 bytes).
- Committing the owner's coordinates or secrets. The callsign N6AMQ is public
  and may appear in docs; tests use made-up callsigns and locations **(call)**.

## Decisions from the owner (2026-12-19)

1. An RF slot sends over RF only, not also to APRS-IS. (The consequence was
   noted: if nobody gates the RF beacon to the internet, APRS-IS gets nothing
   for that slot.)
2. One source callsign for both RF and APRS-IS.
3. Full position precision, with altitude.
4. No beacon at startup; the first goes out at the first scheduled slot.
5. Talk to Dire Wolf with a small built-in AGWPE sender, not `pyham_pe`.

## Approaches considered (RF transport)

1. **Built-in async AGWPE sender (chosen by the owner).** Sending a UI frame
   is one 36-byte header plus data on a short TCP connection. About 40 lines,
   fully async, no dependency, easy to test against a fake server.
2. **`pyham_pe`, as the pyscript does.** Known library, but it runs its own
   receive thread and handshake per connection, needs its "engine ready"
   signal handled (the pyscript skips it, a race), adds a pinned requirement,
   and puts a worker thread inside Home Assistant.
3. **Dire Wolf KISS over TCP.** Ruled out: the owner specified AGWPE.

The rest of the build has one sensible shape: a config flow, one timer per
entry, and APRS-IS over Home Assistant's asyncio networking.

## Today's code (for reference)

`post_aprs` builds `!<position>_ddd/sssgGGGtTTTrRRRpPPPPPPhHHbBBBBB<comment>`
from 9 sensors. Every 5 minutes it sends to `rotate.aprs.net:14580`; every
20 minutes it sends over AGWPE (`pyham_pe`) at `172.16.20.13:8000`, port 0,
from `N6AMQ-1` via `WIDE1-1,WIDE2-1`, if `input_boolean.radio_beacon` is on,
otherwise to APRS-IS as well. Tocall `APDW18`. Known defects this design
fixes: 100% humidity gives `h100`; rain over 9.99 in overflows; one
unavailable sensor cancels the beacon; the login reply is never read; the
AGWPE send races the engine handshake; sockets and threads leak on error.

### The owner's sensors (checked 2026-12-19)

Several lack a device class or use units Home Assistant does not recognise,
so the design must not depend on either:

| Value | Entity | Unit | Device class |
|---|---|---|---|
| Wind direction | `sensor.wind_direction` | `Deg` | none |
| Wind speed | `sensor.wind_average` | `mph` | speed |
| Wind gust | `sensor.wind_gust` | `mph` | speed |
| Temperature | `sensor.outdoor_temperature` | `°F` | temperature |
| Rain last hour | `sensor.rain_rate` | `INPH` (inches/hour) | none |
| Rain 24 h | `sensor.rain_24h` | (not checked) | none |
| Rain since midnight | `sensor.rain_day` | (not checked) | none |
| Humidity | `sensor.outdoor_humidity` | `%` | humidity |
| Pressure | `sensor.family_pressure` | `inHg` | none |

## Design

### Packaging and tooling

Mirror `~/projects/hass-psk-reporter`:

- `custom_components/aprs_beacon/`. Domain `aprs_beacon` **(call)**: `aprs`
  is taken by Home Assistant's built-in APRS device tracker, which the owner
  uses. Name `APRS Beacon`.
- `manifest.json`: `config_flow: true`, `integration_type: service`,
  `iot_class: cloud_push` **(call)** (it pushes to APRS-IS; RF is local),
  no `requirements`, `version: 0.1.0`, codeowners
  `@amaroq74`, documentation and issue tracker on the GitHub repo.
- `hacs.json`, `pyproject.toml`, `requirements_test.txt`
  (`pytest-homeassistant-custom-component==0.13.375`, `ruff`), `.gitignore`,
  GPLv3 `LICENSE`, `README.md`, `.github/workflows/ci.yml` and `release.yml`:
  copied from hass-psk-reporter with names changed.
- Translations in `strings.json` / `translations/en.json`.

### Configuration

**Config flow** (unique ID = callsign; a second entry for the same callsign
aborts with `already_configured`; several callsigns may be configured as
separate entries). Entry title `APRS Beacon <CALLSIGN>`.

Step 1, station:

- **Callsign** with optional SSID, required. 1–6 letters/digits, optional
  `-1`…`-15`; stored uppercase.
- **Tocall**, default `APZHAB` **(call)**: the `APZ` range is for
  experimental software. The owner can enter `APDW18` to keep today's value,
  or a registered tocall.
- **Comment**, optional, default empty, printable ASCII. No 43-character cap
  **(call)**: the owner's current comment is 42 characters and, with
  altitude, the text after the weather data exceeds the spec's 43-character
  position-comment guideline, as many weather stations' beacons do and as
  today's beacon already nearly does. The only hard limit enforced is the
  AX.25 information field: the whole info field (see Packet) must fit in 256
  bytes, so the comment is capped at 256 minus the longest possible
  position-plus-weather-plus-altitude prefix (error `comment_too_long`).
- **APRS-IS server** host, default `rotate.aprs.net`, and port, default
  `14580`.
- Before continuing, connect and log in once to check the server is reachable
  and replies `verified`. Failures show `cannot_connect` or `login_failed`.

Step 2, radio (optional; leaving the host empty means no RF):

- **Dire Wolf host**, **AGWPE port** default `8000`, **radio port** (AGWPE
  port number, i.e. Dire Wolf channel) default `0`.
- **Digipeater path**, default `WIDE1-1,WIDE2-1`. Comma-separated, 0–8
  entries, each a callsign with optional SSID; spaces stripped, stored
  uppercase. Empty is allowed (no digipeating).
- If a host is given, open and close a TCP connection once; failure shows
  `cannot_connect`.

Step 3, schedule and sensors:

- **Beacon interval**, a duration, default 5 min, range 5–60 min **(call)**:
  5 min is the APRS-IS/CWOP minimum for weather.
- **RF frequency** (only shown or only meaningful when RF is configured): a
  choice of *every N beacons* or *period*, then the number or the duration.
  Defaults: period 20 min. A period must be a whole multiple of the beacon
  interval (error `rf_period_not_multiple`); it is stored as N =
  period / interval. N ≥ 1. In both modes the effective RF period
  (N × beacon interval) must be at least 10 min **(call)**, checked against
  the two fields together in the config and options flows (error
  `rf_too_frequent`). So N = 1 is valid only with an interval of 10 min or
  more.
- **Sensors**, one optional entity picker per APRS field (below). Pickers
  accept any `sensor` entity, not filtered by device class, because the
  owner's sensors mostly have none.

**Options flow**: the same fields as all three steps except the callsign.
Saving reloads the entry. Removing the Dire Wolf host removes RF and the
switch entity.

### Weather fields

APRS "complete weather report" with position, APRS spec 1.0.1 ch. 12, units
as APRS defines them. Each value is read from its sensor at beacon time and
converted from the sensor's unit:

| Field | Picker label | APRS unit | Width | Range sent | Required in packet |
|---|---|---|---|---|---|
| `ddd/` | Wind direction | degrees | 3 | 0–360 | yes |
| `/sss` | Wind speed (sustained) | mph | 3 | 0–999 | yes |
| `g` | Wind gust | mph | 3 | 0–999 | yes |
| `t` | Temperature | °F | 3 | -99–999 | yes |
| `r` | Rain last hour | 1/100 in | 3 | 0–999 | no |
| `p` | Rain last 24 hours | 1/100 in | 3 | 0–999 | no |
| `P` | Rain since midnight | 1/100 in | 3 | 0–999 | no |
| `h` | Humidity | % | 2 | 1–100, 100 sent as `00` | no |
| `b` | Barometric pressure | 1/10 hPa | 5 | 0–99999 | no |

Rules:

- Values are rounded, then clamped to the range sent **(call)**. Temperature
  below -9 is written with its sign, e.g. `t-05`, `t-12`.
- A sensor that is unconfigured, `unknown`, `unavailable`, or not a number is
  *unknown*. Unknown required fields are sent as `...`; unknown optional
  fields are left out of the packet.
- If every configured field is unknown (or none is configured), the beacon is
  skipped and recorded as an error `no weather data` **(call)**.
- Unit conversion uses Home Assistant's converters
  (`homeassistant.util.unit_conversion`): temperature by
  `TemperatureConverter`, speeds by `SpeedConverter`, rain amounts by
  `DistanceConverter`, pressure by `PressureConverter`.
- The rain-last-hour picker also accepts a rain-rate sensor: a value in a
  speed unit (e.g. `in/h`, `mm/h`) is converted to inches per hour and taken
  as inches in the last hour, as the pyscript does today **(call)**.
- A unit the converter does not know (including none, `Deg`, `INPH`) is taken
  to be the APRS unit for that field (degrees, mph, °F, inches, inches/hour,
  %, hPa) and a warning is logged once per sensor per setup **(call)**. This
  keeps the owner's current sensors working as-is.

### Packet

Info field (the same for RF and APRS-IS):

```
!DDMM.mmN/DDDMM.mmW_ddd/sssgGGGtTTT[rRRR][pPPP][PPPP][hHH][bBBBBB][/A=aaaaaa][comment]
```

- `!`: position without timestamp, as today.
- Latitude and longitude from `hass.config.latitude` / `longitude`, read at
  each beacon, degrees and decimal minutes to 2 places, zero-padded.
- Symbol table `/`, symbol `_` (weather station).
- Altitude `/A=` + 6-digit feet from `hass.config.elevation` (metres),
  rounded **(call)**: placed right after the weather data, before the comment.
- APRS-IS line: `CALL>TOCALL,TCPIP*:<info>\r\n` **(call)**: `TCPIP*` is what
  APRS-IS expects from a directly connected client (the pyscript sent
  `TCPIP`).

### APRS-IS sender

Pure-asyncio module with no Home Assistant imports **(call)**:

- Passcode: start at `0x73E2`; over the callsign without SSID, uppercase,
  XOR each character's code shifted left 8 bits for even positions (0, 2, …)
  and unshifted for odd; mask with `0x7FFF`.
- Per beacon: connect; read the server banner line; send
  `user CALL pass NNNNN vers HomeAssistant-aprs_beacon 0.1.0\r\n`; read lines
  until one starting `# logresp`. `verified` → send the packet, drain, close.
  `unverified` or no `logresp` → error, packet not sent. Overall timeout 15 s
  **(call)**. The socket is closed on every path.

### AGWPE sender

Pure-asyncio module with no Home Assistant imports:

- Per beacon: connect, write one frame, drain, close. No registration and no
  reply expected **(call; builder to verify against Dire Wolf)**. Timeout
  10 s **(call)**.
- Frame header, 36 bytes little-endian: port (1 byte) + 3 reserved; data kind
  (1 byte) + 1 reserved; PID `0xF0` (1 byte) + 1 reserved; CallFrom (10 bytes,
  ASCII, NUL-padded); CallTo = tocall (10 bytes); data length (uint32); user
  (uint32, 0).
- Data kind `V` when the path has entries: data = number of digipeaters
  (1 byte), then each as 10 bytes NUL-padded, then the info field. Data kind
  `M` with an empty path: data = the info field.
- The info field has no trailing CR or LF.

### Scheduling

- One timer per entry (`async_track_time_interval`) at the beacon interval,
  started at setup; nothing is sent at setup.
- A slot counter starts at 0 on setup and increments each tick. When RF is
  configured, tick `k` is an RF slot when `k % N == 0` (so the first RF slot is
  the Nth beacon). The counter is not persisted across restarts **(call)**.
- RF slot: if the RF switch is on, send over AGWPE. If the switch is off, or
  the AGWPE send fails, send to APRS-IS instead. Never both on success.
- Other slots, or no RF configured: send to APRS-IS.
- One beacon at a time per entry. A tick that arrives while the previous
  beacon is still in progress is skipped and logged **(call)**.
- Failures are logged as warnings and recorded on the last-beacon sensor; the
  next slot proceeds normally.

### Entities

One device per entry: `APRS Beacon <CALLSIGN>`, entry type service.
`has_entity_name = True`; unique IDs `<entry_id>_<key>`.

- **Switch `RF beacon`**: only when RF is configured. Restores its last
  state across restarts; on for a new entry **(call)**. Replaces
  `input_boolean.radio_beacon`.
- **Sensor `Last beacon`**: timestamp (device class `timestamp`) of the last
  attempt. Attributes: `method` (`rf` or `aprs_is`), `result` (`ok` or the
  error text), `fallback` (true when an RF slot went to APRS-IS), `packet`
  (the info field sent). Attributes excluded from the recorder **(call)**.
- **Button `Send beacon now`**: sends one beacon to APRS-IS immediately,
  without touching the RF counter **(call)**. Respects the
  one-at-a-time rule.

### Tests

pytest with `pytest-homeassistant-custom-component`, network replaced by
local fake servers or mocked streams. Cover at least:

- Passcode against known pairs (e.g. the published value for `N0CALL`).
- Packet building: full packet; each field's rounding and clamping;
  humidity 100 → `00`; negative temperature; `...` for unknown required
  fields; omitted optional fields; all-unknown skip; position formatting for
  all four hemispheres; altitude.
- Unit conversion: °C, km/h, m/s, mm, mm/h, hPa, inHg; unknown unit fallback.
- APRS-IS: verified login sends the line; unverified sends nothing; timeout;
  socket closed on error.
- AGWPE: exact header and `V`/`M` frames byte for byte; connection error.
- Scheduling: RF every Nth tick; switch off → APRS-IS; AGWPE failure →
  APRS-IS; no RF configured; nothing at setup; overlapping tick skipped.
- Config flow: success, `cannot_connect`, `login_failed`,
  `already_configured`, invalid callsign/path, RF period not a multiple;
  options flow reload; removing RF removes the switch.
- Entities: switch restore, last-beacon sensor updates, button.

### Owner's switchover in the hass repo (not part of this repo)

Runs against the live install afterwards, with the owner's go-ahead:

1. Install through HACS and add the entry with today's values (callsign,
   tocall, Dire Wolf at `172.16.20.13:8000` port 0, path, comment, sensors,
   5 min / every 20 min).
2. In `post_weather.py`, remove `post_aprs`, `log_aprs_net`, `log_aprs_radio`
   (and the APRS-only entries in `current_data`), so nothing is sent twice.
3. Remove `callsign` and `position` from the pyscript `global` block if
   nothing else uses them, and `pyham_pe` from
   `config/pyscript/requirements.txt`.
4. Delete the `input_boolean.radio_beacon` helper after checking no
   dashboard or automation uses it.
5. Check on aprs.fi that beacons arrive over both paths.

### Live verification (owner approved 2026-12-19)

After the fake-server tests pass, the build includes one gated task that
checks the senders against the real systems:

- Log in to `rotate.aprs.net:14580` and send one beacon to APRS-IS.
- Send one frame through Dire Wolf at `172.16.20.13:8000`, radio port 0.
  This keys the owner's transmitter.

Test packets use source `N6AMQ-13`. The builder asks the owner before each
live send and waits for confirmation. Results are checked on aprs.fi. If Dire Wolf needs
the callsign registered before it accepts a frame, the AGWPE sender is
changed to register first, and its tests are updated.

### Delivery

The build ends with local commits in this repo. Pushing to GitHub and tagging
`v0.1.0` are left to the owner, or done only after asking **(call)**.

## Left to the builder

File and class layout, how the config and options steps are grouped and
worded, README wording, log wording, and anything else not specified above,
following hass-psk-reporter's conventions where in doubt.
