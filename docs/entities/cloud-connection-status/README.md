# Cloud connection status

[All entities](../../entities.md#connectivity-and-alarms)

**Read-only connection indicator · AIR and HYDRO**

**Cloud connection status** shows whether the integration considers its Maestro cloud
connection authenticated and usable. Home Assistant displays **Connected** or
**Disconnected**.

![Home Assistant dark-theme Cloud connection status entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Created for every discovered stove. It remains available during connection failures so
it can report Disconnected.

It does not prove the stove itself is online: also check
[Device connection status](../device-connection-status/README.md). This is the last
known assessment, not a continuous internet test. See
[connection troubleshooting](../../troubleshooting.md#entities-are-unavailable-or-values-stop-updating).
