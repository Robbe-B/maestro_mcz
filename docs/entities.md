# Entities and controls

[Documentation home](README.md) | [Configuration](configuration.md) | [Troubleshooting](troubleshooting.md)

Choose a feature below to see what it does, how it appears in Home Assistant,
and which stove generations and connections support it. Each page covers the
same function across models; different models do not need different guides.

**AIR** stoves heat rooms with air and fans. **HYDRO** stoves heat water and may
also have a room fan. **M1** and **M2** describe the stove generation, not how it
heats; M2 here includes the newer generation handled by the integration.

## Reading the support tables

Every feature page has an M1/M2 table for **Cloud** and **BLE** (Bluetooth).
✅ means implemented **when the model, equipment and reading conditions on
that page are met**, not guaranteed on every stove. ❌ means unavailable:
for Cloud, that generation is excluded; for BLE, support is **not implemented**,
not a statement about the stove's Bluetooth hardware.
All current features need the Maestro cloud.

A listed control is not a promise for every stove: the stove must supply a
matching control recognized by the integration. Its available choices and
temperature limits can differ from another model. The official app having a
feature does not guarantee a corresponding Home Assistant entity.

Names below are English defaults; Home Assistant translates them and keeps
your custom names. Use your actual entity IDs in automations. Images show real
Home Assistant controls in the default dark theme with sample data, not a
connected stove. Controls and layout can vary by model and Home Assistant version.

## General controls

### Climate

[Stove climate control](entities/climate/README.md) combines shared stove power,
the room-temperature target and supported presets in **one climate entity**.
There are no separate entities for each preset or each room-temperature setting.

### Other settings

| Feature | Home Assistant entity |
|---|---|
| [Manual power](entities/manual-power/README.md) | Dropdown for stove power, not fan speed |
| [Start / stop](entities/start-stop/README.md) | Switch for eco start / stop, not main power |
| [Timer](entities/timer/README.md) | Switch for the existing schedule, not a schedule editor |
| [Ignition delay](entities/ignition-delay/README.md) / [Shutdown delay](entities/shutdown-delay/README.md) | Two separate number controls |
| Start / stop hysteresis: [negative](entities/start-stop-negative-hysteresis/README.md) / [positive](entities/start-stop-positive-hysteresis/README.md) | Two temperature-margin controls |
| Ambient hysteresis: [negative](entities/ambient-negative-hysteresis/README.md) / [positive](entities/ambient-positive-hysteresis/README.md) | Two temperature-margin controls |
| [Tones](entities/tones/README.md) | Sound-level dropdown |

## AIR controls

[Fan 1, Fan 2 and Fan 3](entities/fans/README.md) control the room-air fans your model
provides. Each installed fan is a separate fan entity; supported speeds and
presets can change with the stove's operating mode.

## HYDRO controls

### Water temperatures

| Water being heated | Target control | Separate measured-temperature sensor |
|---|---|---|
| Water in the stove's heating system | [Heating water](entities/heating-water/README.md) | [Heating water temperature](entities/heating-water-temperature/README.md) |
| Stored domestic hot water | [Domestic hot water](entities/domestic-hot-water/README.md) | [Domestic hot water temperature](entities/domestic-hot-water-temperature/README.md) |
| Stored heating water in a buffer | [Buffer tank](entities/buffer-tank/README.md) | [Buffer tank temperature](entities/buffer-tank-temperature/README.md) |

Targets are water-heater entities, not independent boilers you can switch on.
Their **On**/**Off** state describes shared stove power, not heat delivery to a
particular tank. Standby still shows **On**. Use the [climate control](entities/climate/README.md)
for stove power.

### HYDRO installation configuration

These are physical installation settings, not options to change to reveal
entities. Leave changes to your installer. A supported installation still
needs the relevant model control or temperature reading.

| M2 configuration | Eligible temperature targets and hysteresis settings | Eligible tank-temperature measurement |
|---|---|---|
| 1 / 2 | Heating water; 2 provides instantaneous hot water, not a storage tank | No storage-tank measurement |
| 3 | Heating water and domestic hot water | Thermostat only: no measured domestic tank temperature |
| 4 | Heating water and domestic hot water | Domestic hot-water tank probe |
| 5 | Heating water and buffer tank | Thermostat only: no measured buffer temperature |
| 6 | Heating water and buffer tank | Buffer tank probe |

For **M1**, heating-water eligibility does not use this numbered table.
Domestic and buffer tanks need their respective input configured for a
thermostat or probe; measured tank temperatures need a probe. An unused or
unrecognized input does not establish support.

### Water-temperature margins

Negative and positive hysteresis are the temperature margins below and above
a target. They are separate number entities, not extra water heaters.
Use your stove manual or installer to decide appropriate values.

| Water setting | Negative margin | Positive margin |
|---|---|---|
| Heating water | [Negative hysteresis](entities/heating-water-negative-hysteresis/README.md) | [Positive hysteresis](entities/heating-water-positive-hysteresis/README.md) |
| Domestic hot water | [Negative hysteresis](entities/domestic-hot-water-negative-hysteresis/README.md) | [Positive hysteresis](entities/domestic-hot-water-positive-hysteresis/README.md) |
| Buffer tank | [Negative hysteresis](entities/buffer-negative-hysteresis/README.md) | [Positive hysteresis](entities/buffer-positive-hysteresis/README.md) |

### Room fan

[Room fan](entities/room-fan/README.md) provides the ventilation control offered by
some HYDRO models. It is not a circulation-pump control.

### Pump status

[Pump running](entities/pump-running/README.md) is a read-only indication.
[Circulation pump - on - minimum temperature](entities/pump-minimum-temperature/README.md)
is a different feature: a temperature threshold, not an on/off switch.

## Measurements and status

| Group | Read-only entity pages |
|---|---|
| Room temperatures | [Ambient temperature](entities/ambient-temperature/README.md), [Wi-Fi probe temperature](entities/wifi-probe-temperature/README.md) |
| Water temperatures | [Heating water temperature](entities/heating-water-temperature/README.md), [Domestic hot water temperature](entities/domestic-hot-water-temperature/README.md), [Buffer tank temperature](entities/buffer-tank-temperature/README.md) |
| Internal temperatures | [Exhaust temperature](entities/exhaust-temperature/README.md), [Board temperature](entities/board-temperature/README.md) |
| Operating information | [Current state](entities/current-state/README.md), [Current mode](entities/current-mode/README.md) |
| Mechanical information | [Exhaust fan speed](entities/exhaust-fan-speed/README.md), [Auger screw speed](entities/auger-screw-speed/README.md) |
| Maintenance | [Next maintenance](entities/next-maintenance/README.md) |

### System information

[Motherboard firmware](entities/motherboard-firmware/README.md),
[Active database](entities/active-database/README.md) and
[Panel firmware](entities/panel-firmware/README.md) are diagnostic sensors, not
update or configuration controls.

### Lifetime statistics

[Ignition count](entities/ignition-count/README.md),
[Total operating time](entities/total-operating-time/README.md) and
[Operating time at power 1 through 5](entities/operating-time-at-power/README.md)
are lifetime totals. These are separate from live readings and refresh hourly.

#### Statistics refresh behavior

Statistics refresh at startup and hourly. Turning off automatic polling also
stops scheduled statistics requests. A statistics failure does not interrupt
live heating controls.

Saved totals can remain visible while the stove is offline. They become
unavailable during a detected cloud-connection failure or when the latest
statistics request fails or omits that total. Recovery can reuse a saved total
if the last statistics request succeeded. Missing values are never treated
as zero.

### Consumption history

[Yesterday's consumption](entities/yesterdays-consumption/README.md) is a dated cloud
estimate, not a live meter or electricity measurement.

## Connectivity and alarms

| Entity | Purpose |
|---|---|
| [Cloud connection status](entities/cloud-connection-status/README.md) | Integration-to-cloud connection |
| [Device connection status](entities/device-connection-status/README.md) | Stove-to-cloud connection |
| [Alarm](entities/alarm/README.md) | Current error indication |
| [Last alarm code](entities/last-alarm-code/README.md) | Last reported alarm code |
| [Pellet level low](entities/pellet-level-low/README.md) | Hopper-probe warning |
| [Alarm reset](entities/alarm-reset/README.md) | Remote reset request, where permitted |

## Stove clock

[Set system date & time](entities/set-system-date-time/README.md) is a synchronization
button. [Date & time](entities/date-time/README.md) is a separate editable clock entity,
disabled by default. Neither edits the stove's timer schedule.

## Why entities differ between stoves

An entity can be **absent**, **disabled**, **unknown**, or **unavailable**:

| What you see | Meaning |
|---|---|
| Absent | The model, installation or required first reading did not qualify for discovery |
| Disabled | The entity exists, but Home Assistant is not loading it |
| Unknown | The entity exists but has no usable reading |
| Unavailable | Its required connection, update or supported configuration is currently missing |

Most live temperature and status sensors need a reading during setup. If a
reading first becomes available later, reload the integration to discover it.
System information, lifetime totals and yesterday's consumption can appear
after a later successful update without reloading.

To find disabled entities, open **Settings > Devices & services > Entities**,
filter by **Maestro MCZ**, and include disabled entities. Enable an entity only
if you need it and it applies to your stove.

Live controls and readings normally become unavailable when the stove or cloud
connection is lost. Connection indicators and saved history have different
rules, explained on their pages. Allow time for cloud updates after changing
a setting; see [response time](configuration.md#updates-and-response-time).

For an unexpected missing feature, follow the
[reporting guidance](troubleshooting.md#devices-or-entities-are-missing).
