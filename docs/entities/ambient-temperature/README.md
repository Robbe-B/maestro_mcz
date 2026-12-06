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
| M2 | ✅ | ✅ Experimental, after verified pairing and with Labs enabled |

✅ Subject to the conditions below. M1 BLE is not supported.

Appears when the stove supplies this reading during setup. If it first becomes available
later, reload the integration. Live connection loss makes the sensor unavailable.

The [read-only BLE pilot](../../configuration.md#bluetooth-discovery-and-pairing-labs)
can update this standalone sensor on a verified M2 stove. The reading's decoding
is established, but physical stove and adapter compatibility still need testing.
It does not establish a thermostat source or enable the climate control.
[Current mode](../current-mode/README.md), limited [Current state](../current-state/README.md)
and [Alarm](../alarm/README.md) are
also read-only BLE observations.
Other stove readings and all commands are unavailable while BLE is active.
The screenshot remains an example of this same sensor, not proof of a BLE connection.
