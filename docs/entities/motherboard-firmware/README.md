# Motherboard firmware

[All entities](../../entities.md#system-information)

**Motherboard firmware** is a **read-only diagnostic text sensor** combining
the reported board type and software version, also used in the device details.
It is enabled by default so Home Assistant can keep its history.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

Available for AIR or HYDRO models after usable firmware details are received.
It can appear on a later update without reloading. The entity does not install
firmware or check for updates. It follows live connection availability;
missing details are not invented.
