# Start / stop - delay in shutdown

[All entities](../../entities.md#general-controls)

**Start / stop - delay in shutdown** is a **number control**, in seconds, for the
delay associated with entering eco standby. It is not a countdown or the
duration of the stove's cooling-down process.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR or HYDRO models must supply the recognized delay control. Adjust in
whole seconds within the displayed range. Its effect depends on
[Start / stop](../start-stop/README.md) and the stove's operating rules.
Check your manual before changing it.
