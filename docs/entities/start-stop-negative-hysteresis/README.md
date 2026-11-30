# Start / stop - negative hysteresis

[All entities](../../entities.md#general-controls)

**Start / stop - negative hysteresis** is a **temperature-margin number control**
for the below-target side of eco start / stop. It changes a margin, not the room
target itself. Consult your manual for how the stove uses it to resume heating.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR or HYDRO models must provide the recognized setting. Use the displayed
range and whole-degree increments. This is separate from
[ambient hysteresis](../ambient-negative-hysteresis/README.md) and applies to
the [Start / stop](../start-stop/README.md) function.
