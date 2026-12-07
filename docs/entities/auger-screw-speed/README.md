# Auger screw speed

[All entities](../../entities.md#measurements-and-status)

**Read-only diagnostic sensor · rpm · AIR and HYDRO**

**Auger screw speed** shows the reported speed of the screw that feeds pellets in
revolutions per minute. It does not let you directly command the pellet-feed motor.

![Home Assistant dark-theme Auger screw speed entity with sample data](overview.png)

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

The expected speed depends on the stove's operating phase. Use your manual or service
support to interpret unusual readings.

The [read-only BLE pilot](../../configuration.md#bluetooth-discovery-and-pairing-labs)
uses this same diagnostic sensor from its shared Live values batch. It reports
actual speed, not the requested speed or motor output. Hardware and firmware
compatibility still need testing; a failed Bluetooth update makes it unavailable.
