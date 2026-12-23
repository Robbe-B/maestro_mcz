# Operating time at power 1 through 5

[All entities](../../entities.md#lifetime-statistics)

**Read-only diagnostic totals · hours · AIR and HYDRO**

**Operating time at power 1**, **Operating time at power 2**, **Operating time at power
3**, **Operating time at power 4** and **Operating time at power 5** are separate
lifetime working-time totals, one for each power level.

![Home Assistant dark-theme Operating time at power 1 through 5 entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

Power 1 is the representative example. The other levels use the same presentation.

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ After verified pairing |

✅ Subject to the conditions below. M1 remains Cloud-only.

Each sensor appears individually once supplied, including zero. Not all five
must appear together. Whole hours are displayed, with finer detail retained when
Cloud supplies it. BLE reports whole hours. See
[shared lifetime-total availability](../../entities.md#statistics-refresh-behavior)
for saved Cloud values and fresh BLE readings.

These are not resettable service or session timers.
