# Ignition count

[All entities](../../entities.md#lifetime-statistics)

**Read-only diagnostic total · AIR and HYDRO**

**Ignition count** shows the stove's lifetime ignition total, not the number of
ignitions since Home Assistant started.

![Home Assistant dark-theme Ignition count entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ After verified pairing |

✅ Subject to the conditions below. M1 remains Cloud-only.

Appears once this total is supplied, including zero, even on a later update.
See [shared lifetime-total availability](../../entities.md#statistics-refresh-behavior)
for saved Cloud values and fresh BLE readings.

The sensor cannot reset the total.
