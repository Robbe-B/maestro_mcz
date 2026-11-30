# Operating time at power 1 through 5

[All entities](../../entities.md#lifetime-statistics)

**Operating time at power 1**, **Operating time at power 2**,
**Operating time at power 3**, **Operating time at power 4** and
**Operating time at power 5** are five separate **read-only diagnostic sensors**.
Each totals the stove's lifetime working time at that power level.
This page covers the same function repeated for the five levels.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models qualify for each sensor individually when the cloud
supplies its total. Not all five need to appear together. Times display in
whole hours, with finer detail retained where supplied.

Totals refresh at startup and hourly. They can remain available while the
stove is offline, but not during a detected cloud or statistics-request
failure. Missing totals are not zero.
See [statistics refresh behavior](../../entities.md#statistics-refresh-behavior).
