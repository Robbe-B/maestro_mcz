# Domestic hot water

[All entities](../../entities.md#water-temperatures)

**Water-heater target control · HYDRO**

**Domestic hot water** lets you view and adjust the target for water in a domestic
hot-water storage tank. Only a probe installation shows a measured tank temperature; a
thermostat can still provide the target.

![Home Assistant dark-theme Domestic hot water entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

Thermostat-only sample: only the target is shown.

## Using the control

Adjust the target with the dial or buttons, using the displayed limits.
Whole-degree-only controls reject fractional values; M2 decimal controls offer
0.1-degree buttons. A setting can be read-only if adjustment is not allowed or its
limits are missing.

> [!NOTE]
> There is **no independent power or mode control**. On/Off follows
> [shared stove power](../climate/README.md), including On during standby; it does not
> mean this water is actively being heated.

## Availability

**Stoves:** HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ BLE is not implemented for M1.

Your model must supply this target setting; a separate temperature sensor or hysteresis
setting does not guarantee it is available. M1 needs the domestic-tank input configured
for a thermostat or probe. M2 needs
[HYDRO installation configuration](../../troubleshooting.md#hydro-water-controls-and-probes)
3 (thermostat) or 4 (probe). Configuration 2 supplies instantaneous hot water, not this
storage-tank feature. Lost installation support or connectivity makes the entity
unavailable.
BLE adjustment needs a valid target reading. A probe installation also needs a
valid measured tank temperature; a thermostat installation does not.

See the separate
[domestic hot water temperature sensor](../domestic-hot-water-temperature/README.md).
Missing readings remain unknown.
