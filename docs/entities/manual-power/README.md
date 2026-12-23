# Manual power

[All entities](../../entities.md#general-controls)

**Dropdown · AIR and HYDRO**

**Manual power** selects the stove's combustion power level, not fan speed or main
power.

![Home Assistant dark-theme Manual power entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Choose a level from the dropdown. Your model supplies the range. Whether the setting is
used in the current preset is decided by the stove.
Values outside the displayed choices are rejected, including in automations.

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. M1 remains Cloud-only.

Available when your model provides this setting and usable choices.
The displayed choices come from your stove.

BLE needs a current supported level and can use confirmed saved model details
after an offline restart. As with other controls, the display waits for
[the reported result](../../configuration.md#updates-and-response-time).

Use [Stove climate control](../climate/README.md) for Heat/Off and
[fan controls](../fans/README.md) for ventilation.
