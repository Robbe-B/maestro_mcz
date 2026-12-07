# Active database

[All entities](../../entities.md#system-information)

**Read-only diagnostic text sensor · AIR and HYDRO**

**Active database** shows the name of the stove's active settings database. This is the
stove's settings information, not Home Assistant's database.

![Home Assistant dark-theme Active database entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ M1 has no BLE support.

Appears after a usable name is received or identified, including on a later update
without reloading. Not every identifier can be translated into a name. Enabled by
default for history; live connection loss makes it unavailable.

Experimental M2 BLE refreshes the reported name when connecting and hourly while
connected, even if automatic live polling is disabled. Hardware compatibility
still needs testing; blank names and untranslated numeric identifiers stay unavailable.

This entity cannot select, edit or download settings databases.
