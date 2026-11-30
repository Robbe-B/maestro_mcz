# Total operating time

[All entities](../../entities.md#lifetime-statistics)

**Total operating time** is a **read-only diagnostic sensor** for the stove's
lifetime working time. Home Assistant displays whole hours while preserving
finer detail for history when supplied.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models qualify once the cloud returns a usable total.
This is not a live session timer and cannot be reset from this entity.
It refreshes at startup and hourly; the sensor can appear on a later update.

Saved readings can remain available with the stove offline, but become
unavailable during a detected cloud or statistics-request failure.
Missing data is not zero. See [statistics refresh behavior](../../entities.md#statistics-refresh-behavior).
