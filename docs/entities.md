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
| Check installed and available firmware versions | [Firmware updates](entities/firmware-updates/README.md) |
| Check consumption, lifetime totals or the clock | [Statistics](#lifetime-statistics), [consumption](#consumption-history) or [clock](#stove-clock) |

**AIR** stoves heat rooms with air and fans. **HYDRO** stoves heat water and
may also have a room fan. **M1** and **M2** are stove generations; M2 here
includes newer models handled by the integration.

## Reading the support tables

Every feature page has an M1/M2 table for **Cloud** and **BLE** (Bluetooth).
✅ means implemented **when the model, equipment and reading conditions on
that page are met**, not guaranteed on every stove. ❌ means unavailable:
for Cloud, that generation is excluded; for BLE, support is **not implemented**,
not a statement about the stove's Bluetooth hardware.
BLE is opt-in; read the shared [BLE support and limits](configuration.md#ble-support-and-limits).
The supported M2 BLE features are listed below. BLE
supports the standalone [Ambient temperature](entities/ambient-temperature/README.md),
[Exhaust temperature](entities/exhaust-temperature/README.md) and
[Current mode](entities/current-mode/README.md) sensors, plus diagnostic
[Board temperature](entities/board-temperature/README.md),
[Auger screw speed](entities/auger-screw-speed/README.md) and
[Exhaust fan speed](entities/exhaust-fan-speed/README.md).
Eligible HYDRO [water temperatures](#water-temperatures) and
[Pump running](entities/pump-running/README.md) use the saved model and current
BLE observations, without needing earlier Cloud readings. Installation-dependent
features still need fresh equipment evidence; saved models alone are insufficient.
HYDRO BLE readings and target controls have not been verified on physical HYDRO
hardware.
It also supports the established M2
[Current state](entities/current-state/README.md) reading, plus the
[Alarm](entities/alarm/README.md) and optional
[Pellet level low](entities/pellet-level-low/README.md) warnings. The pellet warning
needs a model-supported, currently enabled hopper probe and fresh observations;
its BLE behavior remains physically unverified.
Current state covers the established M2 categories and operating phases,
including Standby and startup detail. Normal shutdown uses **Shutting down** on
both connections. Exact Cloud/BLE state-value equality across every model and
firmware transition remains unverified. Current mode is an
observation; use the climate entity for model-supported presets. The same pilot also reads the
[lifetime totals](#lifetime-statistics) and
[Next maintenance](entities/next-maintenance/README.md) countdown.
The [Last alarm code](entities/last-alarm-code/README.md) sensor shows the newest
recognized stored BLE alarm, refreshed on connection and hourly. Its exact
equivalence to Cloud's last-alarm text and physical compatibility remain
unverified.
It reads [Board firmware](entities/motherboard-firmware/README.md) and
[Active database](entities/active-database/README.md), plus
[Panel firmware](entities/panel-firmware/README.md), when connecting and hourly.
The existing [Start / stop](entities/start-stop/README.md) eco-function and
[Timer](entities/timer/README.md) saved-schedule switches also work on supported
M2 models, along with the existing [Manual power](entities/manual-power/README.md)
dropdown and its model-declared levels. Model-supported [AIR fans](#air-controls)
and the [HYDRO room fan](#room-fan) use their existing speed and preset controls.
Silent applies to all room fans; changing a fan back to Auto, a numbered speed or
Off clears Silent globally. The existing [climate entity](entities/climate/README.md)
also supports Heat/Off, room temperature, the model-selected room target and presets.
The existing [Tones](entities/tones/README.md) dropdown and the
[ambient](entities/ambient-negative-hysteresis/README.md) and
[eco start / stop](entities/start-stop-negative-hysteresis/README.md) hysteresis
controls also work where the model provides their choices or limits.
The [ignition](entities/ignition-delay/README.md) and
[shutdown](entities/start-stop-shutdown-delay/README.md) standby-delay controls
retain their whole-second settings and model limits over BLE.
Eligible [HYDRO temperature margins](#water-temperature-margins) and
[pump-on minimum temperature](entities/pump-minimum-temperature/README.md) also
work. The [water targets](#water-temperatures) support adjustment with current
installation evidence and valid model limits; heating water also requires the
stove's current maximum. The existing [clock controls](#stove-clock) also work with
complete model-supported clock settings. Schedule editing remains Cloud-only.
The [Alarm reset](entities/alarm-reset/README.md) button sends an explicit
model-supported reset request over BLE; acknowledgment does not confirm fault
clearance. Physical reset outcomes and timing remain unverified.
Other stove readings, controls and consumption history are unavailable
while BLE is active; Cloud requests for that stove pause.

Model-specific choices, limits and required equipment are explained on each
page. An app feature does not guarantee a corresponding Home Assistant entity.
Controls with missing adjustment limits or choices are left out rather than
given guessed settings. See [missing-control help](troubleshooting.md#devices-or-entities-are-missing).
Number controls accept only values within their current model limits. Whole-number
controls reject fractions rather than rounding; decimal controls keep fractional
values. Dropdowns accept only their displayed choices, including in automations.

> [!NOTE]
> Images show the real Home Assistant dark-theme interface with **sample data**,
> not a connected stove. Names follow Home Assistant's language and preserve
> your custom names; available controls can differ from the examples.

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
| [Ignition delay](entities/ignition-delay/README.md) / [Shutdown delay](entities/start-stop-shutdown-delay/README.md) | Two standby-delay controls in whole seconds |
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

> [!NOTE]
> Water targets share [stove power](entities/climate/README.md). There are
> **no independent tank on/off controls**. On/Off follows the stove, not heat
> delivery to a particular tank; standby still shows On.

### HYDRO installation configuration

A tank thermostat can support a target without supplying a measured temperature.
BLE water-target controls can appear after a BLE-only restart using a saved model
and the stove's freshly reported installation configuration. Saved metadata alone
does not confirm installed equipment.
For the configuration table and missing-entity help, see
[HYDRO controls and probes](troubleshooting.md#hydro-water-controls-and-probes).
Leave physical installation changes to your installer.

### Water-temperature margins

Negative and positive hysteresis are the temperature margins below and above
a target. They are separate number entities, not extra water heaters.
Use your stove manual or installer to decide appropriate values.
These controls also support M2 BLE with the same model limits and
0.1-degree steps. Their installation requirements still apply; saved model
metadata alone does not confirm the connected equipment.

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

[Board firmware](entities/motherboard-firmware/README.md),
[Active database](entities/active-database/README.md) and
[Panel firmware](entities/panel-firmware/README.md) are diagnostic sensors, not
update or configuration controls.

M2 BLE refreshes all three when connecting and hourly while connected.

### Lifetime statistics

[Ignition count](entities/ignition-count/README.md),
[Total operating time](entities/total-operating-time/README.md) and
[Operating time at power 1 through 5](entities/operating-time-at-power/README.md)
are lifetime totals, not session timers. Cloud refreshes them hourly.
M2 BLE reads these same totals during Bluetooth updates.

#### Statistics refresh behavior

Cloud totals can remain visible with the stove offline, but need a usable
cloud update. Bluetooth totals require a fresh direct reading.
See [statistics and saved readings](troubleshooting.md#statistics-and-saved-readings)
for refresh timing, missing values and recovery.

### Consumption history

[Yesterday's consumption](entities/yesterdays-consumption/README.md) is a dated cloud
estimate, not a live meter or electricity measurement.

## Firmware updates

[Firmware updates](entities/firmware-updates/README.md) provides separate,
read-only **Board firmware** and **Panel firmware** update entities for supported
M2 Cloud stoves. Checks run daily, and Home Assistant offers no installation action.

## Connectivity and alarms

| Entity | Purpose |
|---|---|
| [Integration to cloud connection](entities/cloud-connection-status/README.md) | Latest integration-to-Maestro-cloud update for this stove |
| [Stove to cloud connection](entities/device-connection-status/README.md) | Stove-to-cloud connection reported by Maestro |
| [Integration to stove BLE connection](entities/bluetooth-connection/README.md) | Actual direct Bluetooth link for the verified M2 pilot |
| [Alarm](entities/alarm/README.md) | Current error indication |
| [Last alarm code](entities/last-alarm-code/README.md) | Historical alarm code; source-specific behavior |
| [Pellet level low](entities/pellet-level-low/README.md) | Hopper-probe warning |
| [Alarm reset](entities/alarm-reset/README.md) | Remote reset request, where permitted |

Bluetooth pairing and failover are an opt-in
[Labs feature](configuration.md#bluetooth-discovery-and-pairing-labs).
Cloud only is the default. A saved mode does not prove a connection; see
[mode and connection diagnostics](configuration.md#connectivity-and-limitations).

## Stove clock

[Set system date & time](entities/set-system-date-time/README.md) is a synchronization
button. [Date & time](entities/date-time/README.md) is a separate editable clock entity,
disabled by default. Neither edits the stove's timer schedule.
Both support M2 BLE when the model provides complete clock settings,
using Home Assistant's timezone. Synchronization happens only on request.

## Why entities differ between stoves

An entity can be **absent**, **disabled**, **unknown**, or **unavailable**:

| What you see | Meaning |
|---|---|
| Absent | Not offered for this model, equipment or initial readings |
| Disabled | Exists, but Home Assistant is not loading it |
| Unknown | Has no usable reading yet |
| Unavailable | A required connection, update or installation condition is missing |

For help finding disabled entities, discovering a later reading or reporting
a missing feature, see [missing devices or entities](troubleshooting.md#devices-or-entities-are-missing).
For slow-changing values, see [updates and response time](configuration.md#updates-and-response-time).
