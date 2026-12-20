# Send RF Beacon Now Button: Design

Status: approved 2026-12-19. Small change to `aprs_beacon` (v0.1.0 → v0.2.0).

## Intent

The owner wants to force an RF beacon through Dire Wolf on demand, alongside the
existing button that forces an APRS-IS beacon: to test the radio path or get on
the air without waiting for the next RF slot.

## Decisions (owner, 2026-12-19)

- New button **"Send RF beacon now"** (key `send_rf_now`), created only when a
  Dire Wolf host is configured, like the RF switch; removed from the registry
  when RF is removed, like the switch.
- **Switch on:** sends one RF beacon immediately through the same packet and
  AGWPE path as a scheduled RF slot. The every-Nth slot counter is untouched.
- **Switch off (option A):** nothing is transmitted; "Last beacon" records
  `method: rf`, `ok: false`, `result: RF beacon switch is off`. The rule "never
  RF while the switch is off" has no exceptions.
- **Dire Wolf failure:** no fallback to APRS-IS for the forced beacon; "Last
  beacon" records the error with `method: rf`. Scheduled RF slots keep their
  fallback.
- **Beacon in progress:** the press is skipped and logged, like the existing
  button.
- **No weather data:** recorded as today (`no weather data`), nothing sent.
- The existing button keeps its key `send_now` and entity ID; only its display
  name changes to **"Send APRS-IS beacon now"**.
- Version 0.2.0; README updated; built on a branch with a PR.

## Approaches

1. **Add a `force_rf` mode to `Beaconer._beacon` and a public
   `async_send_rf_now()` (chosen).** Reuses the packet building and the lock; the
   only new branching is "no fallback" and "switch off → record".
2. A separate RF-only send function duplicating packet building. Rejected:
   duplicates logic the scheduled path already has.

## Left to the builder

Internal naming and structure, log wording, test layout.
