# Current mode

[All entities](../../entities.md#measurements-and-status)

**Read-only status sensor · AIR and HYDRO**

**Current mode** shows the operating mode reported by the stove, such as **Manual**,
**Auto**, **Overnight**, **Comfort** or **Turbo**. Unfamiliar Cloud values stay as
reported. An unknown BLE mode makes only this sensor unavailable.

![Home Assistant dark-theme Current mode entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ Experimental, after verified pairing and with Labs enabled |

✅ Subject to the conditions below. M1 BLE is not supported.

Appears when the stove supplies this reading during setup. If it first becomes available
later, reload the integration. Live connection loss makes the sensor unavailable.

The [read-only BLE pilot](../../configuration.md#bluetooth-discovery-and-pairing-labs)
can update this same sensor on a verified M2 stove. Physical stove and adapter
compatibility still need testing. Unknown modes are logged once per distinct
code; the original reading is retained in diagnostics. The screenshot shows the
same sensor, not proof of a BLE connection.

Change available presets through [Stove climate control](../climate/README.md). This
reading does not guarantee every preset is usable or enable BLE controls.
Mode is different from
[Current state](../current-state/README.md): Auto and standby can be shown at the same
time.
