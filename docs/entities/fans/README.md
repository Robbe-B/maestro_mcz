# Fan 1, Fan 2 and Fan 3

[All entities](../../entities.md#air-controls)

**Fan controls · AIR room-air fans; HYDRO models may offer Room fan**

**Fan 1**, **Fan 2** and **Fan 3** control the room-air fans fitted to your stove. Each
available fan has its own entity; three names do not mean every stove has three fans.

![Home Assistant dark-theme Fan 1, Fan 2 and Fan 3 entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

Fan 1 is the representative example; Fan 2 and Fan 3 use the same controls when fitted.

## Using the control

Choose a speed level, turn the fan off or open **Preset mode** for options such as
**Auto** or **Silent**, when offered. The percentage represents the stove's speed
levels, not measured airflow.

> [!NOTE]
> Turning a fan off does not turn off the stove. For the separate ventilation control on
> HYDRO models, see [Room fan](../room-fan/README.md).

### Preset options

![Home Assistant dark-theme Fan 1 preset menu with Auto and Silent](presets.png)

*Options depend on the model and current stove mode.*

## Availability

**Stoves:** AIR room-air fans; HYDRO models may offer Room fan.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. BLE is an experimental M2 pilot, not verified
hardware compatibility or complete local stove control.

Your model and current stove preset determine which fans, speed levels and presets are
available. A missing or disabled fan setting for that mode makes the fan unavailable.
The stove's Silent setting can make the fans unavailable in Home Assistant until
Silent is left using the stove's controls. With BLE, Silent applies to all room
fans. A command for Auto, a numbered speed or Off for one fan clears Silent
globally before changing that fan. A failed command is not
retried automatically; refresh the reading before deciding what to do next.

BLE uses the same model-supported fans, speed levels and presets; it does not add
fans or allow changing the stove's operating mode.
