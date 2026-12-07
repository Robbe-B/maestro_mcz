# Ignition count

[All entities](../../entities.md#lifetime-statistics)

**Read-only diagnostic total · AIR and HYDRO**

**Ignition count** shows the stove's lifetime ignition total, not the number of
ignitions since Home Assistant started.

![Home Assistant dark-theme Ignition count entity with sample data](overview.png)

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
the same sensor reads the current stove total, including zero. It follows the
Bluetooth updates and becomes unavailable if that reading is stale or disconnected.
Hardware compatibility remains experimental; the sensor cannot reset the total.
