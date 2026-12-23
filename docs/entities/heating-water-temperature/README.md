# Heating water temperature

[All entities](../../entities.md#water-temperatures)

**Read-only temperature sensor · HYDRO**

**Heating water temperature** shows the temperature of water heated inside the stove,
not a domestic or buffer tank. It is a measurement, not a target setting.

![Home Assistant dark-theme Heating water temperature entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

> [!NOTE]
> The separate [Heating water target](../heating-water/README.md) needs a
> model-supported control. This measurement can exist without that control.

## Availability

**Stoves:** HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ Not implemented.

M1 has no additional numbered-installation restriction. M2 needs
[HYDRO installation configuration](../../troubleshooting.md#hydro-water-controls-and-probes)
1–6. The sensor appears after a valid reading, including during a later update
without reloading. Lost probe eligibility or connectivity makes it unavailable.

BLE combines the saved model with the stove's current installation and measured
temperature. It does not need an earlier Cloud temperature reading. A saved model
alone cannot establish the installation or probe; missing values remain unavailable.
