# Active database

[All entities](../../entities.md#system-information)

**Active database** is a **read-only diagnostic text sensor** for the stove's
active settings database name. This is the stove's settings information,
not Home Assistant's database.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models qualify after a usable database name is received or
recognized. The sensor can appear after a later update and is enabled by
default for history. Not every reported database identifier can be translated
into a name.

It does not select, edit or download settings databases. Connection loss
makes the entity unavailable like other live diagnostics.
