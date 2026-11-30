# Set system date & time

[All entities](../../entities.md#stove-clock)

**Set system date & time** is a **button** that requests synchronization of
the stove clock with Home Assistant's current system time, using Home Assistant's
configured timezone. It is enabled by default on supported models.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR or HYDRO models need recognized stove-clock controls.
Only clock components the model exposes can be sent; for example, M1 clock
controls do not include seconds. Missing clock components are not created.

After pressing the button, check the time on the stove, especially if you
use its timer. This is not a schedule editor.
For manual clock editing, see the separate [Date & time entity](../date-time/README.md).
