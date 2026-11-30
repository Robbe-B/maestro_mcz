# Manual power

[All entities](../../entities.md#general-controls)

**Manual power** is a **dropdown** for the stove's combustion power setting.
Choose one of the levels offered by your model; this does not set fan speed.
Whether that setting is used in the current preset is determined by the stove.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

Available for AIR or HYDRO models that provide a recognized manual-power
control. The model supplies the available levels; do not assume every stove
uses the same range. Use the [climate control](../climate/README.md) for shared stove power
and [fan entities](../fans/README.md) for ventilation.
