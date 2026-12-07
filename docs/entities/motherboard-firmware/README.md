# Motherboard firmware

[All entities](../../entities.md#system-information)

**Read-only diagnostic text sensor · AIR and HYDRO**

**Motherboard firmware** shows the stove's reported board type and software version,
also used in the device details. It does not install firmware or check for updates.

![Home Assistant dark-theme Motherboard firmware entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ M1 has no BLE support.

Appears after usable firmware details are received, including on a later update without
reloading. Enabled by default for history; live connection loss makes it unavailable.

Experimental M2 BLE refreshes this information when connecting and hourly while
connected, even if automatic live polling is disabled. Hardware compatibility
still needs testing. Panel firmware is a separate reading.
