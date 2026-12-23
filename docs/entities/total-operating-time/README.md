# Total operating time

[All entities](../../entities.md#lifetime-statistics)

**Read-only diagnostic total · hours · AIR and HYDRO**

**Total operating time** shows the stove's lifetime working time. Home Assistant
displays whole hours while preserving finer detail when supplied.

![Home Assistant dark-theme Total operating time entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ After verified pairing |

✅ Subject to the conditions below. M1 remains Cloud-only.

Appears once this total is supplied, including zero, even on a later update.
BLE reports whole hours. See
[shared lifetime-total availability](../../entities.md#statistics-refresh-behavior)
for saved Cloud values and fresh BLE readings.

This is not a live session timer and cannot be reset from this sensor.
