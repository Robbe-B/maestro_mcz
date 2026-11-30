# Ambient temperature

[All entities](../../entities.md#measurements-and-status)

**Read-only temperature sensor · AIR and HYDRO**

**Ambient temperature** shows the room temperature reported by the stove. Change the
room target through [Stove climate control](../climate/README.md), when offered.

![Home Assistant dark-theme Ambient temperature entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

> [!NOTE]
> A room-temperature reading does not guarantee an adjustable room target. On HYDRO
> models, the installation determines how room temperature affects heat demand.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Appears when the stove supplies this reading during setup. If it first becomes available
later, reload the integration. Live connection loss makes the sensor unavailable.
