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
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

M1 has no additional numbered-installation restriction. M2 needs
[HYDRO installation configuration](../../troubleshooting.md#hydro-water-controls-and-probes)
1–6. A valid reading is needed during setup. If it appears later, reload the
integration. Lost probe eligibility or connectivity makes the sensor unavailable.
