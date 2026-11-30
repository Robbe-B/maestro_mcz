# Heating water - negative hysteresis

[All entities](../../entities.md#water-temperature-margins)

**Heating water - negative hysteresis** is a **number control** for the
temperature margin below the heating-water target. It is not another target
or an on/off control. Follow your manual or installer when choosing a margin.

![Home Assistant dark-theme Heating water negative hysteresis dialog with a temperature-margin slider](overview.png)

*Home Assistant dark-theme example with sample data. The range is model-dependent.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

HYDRO only, with a recognized setting. M1 has no extra installation-number
restriction; M2 needs [HYDRO installation configuration](../../entities.md#hydro-installation-configuration)
1 through 6. This is independent of whether the
[heating-water target entity](../heating-water/README.md) can be created.

Use the displayed range: M1 adjustments are in whole degrees; M2 uses
0.1-degree steps. Lost installation support makes the setting unavailable
and prevents adjustment.
