# Auger screw speed target

[All entities](../../entities.md#measurements-and-status)

**Read-only diagnostic sensor · rpm · AIR and HYDRO**

**Auger screw speed target** shows the requested speed of the screw that feeds
pellets in revolutions per minute. Compare it with [Auger screw speed](../auger-screw-speed/README.md).
It is a reported value, not an adjustable control.

![Home Assistant dark-theme Auger screw speed target sensor with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

Enabled by default after its first reading. Use Home Assistant history to compare
the target and actual speed during ignition or other operating phases.

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

Appears after a reported reading, including zero or on a later update.
Missing Cloud readings show as unknown. Connection loss, missing BLE readings
or stale BLE data makes it unavailable.

The expected speed depends on the stove's operating phase. Use your manual or
installer to interpret unusual readings.

BLE is experimental. See [BLE support and limits](../../configuration.md#ble-support-and-limits).
