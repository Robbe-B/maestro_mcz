# Exhaust fan speed

[All entities](../../entities.md#measurements-and-status)

**Read-only diagnostic sensor · rpm · AIR and HYDRO**

**Exhaust fan speed** shows the reported speed of the flue-gas fan in revolutions per
minute. This is not one of the adjustable [room-air fans](../fans/README.md).

![Home Assistant dark-theme Exhaust fan speed entity with sample data](overview.png)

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

The expected speed depends on the stove's operating phase. Use your manual or service
support to interpret unusual readings.
