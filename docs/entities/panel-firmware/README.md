# Panel firmware

[All entities](../../entities.md#system-information)

**Read-only diagnostic text sensor · AIR and HYDRO**

**Panel firmware** shows the software version reported for the stove's connection
module, not a separate handheld remote. It does not
install firmware or check for updates.

![Home Assistant dark-theme Panel firmware entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ❌ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ M1 has no supported reading.

Available only on M2, after a usable panel version is received. It can appear on a later
update without reloading and is enabled by default for history. M1 does not provide this
entity; live connection loss makes it unavailable.

Experimental M2 BLE refreshes this information when connecting and hourly while
connected, even if automatic live polling is disabled. Hardware compatibility
still needs testing.
