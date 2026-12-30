# Room fan

[All entities](../../entities.md#room-fan)

**Fan control · HYDRO models with room ventilation**

**Room fan** controls the fan that warms the room with air. It does not control water
circulation or shared stove power.

![Home Assistant dark-theme Room fan entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Choose a speed within your model's supported range, turn the fan off or choose a
preset such as **Auto** or **Silent** when offered. Percentages select levels.
They are not measured airflow.
If speed limits are missing, numbered speeds are unavailable. **Off** and offered
presets remain independent controls when current readings permit them.

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the model and reading conditions below.

Available when the model offers an enabled room-fan setting. Unlike the
[AIR fan controls](../fans/README.md), it does not depend on matching a climate preset.
After a restart, wait for current stove readings before using it. The same
[reading availability](../fans/README.md#availability) rules apply.
On Cloud, Silent can still make readings unavailable. For Bluetooth's shared
Silent setting and how changing one fan affects the others, see
[Silent and BLE](../fans/README.md#silent-and-ble).

For water circulation, see [Pump running](../pump-running/README.md).
