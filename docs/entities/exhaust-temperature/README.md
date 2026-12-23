# Exhaust temperature

[All entities](../../entities.md#measurements-and-status)

**Read-only diagnostic temperature sensor · AIR and HYDRO**

**Exhaust temperature** shows the flue-gas temperature reported by the stove. Use it for
observation and history. It is not an adjustable heating target.

![Home Assistant dark-theme Exhaust temperature entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ After verified pairing and with Labs enabled |

✅ Subject to the conditions below. M1 BLE is not supported.

Appears after a valid reading, including on a later update. Connection loss or
stale BLE data makes it unavailable. See [shared reading availability](../../entities.md#why-entities-differ-between-stoves).

Interpret the reading using your model's manual. It is not an independent safety monitor.
