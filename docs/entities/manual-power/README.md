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
Values outside the displayed choices are rejected, including in automations.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. M1 remains Cloud-only.

Available when your model provides this setting and usable choices.
The displayed choices come from your stove.

BLE support is an [experimental M2 pilot](../../configuration.md#bluetooth-discovery-and-pairing-labs).
It uses the same dropdown and model-declared levels, including after an offline
restart with confirmed saved model details. A live BLE connection and a current
supported level are required. After choosing a level, the displayed state changes
when the stove reports it; a command is never silently resent through Cloud.
Hardware compatibility still needs testing.

Use [Stove climate control](../climate/README.md) for Heat/Off and
[fan controls](../fans/README.md) for ventilation.
