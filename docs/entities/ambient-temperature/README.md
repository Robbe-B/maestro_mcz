# Ambient temperature

[All entities](../../entities.md#measurements-and-status)

**Ambient temperature** is a **read-only temperature sensor** for the room
temperature reported by the stove. It is not a target or a water measurement.
Change the room target through the [climate control](../climate/README.md), where supported.

![Home Assistant dark-theme Ambient temperature sensor showing a sample 21 degrees Celsius](overview.png)

*Home Assistant dark-theme example with sample data, not a live reading.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models are eligible when a room-temperature reading is supplied
during setup. A reading here does not guarantee that the model provides an
adjustable room target. On HYDRO, the installation determines how room
temperature affects heat demand.
