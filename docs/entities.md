# Entities and controls

[Documentation home](README.md) | [Configuration](configuration.md) | [Troubleshooting](troubleshooting.md)

**Not every stove supports every feature.** The names below are in English;
Home Assistant translates default names while keeping your custom names.
Use your actual entity IDs in dashboards and automations, not the display names.

**AIR** stoves warm rooms with heated air and fans. **HYDRO** stoves heat water
for the installed heating system and may also have a room fan.

AIR/HYDRO describes how the stove heats; **M1/M2** describes its generation.
Controls depend on your model and installed equipment.

Find [general controls](#general-controls), [AIR controls](#air-controls),
[HYDRO controls](#hydro-controls), or [readings](#measurements-and-status) below.

## General controls

### Climate

Use the main climate control to turn the stove on with **Heat** or off with **Off**.
Its temperature target is for the room, where supported. On HYDRO stoves, water
targets have [separate controls](#water-temperatures); whether room temperature
controls heat demand depends on the installation.

Possible presets include **Manual**, **Auto**, **Overnight**, **Comfort**, and **Turbo**. Your stove determines the available presets and temperature range.

**Auto** is a stove preset, not an alternative to the **Heat** or **Off** power choices.

Some older stoves may show extra presets they do not support. Use **Manual** or **Auto** if another preset does not work.

**Heat** means heating is enabled, not that the stove is burning; it may be
starting up, shutting down or on standby. HYDRO water-temperature controls use
this same power control: their **On**/**Off** states describe stove
power, not individual tank heating. Standby still shows **On**; these controls
have no separate power switches.

### Other settings

| Entity or group | Purpose |
|---|---|
| **Manual power** | Adjust the stove's power level, not fan speed |
| **Start / stop** | Enable or disable the stove's eco start / stop function; this is not the main power control |
| **Timer** | Enable or disable the existing timer, not edit its schedule |
| **Start / stop - delay in ignition / shutdown** | Adjust the exposed delays, in seconds |
| **Start / stop - negative / positive hysteresis** | Adjust the exposed start / stop temperature thresholds |
| **Ambient - negative / positive hysteresis** | Adjust exposed ambient-temperature hysteresis |
| **Tones** | Choose a supported sound level |

These numeric settings use the stove's allowed limits and whole-unit adjustments.
Consult your stove's manual before changing advanced settings.

## AIR controls

Up to three fans can be controlled. Available speeds and presets depend
on your stove and its operating mode. A fan unavailable in one mode may be
available in another.

HYDRO stoves can also have a [room fan](#room-fan).

## HYDRO controls

### Water temperatures

Supported HYDRO stoves show **Heating water**, **Domestic hot water** (storage
tank), and **Buffer tank**, depending on the HYDRO installation configuration.
Each shows its temperature and target where supported.

Targets stay within the stove's allowed range. Some controls are read-only or
accept only whole degrees. M2 decimal controls adjust in tenths of a degree.
Missing data shows as unknown; unavailable controls cannot be adjusted.

**Circulation pump - on - minimum temperature** adjusts the pump-on temperature
threshold on supported HYDRO models.

**Heating water**, **Domestic hot water**, and **Buffer tank** each have negative
and positive hysteresis controls for the temperature margins below and above their
target, where supported.
These controls follow the HYDRO installation configuration.
Tank settings remain available with an external thermostat.
On M2 stoves, enter these margins in steps of 0.1 °C.

### HYDRO installation configuration

For **M2 stoves**, the HYDRO installation configuration determines the available
controls:

| Configuration | Water-temperature controls | Tank temperature reading |
|---|---|---|
| 1 / 2 | Heating water; 2 also supports instantaneous hot water, not a storage tank | No tank |
| 3 / 4 | Heating water + Domestic hot water storage | 3: thermostat only; 4: temperature probe |
| 5 / 6 | Heating water + Buffer tank | 5: thermostat only; 6: temperature probe |

For **M1 stoves**, buffer and domestic hot-water tanks depend on their configured
probe or thermostat inputs, not the M2 table above. Probes provide measured
temperatures; thermostat-only tanks do not.

These settings describe the physical installation. Do not change them to make
entities appear; leave installation-setting changes to your installer.

### Room fan

On supported HYDRO stoves, **Room fan** controls room ventilation without needing
a climate preset. **Auto** and **Silent** are fan settings where supported.

## Measurements and status

| Group | Implemented sensor names |
|---|---|
| Room and heating temperatures | Ambient temperature, Heating water temperature, Domestic hot water temperature, Buffer tank temperature, Wi-Fi probe temperature |
| Internal temperatures | Exhaust temperature, Board temperature |
| Operating information | Current state, Current mode, Last alarm code |
| Mechanical information | Exhaust fan speed, Auger screw speed |
| Maintenance | Next maintenance |

Operating modes and recognized status labels follow your Home Assistant language. Unrecognized statuses are shown as reported by the stove. The **Current state** sensor also provides the original stove-reported text in its attributes.

### System information

**Motherboard firmware** combines the board type and software version shown on the device page. **Active database** shows the name of the stove's active settings database. M2 stoves can also show **Panel firmware** when reported; M1 stoves do not have this sensor.

These read-only sensors appear after the stove supplies usable details and are
enabled by default for history. They follow live updates and become unavailable
when the stove or cloud connection is lost. Missing readings show as unknown.

### Lifetime statistics

**Ignition count**, **Total operating time**, and **Operating time at power 1**
through **5** show lifetime totals. They appear under diagnostic entities once
the cloud supplies a reading. Times display in whole hours, with finer detail
kept for history; missing readings are not zero.

Statistics refresh at startup and hourly, separately from live readings.
Disabling polling also stops scheduled statistics updates. A statistics failure
does not interrupt heating controls. Saved readings can remain visible while
the stove is offline, but become unavailable during a detected cloud connection
failure. They return after recovery if the last statistics request succeeded.

**Next maintenance** shows the stove-reported hours until servicing and follows live stove updates, not the hourly statistics schedule.

### Consumption history

**Yesterday's consumption** shows the cloud's estimate in kWh, not electricity
drawn by the stove. It is unavailable on M1 stoves and appears only after a
reading for yesterday is returned, including a genuine zero.

It refreshes at startup, at 00:05, and hourly to include later corrections.
The stove's timezone is used, or Home Assistant's if none is supplied.
Attributes show the consumption date and last successful retrieval time.

The reading can remain visible while the stove is offline. It becomes unavailable
if the cloud connection or history request fails, or yesterday's reading is
missing. After recovery, a saved reading returns if the last request succeeded.
The old value may remain until 00:05; publication delays can leave the next
reading missing. Missing data does not mean zero consumption or lack of support.

This is not a live meter and does not provide Energy dashboard integration or
historical imports.

### Pump status

**Pump running** shows the circulation-pump indication reported by HYDRO stoves:
on means an active pump output, off means stopped. It applies to every HYDRO
installation configuration and does not depend on tank temperature probes.
Missing readings stay unknown; a disconnected stove makes it unavailable.
This is not a water-flow measurement or a pump control.

## Connectivity and alarms

**Cloud connection status** and **Device connection status** help distinguish the integration-to-cloud connection from the stove-to-cloud connection. See [how to interpret them](configuration.md#connectivity-and-limitations).

The **Alarm** binary sensor indicates an error state. **Last alarm code** provides the last reported code. Use the stove's manual or MCZ support to interpret a code; this integration is not a fault-diagnosis or safety system.

**Pellet level low** follows the hopper probe: on means low, off means enough
pellets. It appears only for an enabled probe with a reading. Disabling the probe,
or an unknown enabled status, clears the reading rather than reporting low
pellets. Other warnings may update at different times; low pellets alone do not
mean the stove has an alarm.

The **Alarm reset** button sends a remote reset request when the model exposes one; it cannot clear every alarm. Some alarms require physical intervention and a reset on the stove's own panel. The button cannot bypass that restriction.

For example, MCZ manual guidance lists **A01, A02, A03, A05, and A21** as alarms that can only be reset from the stove's panel. The applicable codes may differ for your model. Resolve the cause and follow your stove's manual before attempting a reset or restart.

## Stove clock

**Set system date & time** requests synchronization with Home Assistant's system time. **Date & time** provides a separate editable stove-clock entity, but is **disabled by default**.

After changing the clock, check it on the stove, especially if you rely on its timer.

## Why entities differ between stoves

Model, installed software, operating mode and accessories determine availability.
An entity may be absent, disabled by default, or unavailable in a particular mode;
these are different situations.

To inspect disabled entities, open **Settings > Devices & services > Entities**, filter by **Maestro MCZ**, and include disabled entities. Enable an entity only if you need it and it applies to your stove.

If a supported feature is missing, follow [the reporting guidance](troubleshooting.md#devices-or-entities-are-missing).

---

**Need help?** [Troubleshoot a missing or unavailable entity](troubleshooting.md)
