# Next maintenance

[All entities](../../entities.md#measurements-and-status)

**Read-only diagnostic sensor · hours · AIR and HYDRO**

**Next maintenance** shows the stove-reported hours until servicing. It follows live
updates, not the hourly lifetime-statistics schedule.
Negative hours mean servicing is overdue; this is not a lifetime operating total.

![Home Assistant dark-theme Next maintenance entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ Experimental, after verified pairing |

✅ Subject to the conditions below. M1 remains Cloud-only.

Appears when the stove supplies a usable reading. Live connection loss makes the
sensor unavailable.

With the [M2 BLE pilot](../../configuration.md#bluetooth-discovery-and-pairing-labs),
the same sensor reports whole remaining hours, including negative overdue hours.
Partial hours are discarded. Stale readings become unavailable; hardware
compatibility remains experimental.

It cannot reset the service reminder. Follow the service intervals in your manual even
if this reading is missing.
