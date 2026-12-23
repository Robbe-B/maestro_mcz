# Last alarm code

[All entities](../../entities.md#connectivity-and-alarms)

**Read-only diagnostic sensor · AIR and HYDRO**

**Last alarm code** shows the last code reported by the stove. A historical code does
not necessarily mean the alarm is active now.

![Home Assistant dark-theme Last alarm code entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Reading the code

On Cloud, this sensor keeps the reported text unchanged. On BLE, it shows the
newest stored alarm by insertion order, not the event with the greatest clock
time. Recognized codes appear as **A01**, **A02** and so on, including **A100**,
without translated descriptions. **A100** has no verified meaning in the table
below; use your model's manual. Exact equivalence to Cloud's last-alarm text
remains unverified; the value can differ after failover.

[Current state](../current-state/README.md) translates recognized
alarm messages into Home Assistant's language. Compare
[Alarm](../alarm/README.md), Current state and the stove's panel to check whether
a fault is active now.

If the stove reports **A02**, use the A02 row below. Do not assume that a bare
number or another format corresponds to an A-code; record the exact value and
consult your model's manual.

## Known alarm meanings

These are the meanings of the alarm labels recognized by **Current state**.
They describe reported conditions, not confirmed causes or repair instructions.

| Code | Alarm | What it means |
|---|---|---|
| A01 | Ignition alarm | The stove did not establish a flame during startup. |
| A02 | Flame alarm | The fire went out unexpectedly during operation. |
| A03 | Pellet safety alarm | The pellet-hopper temperature exceeded its safety limit, triggering overheating protection. |
| A04 | Flue-gas temperature alarm | The exhaust-gas temperature exceeded the permitted safety limit. |
| A05 | Obstruction alarm | The stove reports inadequate exhaust draught or combustion airflow; the code alone does not identify a blockage. |
| A07 | Water temperature alarm | The stove reports a water-temperature problem; the precise trigger for this code has not been verified. |
| A08 | Flue-gas fan alarm | The exhaust fan is reported to be operating incorrectly; this does not establish why. |
| A09 | Thermocouple alarm | The flue-gas temperature sensor is not providing a valid exhaust-temperature measurement. |
| A11 | Auger alarm | The motor driving the pellet-feed screw is reported to be operating incorrectly. |
| A12 | Gear motor sensor alarm | The feedback sensor monitoring the pellet-feed motor is reported faulty. |
| A13 | Circuit board temperature alarm | The electronic control board has reached an excessive temperature. |
| A14 | Active sensor alarm | The stove reports a fault in its Active combustion-air sensor, not the room-temperature sensor. |
| A17 | Auger lock alarm | The pellet-feed screw is reported blocked; the code does not identify the obstruction. See the model exception below. |
| A18 | Water safety thermostat alarm | A water-circuit safety input has triggered; the thermostat or pressure condition is model-specific. |
| A19 | Water sensor alarm | The water-temperature probe is reported faulty, rather than a confirmed high-water-temperature reading. |
| A20 | Auxiliary sensor alarm | The additional probe connected to the heating installation is reported faulty; its role depends on the installation. |
| A21 | Safety alarm | A safety input has triggered, such as a door, pellet-lid or air-pressure check; applicable inputs depend on the model. |
| A22 | Room sensor alarm | The sensor measuring room temperature is reported faulty. |
| A23 | Brazier closure alarm | The stove has not confirmed that the brazier is closed. |
| A24 | Pump fault | The circulation pump is reported blocked or not operating correctly. |
| A99 | Power supply alarm | The stove reports a power-supply problem; the precise trigger for this code has not been verified. |

> [!NOTE]
> Codes are **model-dependent**. Some HYDRO manuals use **A17** for excessive
> water temperature rather than auger blockage. This table is not exhaustive
> for every stove; use your own model's manual for the exact meaning, including
> unknown codes and the precise triggers of **A07** and **A99**.

For next steps, see [stove alarm troubleshooting](../../troubleshooting.md#stove-reports-an-alarm).
A known description does not mean that an alarm can be safely reset remotely.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ After verified pairing and with Labs enabled |

✅ Subject to the conditions below. M1 BLE is not supported.

BLE refreshes this historical reading on connection and hourly, independently of
live polling. Empty history, unknown codes, missing record data or a history
change during capture leave it unavailable, not **A00**. A current alarm clearing
or an acknowledged reset does not clear this reading; only a later history
capture updates it. Physical compatibility remains unverified.

Appears when the stove first supplies this reading, including a later BLE history
capture. Connection loss makes the sensor unavailable.
