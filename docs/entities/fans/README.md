# Fan 1, Fan 2 and Fan 3

[All entities](../../entities.md#air-controls)

Each supported room-air fan appears as its own **fan entity**: **Fan 1**,
**Fan 2** or **Fan 3**. Adjust ventilation using the available speed control,
on/off actions and presets. The percentage represents the stove's speed levels,
not a measured airflow or motor-speed percentage.

![Home Assistant dark-theme Fan 1 dialog showing five speed levels and Off](overview.png)

*Home Assistant dark-theme example with sample data. Speeds and presets vary by model and mode.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

These are normally AIR stove fans. A fan is created only when the model exposes
a recognized control; three entries here do not mean every stove has three fans.
On HYDRO models, look for [Room fan](../room-fan/README.md) when provided.

The current stove preset determines which fan controls and speed levels can
be used. A missing or disabled control for that mode makes the fan unavailable.
The stove's Silent setting can also make fan controls unavailable.
Fan off does not turn off the stove.

![Home Assistant Fan 1 preset menu expanded to show Auto and Silent](presets.png)

*The same sample fan with its preset menu open. Only presets supplied for the
current model and stove mode are available.*
