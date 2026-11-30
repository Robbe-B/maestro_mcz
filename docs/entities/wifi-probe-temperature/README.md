# Wi-Fi probe temperature

[All entities](../../entities.md#measurements-and-status)

**Read-only temperature sensor · AIR and HYDRO with a wireless probe**

**Wi-Fi probe temperature** shows the wireless probe reading supplied by the stove. It
does not pair a probe or select which temperature controls the stove.

![Home Assistant dark-theme Wi-Fi probe temperature entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

> [!NOTE]
> The integration receives this reading through the Maestro cloud, not directly from the
> probe or over BLE.

## Availability

**Stoves:** AIR and HYDRO with a wireless probe.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Appears when the stove supplies this reading during setup. If it first becomes available
later, reload the integration. Live connection loss makes the sensor unavailable. Not
every model has a wireless probe.
