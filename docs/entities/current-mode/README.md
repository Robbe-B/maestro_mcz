# Current mode

[All entities](../../entities.md#measurements-and-status)

**Read-only status sensor · AIR and HYDRO**

**Current mode** shows the operating mode reported by the stove, such as **Manual**,
**Auto**, **Overnight**, **Comfort** or **Turbo**. Unfamiliar Cloud values stay as
reported. An unknown BLE mode makes only this sensor unavailable.

![Home Assistant dark-theme Current mode entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ After verified pairing and with Labs enabled |

✅ Subject to the conditions below. M1 BLE is not supported.

Appears after a valid reading, including on a later update. Connection loss or
stale BLE data makes it unavailable.

Unknown BLE modes are logged once per distinct code. The original reading is
retained in diagnostics.

Change available presets through [Stove climate control](../climate/README.md). This
reading alone does not establish support for additional presets or controls.
Mode is different from
[Current state](../current-state/README.md): Auto and standby can be shown at the same
time.
