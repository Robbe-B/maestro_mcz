# Stove climate control

[All entities](../../entities.md#general-controls)

**Climate control · AIR and HYDRO**

Control shared stove power, adjust the room-temperature target and choose an operating
preset. This entity uses your stove's name; the example is named **Stove**.

![Home Assistant dark-theme Stove climate control entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Choose **Heat** to enable heating or **Off** to request shutdown. Adjust the room target
with the dial or buttons, within your model's displayed limits.

Open **Preset** to choose from the options your model supplies, such as **Manual**,
**Auto**, **Overnight**, **Comfort** or **Turbo**. On some older models, advertised
presets may not work; use Manual or Auto if that happens.

> [!NOTE]
> **Heat** means the stove is enabled, not necessarily burning. Check
> [Current state](../current-state/README.md) for startup, standby or cooling down.
> **Auto** is a preset, not an alternative to Heat/Off.

### Power and presets

![Home Assistant dark-theme climate power menu showing Heat and Off](modes.png)

*Power choices on the same sample entity.*

![Home Assistant dark-theme climate preset menu showing Manual, Auto, Overnight, Comfort and Turbo](presets.png)

*Sample preset menu. The list depends on your model.*

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to your model's controls and the conditions below. BLE remains an
[experimental M2 pilot](../../configuration.md#bluetooth-discovery-and-pairing-labs);
hardware compatibility and recovery still need testing.

BLE uses this same entity for Heat/Off, room temperature, the selected room target
and your model's presets. A successful command does not mean ignition or shutdown
has finished: the display waits for the stove's next reported state. Unknown or
stale observations make the control unavailable rather than guessing its power.
Other temperature probes are not substituted for the installation's room temperature.
Heat waits until the stove is fully off. After a power request, another power change
waits for a fresh report confirming the first request; an acknowledgement alone is
not enough. Alarm and service states do not establish a safe heating-power state.

Available when your model provides a power control. A room target and presets appear
only with valid limits or choices. Older M1 stoves also need a recognized firmware
version before presets can be offered. One room target is used; additional room settings do
not create extra climate entities.

On HYDRO models, this is still a room-temperature target. The separate
[water-temperature controls](../../entities.md#water-temperatures) share this stove
power control but remain unavailable over BLE. Schedule editing is not provided.
