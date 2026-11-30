# Next maintenance

[All entities](../../entities.md#measurements-and-status)

**Read-only diagnostic sensor · hours · AIR and HYDRO**

**Next maintenance** shows the stove-reported hours until servicing. It follows live
updates, not the hourly lifetime-statistics schedule.

![Home Assistant dark-theme Next maintenance entity with sample data](overview.png)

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

It cannot reset the service reminder. Follow the service intervals in your manual even
if this reading is missing.
