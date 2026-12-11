# Room fan

[All entities](../../entities.md#room-fan)

**Fan control · HYDRO models with room ventilation**

**Room fan** controls the fan that warms the room with air. It does not control water
circulation or shared stove power.

![Home Assistant dark-theme Room fan entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Select one of the available speed levels, turn the fan off or choose a preset such as
**Auto** or **Silent** when offered. Percentages select levels; they are not measured
airflow.

## Availability

**Stoves:** HYDRO models with room ventilation.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. BLE is an experimental M2 pilot, not verified
hardware compatibility or complete local stove control.

Available when the model offers an enabled room-fan setting. Unlike the
[AIR fan controls](../fans/README.md), it does not depend on matching a climate preset.
The stove's Silent setting can still make readings unavailable. Silent applies to
all room fans; selecting Auto, a numbered speed or Off clears it globally before
changing this fan. Commands are not retried automatically after a failure.

For water circulation, see [Pump running](../pump-running/README.md).
