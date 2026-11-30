# Last alarm code

[All entities](../../entities.md#connectivity-and-alarms)

**Last alarm code** is a **read-only diagnostic sensor** for the last code
reported by the stove. A historical code does not necessarily mean that alarm
is currently active.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models need to provide this reading during setup.
Compare with [Alarm](../alarm/README.md) and [Current state](../current-state/README.md).
Use your stove's manual or MCZ support to interpret the code; the integration
does not diagnose its cause or establish that a reset is safe.
