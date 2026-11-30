# Ignition count

[All entities](../../entities.md#lifetime-statistics)

**Ignition count** is a **read-only diagnostic sensor** showing the stove's
lifetime ignition total. It is not the number of ignitions since Home Assistant
started.

![Home Assistant dark-theme Ignition count diagnostic showing a sample lifetime total of 120](overview.png)

*Home Assistant dark-theme example with sample data, not a real stove total.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models qualify once the cloud returns this total, including
a genuine zero. The sensor can appear after a later successful update.
Totals refresh at startup and hourly, independently of live controls.

Saved totals can remain available while the stove is offline, but not during
a detected cloud-connection or statistics-request failure. Missing totals
are not zero. See [statistics refresh behavior](../../entities.md#statistics-refresh-behavior)
for polling and recovery.
