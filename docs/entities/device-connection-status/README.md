# Device connection status

[All entities](../../entities.md#connectivity-and-alarms)

**Device connection status** is a **read-only diagnostic binary sensor** for
the stove's connection to the Maestro cloud, as reported by the cloud.
It is not a direct local-network or Bluetooth connection test.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

Created for every discovered AIR or HYDRO stove. While the integration can
reach the cloud, Off indicates a disconnected stove. If the cloud connection
or account update fails, this entity becomes unavailable rather than proving
the stove is offline.

Compare it with [Cloud connection status](../cloud-connection-status/README.md).
Both are last-reported assessments and may lag real connection changes.
See [connection troubleshooting](../../troubleshooting.md#entities-are-unavailable-or-values-stop-updating).
