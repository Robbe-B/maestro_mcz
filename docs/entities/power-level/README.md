# Power level

[All entities](../../entities.md#measurements-and-status)

**Read-only sensor · no unit · AIR and HYDRO**

**Power level** shows the stove's reported operating power level, also displayed
as **Power activated** in the MCZ app's operating information.
It is a level, not watts, kilowatts or a percentage.

![Home Assistant dark-theme Power level sensor with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

Enabled by default after its first reading. Use Home Assistant history to compare
the level with [Current state](../current-state/README.md).
For example, a reported level of **3** appears as **3** without a unit.

[Manual power](../manual-power/README.md) is a separate dropdown for the requested
setting. Changing it does not imply an immediate change in this reading, and the
stove may regulate its operating level automatically.

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

Appears after a reported reading, including zero or on a later update.
Missing Cloud readings show as unknown. Connection loss, missing BLE readings
or stale BLE data makes it unavailable. Zero is shown only when reported,
not inferred from the stove being off.

BLE is experimental and physical behavior remains unverified.
See [BLE support and limits](../../configuration.md#ble-support-and-limits).
