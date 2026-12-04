# Stove to cloud connection

[All entities](../../entities.md#connectivity-and-alarms)

**Read-only connection indicator · AIR and HYDRO**

**Stove to cloud connection** shows the stove-to-cloud connection reported by Maestro. It
is not a direct local-network or Bluetooth test.

![Home Assistant dark-theme Stove to cloud connection entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

> [!NOTE]
> **Unavailable** does not prove the stove is offline. Compare with
> [Integration to cloud connection](../cloud-connection-status/README.md); both reflect the
> latest reported assessment and can lag actual changes.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ This Cloud report is not supplied by BLE.

Created for every discovered stove. While the integration can reach the cloud,
Disconnected means the stove is reported offline. If the cloud connection or account
update fails, this indicator becomes unavailable.
While the BLE pilot is active, Cloud uploads and requests for this stove pause.
Do not treat an older Cloud assessment as a current direct connection check.

For the direct Home Assistant-to-stove link, see
[Integration to stove BLE connection](../bluetooth-connection/README.md).

See
[connection troubleshooting](../../troubleshooting.md#entities-are-unavailable-or-values-stop-updating).
