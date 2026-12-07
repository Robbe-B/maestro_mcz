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
| M2 | ✅ | ✅ Experimental, after verified pairing |

✅ Subject to the conditions below. M1 remains Cloud-only.

With Cloud, it appears once this total is supplied, including zero, even on a later
update. Refreshes at startup and hourly. Saved totals can remain visible with the stove
offline, but not during a cloud or statistics-request failure.
[More about statistics](../../troubleshooting.md#statistics-and-saved-readings).

With the [M2 BLE pilot](../../configuration.md#bluetooth-discovery-and-pairing-labs),
the same sensor reports whole hours, including zero, from Bluetooth updates.
It becomes unavailable when its reading is stale or disconnected.
Hardware compatibility remains experimental.

This is not a live session timer and cannot be reset from this sensor.
