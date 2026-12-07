# Exhaust temperature

[All entities](../../entities.md#measurements-and-status)

**Read-only diagnostic temperature sensor · AIR and HYDRO**

**Exhaust temperature** shows the flue-gas temperature reported by the stove. Use it for
observation and history; it is not an adjustable heating target.

![Home Assistant dark-theme Exhaust temperature entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ Experimental, after verified pairing and with Labs enabled |

✅ Subject to the conditions below. M1 BLE is not supported.

Appears when the stove supplies this reading during setup. If it first becomes available
later, reload the integration. Live connection loss makes the sensor unavailable.

The [read-only BLE pilot](../../configuration.md#bluetooth-discovery-and-pairing-labs)
uses this same sensor. Hardware and firmware compatibility still need testing.
Bluetooth collects two shared batches, **Live values** and **Status**; this sensor
uses Live values without making a separate sensor request.
If any part of a Bluetooth update fails, its live readings become unavailable;
previous readings may remain in diagnostics, not as current sensor values.

Interpret the reading using your model's manual. It is not an independent safety monitor.
