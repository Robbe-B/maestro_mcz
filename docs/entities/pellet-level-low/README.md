# Pellet level low

[All entities](../../entities.md#connectivity-and-alarms)

**Pellet level low** is a **read-only binary sensor** for the hopper level
probe. On means the probe reports the reserve warning; Off means enough pellets.
It is not a weight measurement or a percentage estimate.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR or HYDRO models must expose a recognized probe setting, report it enabled,
and supply a probe reading before the sensor appears. No sensor is inferred
just because the model could accept that accessory.

If the probe is disabled or its enabled status is unknown, the reading clears
to unknown rather than reporting low pellets. The same applies to a missing
probe reading; connection loss makes it unavailable.
Other warnings can update at different times, and low pellets alone do not
mean [Alarm](../alarm/README.md) is active.
