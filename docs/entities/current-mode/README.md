# Current mode

[All entities](../../entities.md#measurements-and-status)

**Read-only status sensor · AIR and HYDRO**

**Current mode** shows the operating mode reported by the stove, such as **Manual**,
**Auto**, **Overnight**, **Comfort** or **Turbo**. Unfamiliar values stay as reported.

![Home Assistant dark-theme Current mode entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Appears when the stove supplies this reading during setup. If it first becomes available
later, reload the integration. Live connection loss makes the sensor unavailable.

Change available presets through [Stove climate control](../climate/README.md). This
reading does not guarantee every preset is usable. Mode is different from
[Current state](../current-state/README.md): Auto and standby can be shown at the same
time.
