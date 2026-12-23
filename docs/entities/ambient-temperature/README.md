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

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ After verified pairing and with Labs enabled |

✅ Subject to the conditions below. M1 BLE is not supported.

Appears after a valid reading, including on a later update. Connection loss or a
stale BLE reading makes it unavailable. See [shared reading availability](../../entities.md#why-entities-differ-between-stoves).

On BLE this is the installation's ambient reading, not a way to select a
thermostat probe or enable climate controls.
