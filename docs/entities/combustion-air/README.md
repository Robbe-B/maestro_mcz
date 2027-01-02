# Combustion air

[All entities](../../entities.md#measurements-and-status)

**Read-only diagnostic sensor · no confirmed unit · AIR and HYDRO**

**Combustion air** shows the actual combustion-air reading from the MCZ app's
**Real-time data → Active** row. Compare it with
[Combustion air target](../combustion-air-target/README.md).

![Home Assistant dark-theme Combustion air sensor with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

Enabled by default after its first reading. Use Home Assistant history to
compare readings during ignition or other operating phases.

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

Appears after a reported reading, including zero or on a later update.
Missing Cloud readings show as unknown. Connection loss, missing BLE readings
or stale BLE data makes it unavailable.

Values are shown as reported, without scaling or a physical unit. Ask your
installer to interpret unusual readings; this sensor does not diagnose faults.

BLE is experimental and physical compatibility remains unverified. See
[BLE support and limits](../../configuration.md#ble-support-and-limits).
