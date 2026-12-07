# Operating time at power 1 through 5

[All entities](../../entities.md#lifetime-statistics)

**Read-only diagnostic totals · hours · AIR and HYDRO**

**Operating time at power 1**, **Operating time at power 2**, **Operating time at power
3**, **Operating time at power 4** and **Operating time at power 5** are separate
lifetime working-time totals, one for each power level.

![Home Assistant dark-theme Operating time at power 1 through 5 entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

Power 1 is the representative example; the other levels use the same presentation.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ Experimental, after verified pairing |

✅ Subject to the conditions below. M1 remains Cloud-only.

With Cloud, each sensor appears individually once supplied; not all five must
appear together. Whole hours are displayed, with finer detail retained when supplied.
Refreshes at startup and hourly. Saved totals can remain visible with the stove offline,
but not during a cloud or statistics-request failure.
[More about statistics](../../troubleshooting.md#statistics-and-saved-readings).

With the [M2 BLE pilot](../../configuration.md#bluetooth-discovery-and-pairing-labs),
these same five sensors report whole hours, including zero, from Bluetooth updates.
Stale or disconnected readings become unavailable; hardware compatibility remains
experimental. These are lifetime totals, not resettable service or session timers.
