# Total operating time

[All entities](../../entities.md#lifetime-statistics)

**Read-only diagnostic total · hours · AIR and HYDRO**

**Total operating time** shows the stove's lifetime working time. Home Assistant
displays whole hours while preserving finer detail when supplied.

![Home Assistant dark-theme Total operating time entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Appears once the cloud supplies this total, including zero; it can appear on a later
update. Refreshes at startup and hourly. Saved totals can remain visible with the stove
offline, but not during a cloud or statistics-request failure.
[More about statistics](../../troubleshooting.md#statistics-and-saved-readings).

This is not a live session timer and cannot be reset from this sensor.
