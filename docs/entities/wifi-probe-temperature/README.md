# Wi-Fi probe temperature

[All entities](../../entities.md#measurements-and-status)

**Read-only optional temperature sensor**

**Wi-Fi probe temperature** shows the Wi-Fi probe reading supplied by the Maestro
cloud. It does not pair a probe or select which temperature controls the stove.

![Home Assistant dark-theme Wi-Fi probe temperature entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

> [!NOTE]
> The integration receives this reading through the Maestro cloud, not directly from the
> probe or over BLE.

## Availability

Requires a configured Wi-Fi probe and an actual reading supplied by the cloud.
The Wi-Fi accessory is documented for M1. An equivalent M2 reading is unverified.
A Bluetooth remote with a thermostat does not establish support for this separate
reading.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | Unverified | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Appears after the cloud supplies a supported reading, including on a later update.
Live connection loss makes the sensor unavailable. This sensor is distinct from
[Ambient temperature](../ambient-temperature/README.md). One reading is not used
as a substitute for the other.
