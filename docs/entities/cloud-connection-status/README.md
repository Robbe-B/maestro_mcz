# Cloud connection status

[All entities](../../entities.md#connectivity-and-alarms)

**Cloud connection status** is a **read-only diagnostic binary sensor** for
the integration's connection to the Maestro cloud. On means the integration
considers that connection authenticated and usable.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

Created for every discovered AIR or HYDRO stove. It stays available during
connection failures so it can report Off. It does not establish that the stove
itself is online: check [Device connection status](../device-connection-status/README.md)
as well.

This is the last known connection assessment, not an independent continuous
internet test. See [connection troubleshooting](../../troubleshooting.md#entities-are-unavailable-or-values-stop-updating).
