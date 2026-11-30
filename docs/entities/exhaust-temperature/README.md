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
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Appears when the stove supplies this reading during setup. If it first becomes available
later, reload the integration. Live connection loss makes the sensor unavailable.

Interpret the reading using your model's manual. This cloud reading is not an
independent safety monitor.
