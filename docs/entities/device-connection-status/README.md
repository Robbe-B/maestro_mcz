# Device connection status

[All entities](../../entities.md#connectivity-and-alarms)

**Read-only connection indicator · AIR and HYDRO**

**Device connection status** shows the stove-to-cloud connection reported by Maestro. It
is not a direct local-network or Bluetooth test.

![Home Assistant dark-theme Device connection status entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

> [!NOTE]
> **Unavailable** does not prove the stove is offline. Compare with
> [Cloud connection status](../cloud-connection-status/README.md); both reflect the
> latest reported assessment and can lag actual changes.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Created for every discovered stove. While the integration can reach the cloud,
Disconnected means the stove is reported offline. If the cloud connection or account
update fails, this indicator becomes unavailable.

See
[connection troubleshooting](../../troubleshooting.md#entities-are-unavailable-or-values-stop-updating).
