# Panel firmware

[All entities](../../entities.md#system-information)

**Panel firmware** is a **read-only diagnostic text sensor** for the reported
control-panel software version. It is not a firmware-update control.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ❌ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

M2 AIR or HYDRO models need to report a usable panel version. M1 does not
provide this entity in the integration. On eligible stoves it can appear
after a later update without reloading and is enabled by default for history.
It follows live connection availability.
