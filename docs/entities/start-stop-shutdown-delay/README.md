# Start / stop - delay in shutdown

[All entities](../../entities.md#general-controls)

**Number control · seconds · AIR and HYDRO**

**Start / stop - delay in shutdown** changes the delay associated with entering eco
standby. It is a setting, not a countdown or the duration of ignition or cooling down.

![Home Assistant dark-theme Start / stop - delay in shutdown entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Adjust in whole seconds within the displayed range. Its effect depends on
[Start / stop](../start-stop/README.md) and the stove's own operating rules.
Fractional seconds or values outside your model's current limits are rejected,
not rounded.

> [!WARNING]
> Check your stove manual or installer before changing standby timing.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. BLE is an experimental M2 pilot, not verified
hardware compatibility or complete local control. M1 remains Cloud-only.

Available when your model provides this setting and valid adjustment limits.
The displayed limits come from your stove.

BLE confirms changes through [normal updates](../../troubleshooting.md#bluetooth-pilot-and-recovery).
Missing or stale readings prevent adjustment.
