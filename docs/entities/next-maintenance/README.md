# Next maintenance

[All entities](../../entities.md#measurements-and-status)

**Next maintenance** is a **read-only diagnostic sensor** showing the
stove-reported hours until servicing. It follows live updates, not the
hourly lifetime-statistics schedule.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models need to supply this reading during setup.
The sensor cannot reset a maintenance reminder or replace the service
intervals in your manual. A missing reading is not a promise that maintenance
is unnecessary.
