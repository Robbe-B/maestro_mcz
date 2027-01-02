# Combustion air target

[All entities](../../entities.md#measurements-and-status)

**Read-only diagnostic sensor · no confirmed unit · AIR and HYDRO**

**Combustion air target** shows the target from the MCZ app's
**Real-time data → Active** row. It is a reported value, not an adjustable
control. Compare it with [Combustion air](../combustion-air/README.md).

![Home Assistant dark-theme Combustion air target sensor with sample data](overview.png)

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

Active is the stove's automatic combustion regulation. On M1, the stove must
report Active as enabled. This target is reported instead
of a separate [Exhaust fan speed target](../exhaust-fan-speed-target/README.md).
If Active status is missing or disabled, no combustion target is inferred.

Values are shown as reported, without scaling or a physical unit. Ask your
installer to interpret unusual readings; this sensor does not diagnose faults.

BLE is experimental and physical compatibility remains unverified. See
[BLE support and limits](../../configuration.md#ble-support-and-limits).
