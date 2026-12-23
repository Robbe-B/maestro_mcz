# Heating water

[All entities](../../entities.md#water-temperatures)

**Water-heater target control · HYDRO**

**Heating water** lets you view and adjust the target for water heated inside the stove
for the heating system. The current temperature is shown when a valid reading is
available.

![Home Assistant dark-theme Heating water entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

Sample temperatures and limits; your stove supplies its own.

## Using the control

Adjust the target with the dial or buttons, using the displayed limits.
Whole-degree-only controls reject fractional values; M2 decimal controls offer
0.1-degree buttons. A setting can be read-only if adjustment is not allowed or its
limits are missing. The stove's reported heating-water maximum can further lower the
upper limit.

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
setting does not guarantee it is available. M1 has no additional numbered-installation
restriction. M2 needs
[HYDRO installation configuration](../../troubleshooting.md#hydro-water-controls-and-probes)
1–6. Lost installation support or connectivity makes the entity unavailable.
BLE adjustment also needs valid current target and water-temperature readings,
plus a fresh heating-water maximum from the stove. Missing limits leave adjustment
unavailable rather than assuming a maximum.

See the separate
[heating water temperature sensor](../heating-water-temperature/README.md). Missing
readings remain unknown.
