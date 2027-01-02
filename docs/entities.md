# Entities and controls

[Documentation home](README.md) | [Configuration](configuration.md) | [Troubleshooting](troubleshooting.md)

Find the control or reading you need below. Each feature page includes a
Home Assistant example, instructions and a support table for your stove.

## Find a feature

| I want to… | Go to |
|---|---|
| Turn the stove on/off or change the room target | [Stove climate control](entities/climate/README.md) |
| Adjust room ventilation | [AIR fans](#air-controls) or [HYDRO room fan](#room-fan) |
| Change a water target or check a tank temperature | [Water temperatures](#water-temperatures) |
| Adjust eco standby, timing or temperature margins | [General settings](#other-settings) or [water margins](#water-temperature-margins) |
| Understand a reading or operating phase | [Measurements and status](#measurements-and-status) |
| Check alarms or a connection problem | [Connectivity and alarms](#connectivity-and-alarms) |
| Check installed versions or available updates | [System information](#system-information) or [firmware updates](#firmware-updates) |
| Check consumption, lifetime totals or the clock | [Statistics](#lifetime-statistics), [consumption](#consumption-history) or [clock](#stove-clock) |

**AIR** stoves heat rooms with air and fans. **HYDRO** stoves heat water and
may also have a room fan. **M1** and **M2** are stove generations. M2 here
includes newer models handled by the integration.

## Reading the support tables

Every feature page has an M1/M2 table for **Cloud** and **BLE** (Bluetooth).
✅ means implemented **when the model, equipment and reading conditions on that
page are met**, not guaranteed on every stove. ❌ means unavailable on that
connection and generation. M1 has no BLE hardware. Other exclusions and the
experimental status are explained in [BLE support and limits](configuration.md#ble-support-and-limits).
Use the grouped links below to find each feature's support table.

> [!NOTE]
> Images show the real Home Assistant dark-theme interface with **sample data**,
> not a connected stove. Names follow Home Assistant's language and preserve
> your custom names. Available controls can differ from the examples.

## General controls

### Climate

[Stove climate control](entities/climate/README.md) combines stove power, the
room-temperature target and supported presets in one entity.

### Other settings

| Feature | Home Assistant entity |
|---|---|
| [Manual power](entities/manual-power/README.md) | Dropdown for stove power, not fan speed |
| [Start / stop](entities/start-stop/README.md) | Switch for eco start / stop, not main power |
| [Timer](entities/timer/README.md) | Switch for the existing schedule, not a schedule editor |
| [Ignition delay](entities/ignition-delay/README.md) / [Shutdown delay](entities/start-stop-shutdown-delay/README.md) | Two standby-delay controls in whole seconds |
| Start / stop hysteresis: [negative](entities/start-stop-negative-hysteresis/README.md) / [positive](entities/start-stop-positive-hysteresis/README.md) | Two temperature-margin controls |
| Ambient hysteresis: [negative](entities/ambient-negative-hysteresis/README.md) / [positive](entities/ambient-positive-hysteresis/README.md) | Two temperature-margin controls |
| [Tones](entities/tones/README.md) | Sound-level dropdown |

## AIR controls

[Fan 1, Fan 2 and Fan 3](entities/fans/README.md) control the room-air fans your model
provides. Each installed fan is a separate fan entity. The allowed speed range and
presets can change with the stove's operating mode. Numbered speeds require usable
model limits. Off and presets are independent. See the fan guide's
[availability notes](entities/fans/README.md#availability) for startup and connection behavior.

## HYDRO controls

### Water temperatures

| Water being heated | Target control | Separate measured-temperature sensor |
|---|---|---|
| Water in the stove's heating system | [Heating water](entities/heating-water/README.md) | [Heating water temperature](entities/heating-water-temperature/README.md) |
| Stored domestic hot water | [Domestic hot water](entities/domestic-hot-water/README.md) | [Domestic hot water temperature](entities/domestic-hot-water-temperature/README.md) |
| Stored heating water in a buffer | [Buffer tank](entities/buffer-tank/README.md) | [Buffer tank temperature](entities/buffer-tank-temperature/README.md) |

> [!NOTE]
> Water targets share [stove power](entities/climate/README.md). There are
> **no independent tank on/off controls**. On/Off follows the stove, not heat
> delivery to a particular tank. Standby still shows On.

### HYDRO installation configuration

Check the [installation and probe table](configuration.md#hydro-installation-configuration)
to understand which water controls and measurements your equipment can offer.
Leave physical installation changes to your installer.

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
| Operating information | [Current state](entities/current-state/README.md), [Current mode](entities/current-mode/README.md), [Power level](entities/power-level/README.md) |
| Mechanical information | [Exhaust fan speed](entities/exhaust-fan-speed/README.md), [Auger screw speed](entities/auger-screw-speed/README.md) |
| Mechanical targets | [Exhaust fan speed target](entities/exhaust-fan-speed-target/README.md) (M1 requires Active disabled), [Auger screw speed target](entities/auger-screw-speed-target/README.md) |
| Combustion air diagnostics | [Combustion air](entities/combustion-air/README.md), [Combustion air target](entities/combustion-air-target/README.md) |
| Maintenance | [Next maintenance](entities/next-maintenance/README.md) |

### System information

[Board firmware](entities/motherboard-firmware/README.md),
[Active database](entities/active-database/README.md) and
[Panel firmware](entities/panel-firmware/README.md) are diagnostic sensors, not
update or configuration controls.

### Lifetime statistics

[Ignition count](entities/ignition-count/README.md),
[Total operating time](entities/total-operating-time/README.md) and
[Operating time at power 1 through 5](entities/operating-time-at-power/README.md)
are lifetime totals, not session timers.

#### Statistics refresh behavior

Cloud totals can remain visible while the stove is offline, as long as the last
statistics request succeeded and Cloud access has not failed. A statistics
failure makes them unavailable without interrupting live controls.
BLE totals instead need a fresh direct reading. Older Cloud totals are not
presented as current Bluetooth readings. Missing totals are **not zero**.

See [update schedules](configuration.md#polling-interval) for refresh times and
[statistics troubleshooting](troubleshooting.md#statistics-and-saved-readings) for
recovery.

### Consumption history

[Yesterday's consumption](entities/yesterdays-consumption/README.md) is a dated cloud
estimate, not a live meter or electricity measurement.

## Firmware updates

[Firmware updates](entities/firmware-updates/README.md) provides separate,
read-only **Board firmware** and **Panel firmware** update entities for supported
M2 Cloud stoves.

## Connectivity and alarms

| Entity | Purpose |
|---|---|
| [Integration to cloud connection](entities/cloud-connection-status/README.md) | Latest integration-to-Maestro-cloud update for this stove |
| [Stove to cloud connection](entities/device-connection-status/README.md) | Stove-to-cloud connection reported by Maestro |
| [Integration to stove BLE connection](entities/bluetooth-connection/README.md) | Actual Bluetooth link to the verified M2 stove through HA's adapter or proxy |
| [BLE status](entities/ble-status/README.md) | Bluetooth setup and connection progress, blocked attempts and retry waits |
| [Cloud status](entities/cloud-status/README.md) | Cloud connection health, pauses and retry waits |
| [Alarm](entities/alarm/README.md) | Current error indication |
| [Last alarm code](entities/last-alarm-code/README.md) | Historical alarm code with source-specific behavior |
| [Pellet level low](entities/pellet-level-low/README.md) | Hopper-probe warning |
| [Alarm reset](entities/alarm-reset/README.md) | Remote reset request, where permitted |

For pairing or connection choices, use
[Configuration](configuration.md#bluetooth-discovery-and-pairing-labs).
For retry waits or a connection that needs attention, see
[Bluetooth connection problems](troubleshooting.md#bluetooth-connection-problems).

## Stove clock

[Set system date & time](entities/set-system-date-time/README.md) is a synchronization
button. [Date & time](entities/date-time/README.md) is a separate editable clock entity,
disabled by default. Neither edits the stove's timer schedule.

## Why entities differ between stoves

Features depend on the model, current mode, installed equipment and actual
readings. A supported reading can appear on a later successful update without
reloading. Controls need valid adjustment limits or choices. Missing information
does not become a guessed control or a healthy reading.

An entity can be **absent**, **disabled**, **unknown**, or **unavailable**:

| What you see | Meaning |
|---|---|
| Absent | Not offered for this model, equipment or initial readings |
| Disabled | Exists, but Home Assistant is not loading it |
| Unknown | Has no usable reading yet |
| Unavailable | A required connection, update or installation condition is missing |

Number controls accept values within their current model limits. Whole-number
controls reject fractions rather than rounding. Decimal controls preserve them.
Dropdowns accept only their displayed choices, including in automations.

For help finding disabled entities, discovering a later reading or reporting
a missing feature, see [missing devices or entities](troubleshooting.md#devices-or-entities-are-missing).
For slow-changing values, see [updates and response time](configuration.md#updates-and-response-time).
