# Stove climate control

[All entities](../../entities.md#general-controls)

The stove's main **climate entity** combines shared stove power, a room-temperature
target where supported, and its available presets. It uses the stove's name,
not a separate entity for each room target or preset.

Choose **Heat** to enable heating or **Off** to request shutdown. **Heat** does
not mean the flame is burning: the stove may be starting, stopping or on standby.
The current action gives more detail.

![Home Assistant dark-theme stove climate dialog with room temperature, target, power mode and preset controls](overview.png)

*Home Assistant dark-theme example with sample data. Controls vary by model.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

Both AIR and HYDRO models need a recognized power control. A room target and
presets are added only when matching controls are provided. The first recognized
room target is used; additional advertised room targets do not create extra
climate entities.

Possible presets include **Manual**, **Auto**, **Overnight**, **Comfort** and
**Turbo**. Your model determines the list and allowed temperature range.
**Auto** is a preset, not an alternative to the **Heat**/**Off** power choices.
Some older stoves can advertise presets they cannot use; try Manual or Auto
if another preset does not work.

![Home Assistant climate power menu expanded to show Heat and Off](modes.png)

![Home Assistant climate preset menu expanded to show Manual, Auto, Overnight, Comfort and Turbo](presets.png)

*The same sample entity with its power and preset menus open. Your model
determines which presets appear.*

On HYDRO stoves, this remains a room target; how it affects heat demand depends
on the installation. Use the separate [water-temperature controls](../../entities.md#water-temperatures)
for water targets. All share this stove power control.
