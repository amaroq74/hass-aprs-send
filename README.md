# APRS Beacon for Home Assistant

Sends APRS position-plus-weather beacons for your station, built from Home
Assistant sensors. Beacons go to APRS-IS often, so weather changes are logged,
and to a Dire Wolf TNC over RF less often, so the station is on the air. RF
beacons can be switched off from Home Assistant when the radio is needed for
something else.

See the [project page](https://n6amq.com/aprs-beacon/) for a write-up of how it works.

## Installation

1. Open **Settings → Marketplace** (Home Assistant 2026.11 or newer) or
   [HACS](https://hacs.xyz/) (older versions), search for **APRS Beacon**,
   download it and restart Home Assistant.
2. If it doesn't show up, open the menu there, choose **Custom repositories**,
   add `https://github.com/amaroq74/hass-aprs-send` with category
   **Integration**, and search again.
3. Go to **Settings → Devices & services → Add integration → APRS Beacon**.

## Setup

Setup has three steps. The same fields, except the callsign, are available
later through **Configure** on the entry; saving reloads the entry.

**Station**

- **Callsign.** Required, with an optional SSID of 1 to 15, such as
  `N0CALL-13`. Each callsign can be added once. The same callsign is the source
  for both RF and APRS-IS.
- **Destination call (tocall).** Default `APZHAB`, from the range reserved for
  experimental software. Enter a registered tocall if you have one.
- **Comment.** Optional, printable ASCII, sent after the weather data. The
  whole information field must fit in 256 bytes, so the comment is limited
  accordingly.
- **APRS-IS server** and **APRS-IS port.** Default `rotate.aprs.net` and
  `14580`. The server is contacted and the login checked before you continue.

**Radio** (optional)

- **Dire Wolf host.** Leave empty for no RF. If set, the connection is checked.
- **Dire Wolf AGWPE port.** Default `8000`.
- **Radio port.** The AGWPE port number (Dire Wolf channel). Default `0`.
- **Digipeater path.** Default `WIDE1-1,WIDE2-1`. Up to 8 comma-separated
  calls, or empty for no digipeating.

**Schedule and weather sensors**

- **Beacon interval.** 5 to 60 minutes, default 5.
- **RF beacon frequency.** Either **Once per period** or **Every N beacons**.
  Shown only when a Dire Wolf host is set.
- **RF beacon period.** Default 20 minutes. Must be a whole multiple of the
  beacon interval.
- **Send RF every N beacons.** Default 4.
  In both modes RF beacons must be at least 10 minutes apart.
- **Sensors.** One optional sensor picker for each weather value, listed below.
  Any `sensor` entity can be chosen.

The passcode for APRS-IS is computed from the callsign. The position and
altitude come from your Home Assistant home location, read at each beacon.

## Weather values

| Picker | APRS unit | Needed in packet |
|--------|-----------|------------------|
| Wind direction | degrees | yes |
| Wind speed (sustained) | mph | yes |
| Wind gust | mph | yes |
| Temperature | °F | yes |
| Rain last hour | 1/100 in | no |
| Rain last 24 hours | 1/100 in | no |
| Rain since midnight | 1/100 in | no |
| Humidity | % | no |
| Barometric pressure | 1/10 hPa | no |

Values are read from the sensors when each beacon is sent, converted from the
sensor's unit with Home Assistant's unit converters, rounded and limited to
what the packet field can hold (humidity 100% is sent as `00`, as APRS
requires).

- A sensor that is not set, `unknown`, `unavailable` or not a number is
  unknown. Unknown required values are sent as `...`. Unknown optional values
  are left out. If every value is unknown, no beacon is sent and the failure is
  recorded.
- Rain last hour also accepts a rain-rate sensor (for example `in/h` or
  `mm/h`). Its value is taken as the amount in the last hour.
- A unit that is missing or not recognised is taken to be the APRS unit for
  that field (degrees, mph, °F, inches, inches per hour, %, hPa), and a
  warning is logged once per sensor. This keeps sensors with unusual units
  working, but check that the numbers really are in those units.

### Wind gust needs a peak sensor

APRS defines gust as the **peak** wind speed over the last 5 minutes. Wind
speed is the **sustained** (averaged) speed. Each beacon reads the gust
sensor's current value. Most weather stations report gust as a peak over a
short window, often 30 seconds to 1 minute. Read once per beacon, that misses
any gust that came earlier in the interval.

To fix this, give the Wind gust picker a Home Assistant **Statistics** helper
(Settings → Devices & services → Helpers → Create helper → Statistics) built
on your station's gust sensor:

- **Statistic characteristic:** Maximum (`value_max`).
- **Max age:** the beacon interval: 5 minutes for the default. Use 6 minutes
  if the gust sensor is a raw instantaneous reading or updates less than once
  a minute. A gust may then appear in two beacons in a row, but none are
  missed. Avoid going much longer: old gusts would keep being reported.
- **Keep last sample:** on. The helper only records a sample when the source
  changes. In calm weather the gust can stay at 0 for longer than the max age.
  Then every sample expires and the helper turns `unknown`, and the gust is
  sent as `...`.
- **Sampling size:** large enough to hold the whole window, for example 100.

Wind speed can use the station's sensor as is. If that reading jumps around a
lot, use a Statistics helper with **Mean** over 1 to 2 minutes.

## RF and APRS-IS

Every beacon interval is a slot. Without a Dire Wolf host every slot goes to
APRS-IS. With one, every Nth slot is an RF slot (N is the period divided by the
interval, or the count you set). An RF slot goes over RF only, not also to
APRS-IS, so the beacon reaches the internet only if something gates it.

If the **RF beacon** switch is off, or sending to Dire Wolf fails, the RF slot
is sent to APRS-IS instead. RF is never sent while the switch is off. Nothing
is sent when Home Assistant starts. The first beacon goes out at the first
scheduled slot. A slot that comes while the previous beacon is still being
sent is skipped.

Packets look like
`!3730.00N/12205.00W_090/005g010t072r000p000P000h50b10130/A=000098comment`
and are sent as `CALL>TOCALL,TCPIP*:` to APRS-IS and with the configured path
over RF.

If the APRS-IS server rejects the login three times without accepting one in
between, beacons to APRS-IS stop and Home Assistant asks you to check the
login. RF beacons go on. Beacons to APRS-IS start again once a login is
accepted.

## Entities

One device per callsign, named `APRS Beacon <CALLSIGN>`.

- **RF beacon** (switch). Only present when a Dire Wolf host is configured.
  Turns RF beacons on and off. Its state is restored after a restart and is on
  for a new entry. Removing the host removes the switch.
- **Last beacon** (sensor). Time of the last attempt, with attributes `method`
  (`rf` or `aprs_is`), `result` (`ok` or the error), `fallback` (true when an
  RF slot went to APRS-IS) and `packet`. The attributes are not stored in
  history.
- **Send APRS-IS beacon now** (button). Sends one beacon to APRS-IS
  immediately, without affecting the RF schedule. Shows an error if the login
  was rejected.
- **Send RF beacon now** (button). Only present when a Dire Wolf host is
  configured. Sends one beacon over RF immediately, without affecting the RF
  schedule. It does nothing while the RF beacon switch is off (Last beacon
  shows `RF beacon switch is off`), and if Dire Wolf can't be reached the
  error is recorded instead of falling back to APRS-IS.

## Replacing the pyscript beacon (optional)

If a pyscript currently sends your beacons, switch over in this order so
nothing is sent twice:

1. Install this integration and add an entry with the values the script used:
   callsign, tocall, Dire Wolf host and port, radio port, path, comment, the
   same sensors, and the same interval and RF frequency.
2. Remove the beacon functions and their triggers from the pyscript, along
   with any data only they used.
3. Remove settings and requirements nothing else uses, such as the callsign and
   position globals or an AGWPE library.
4. Delete the helper that used to switch RF beacons on and off, after checking
   that no dashboard or automation uses it. The **RF beacon** switch replaces
   it.
5. Check on [aprs.fi](https://aprs.fi/) that beacons arrive over both paths.

## Compared with other software

- **Home Assistant's [APRS integration](https://www.home-assistant.io/integrations/aprs/)**
  only receives: it tracks other stations from APRS-IS as device trackers and
  sends nothing. The two can run together if they use different
  callsign-SSIDs.
- **Station software such as [WeeWX](https://weewx.com/) or Cumulus MX** reads
  the station hardware and can post to CWOP, which is APRS-IS over the internet
  (WeeWX
  [defaults to every 10 minutes](https://weewx.com/docs/5.2/reference/weewx-options/stdrestful/)).
  Beaconing over RF as well usually means an extension that writes the packet
  to a file such as `wxnow.txt`, and a separate beacon in Dire Wolf or aprx,
  on a second schedule that knows nothing about the first. Here one schedule
  covers both paths, an RF slot goes to APRS-IS when RF is switched off or
  Dire Wolf is down, and the radio can be taken off the air from Home
  Assistant.
- **A Dire Wolf beacon on its own** can send a fixed packet or the output of a
  command, but something else has to build the weather report, and it only
  sends over RF. This integration builds the packet from Home Assistant
  sensors, converting their units, and also sends to APRS-IS.
- **[Weather data uploader](https://github.com/lancer73/ha-weather-uploader)**
  is a Home Assistant integration that uploads to many weather networks, CWOP
  among them, over the internet only. This one does only APRS, and adds RF
  through Dire Wolf, a ham callsign with a computed passcode, the RF beacon
  switch and the send-now buttons.

## License

GNU General Public License v3.0. See [LICENSE](LICENSE).
