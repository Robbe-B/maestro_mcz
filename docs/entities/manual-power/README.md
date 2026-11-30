# Manual power

[All entities](../../entities.md#general-controls)

**Dropdown · AIR and HYDRO**

**Manual power** selects the stove's combustion power level, not fan speed or main
power.

![Home Assistant dark-theme Manual power entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Choose a level from the dropdown. Your model supplies the range; whether the setting is
used in the current preset is decided by the stove.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Available when your model provides this setting. The choices or limits shown in Home
Assistant come from your stove.

Use [Stove climate control](../climate/README.md) for Heat/Off and
[fan controls](../fans/README.md) for ventilation.
