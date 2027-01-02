# Auger screw speed

[All entities](../../entities.md#measurements-and-status)

**Read-only diagnostic sensor · rpm · AIR and HYDRO**

**Auger screw speed** shows the reported speed of the screw that feeds pellets in
revolutions per minute. It does not let you directly command the pellet-feed motor.

Compare it with [Auger screw speed target](../auger-screw-speed-target/README.md).

![Home Assistant dark-theme Auger screw speed entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ After verified pairing and with Labs enabled |

✅ Subject to the conditions below. M1 BLE is not supported.

Appears after a valid reading, including on a later update. Connection loss or
stale BLE data makes it unavailable.

The expected speed depends on the stove's operating phase. Use your manual or service
support to interpret unusual readings.

BLE reports actual speed, not the requested speed or motor output.
