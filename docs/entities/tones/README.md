# Tones

[All entities](../../entities.md#general-controls)

**Tones** is a **dropdown** for the stove's sound level. Choose from the options
your model exposes, such as **Silent**, **Normal** or **High**.
This is not a fan-silencing control or a way to bypass safety alarms.

![Home Assistant dark-theme Tones dropdown with Normal selected](overview.png)

*Home Assistant dark-theme example with sample data. Available options depend on the model.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR or HYDRO models must supply the recognized sound-level control.
Only the options shown in your Home Assistant dropdown are offered.
