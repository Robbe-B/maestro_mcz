# Fan 1, Fan 2 and Fan 3

[All entities](../../entities.md#air-controls)

**Fan controls · AIR room-air fans**

**Fan 1**, **Fan 2** and **Fan 3** control the room-air fans fitted to your stove. Each
available fan has its own entity. Three names do not mean every stove has three fans.

![Home Assistant dark-theme Fan 1, Fan 2 and Fan 3 entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

Fan 1 is the representative example. Fan 2 and Fan 3 use the same controls when fitted.

## Using the control

Choose a speed level, turn the fan off or open **Preset mode** for options such as
**Auto** or **Silent**, when offered. The percentage represents the stove's speed
levels, not measured airflow.

Speed requests outside your model's minimum and maximum levels are rejected.
**Off** remains a separate choice.
If the model does not provide usable speed limits, numbered speed controls are
unavailable. **Off** and declared presets can still be used when current readings
otherwise permit the fan control.

> [!NOTE]
> Turning a fan off does not turn off the stove. For the separate ventilation control on
> HYDRO models, see [Room fan](../room-fan/README.md).

### Preset options

![Home Assistant dark-theme Fan 1 preset menu with Auto and Silent](presets.png)

*Options depend on the model and current stove mode.*

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the model and reading conditions below.

Your model and current stove preset determine which fans, speed levels and presets are
available. A missing or disabled fan setting for that mode makes the fan unavailable.
If a mode change leaves the previous speed outside the new range, you can still
choose a supported setting. The speed stays unknown until the stove reports a
valid value for that mode.
After a restart, wait for the first current stove readings before using the fan.
With BLE, a normal refresh keeps the last still-current reading usable. A lost
connection or expired reading makes the fan unavailable.
On Cloud, the stove's Silent setting can make the fans unavailable until Silent
is left using the stove's controls.

### Silent and BLE

Silent applies to all room fans. Choosing Auto, a numbered speed or Off for one
fan clears Silent globally before changing that fan. If a command fails,
refresh the reading and check the stove before deciding what to do next.
Failed commands are not retried automatically.

BLE uses the same model-supported fans, speed levels and presets. It does not add
fans or allow changing the stove's operating mode.
