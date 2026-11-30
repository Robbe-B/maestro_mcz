# Start / stop - delay in ignition

[All entities](../../entities.md#general-controls)

**Start / stop - delay in ignition** is a **number control**, in seconds, for the
delay associated with leaving eco standby. It does not schedule an ignition
or report how long ignition physically takes.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR or HYDRO models must supply the recognized delay control. Adjust in
whole seconds within the displayed range. Its effect depends on
[Start / stop](../start-stop/README.md) and the stove's operating rules.
Check your manual before changing it.
