# Board temperature

[All entities](../../entities.md#measurements-and-status)

**Read-only diagnostic temperature sensor · AIR and HYDRO**

**Board temperature** shows the temperature of the stove's electronics board. Use it for
observation and history; it is not an adjustable heating target.

![Home Assistant dark-theme Board temperature entity with sample data](overview.png)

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
uses this same diagnostic sensor from its shared Live values batch. Hardware and
firmware compatibility still need testing. A failed Bluetooth update makes the
live reading unavailable; retained diagnostics are not current measurements.

Interpret the reading using your model's manual. It is not an independent safety monitor.
