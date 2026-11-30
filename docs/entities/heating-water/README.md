# Heating water

[All entities](../../entities.md#water-temperatures)

**Heating water** is a **water-heater entity** for water heated inside the stove
for the heating system. It shows a target and, when available, a current
temperature. Change only the target: there is **no independent power switch**.
Its On/Off state follows [shared stove power](../climate/README.md), including On in standby.

![Home Assistant dark-theme Heating water dialog with current and target temperatures and no power buttons](overview.png)

*Home Assistant dark-theme example with sample data. Values and permitted range are examples.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

Requires a HYDRO model with a recognized heating-water target control.
M1 has no extra installation-number restriction here; M2 requires
[HYDRO installation configuration](../../entities.md#hydro-installation-configuration)
1 through 6. A separate [temperature sensor](../heating-water-temperature/README.md)
or hysteresis setting does not guarantee this target control is recognized.

Use the displayed limits. M2's reported heating-water maximum can lower the
allowed upper limit. Whole-degree-only controls reject fractional targets;
M2 decimal controls show 0.1-degree adjustment buttons. A matched control can
be read-only if its model does not permit adjustment or supplies unusable limits.

Missing current or target readings stay unknown independently. Loss of
connectivity or installation support makes the entity unavailable.
