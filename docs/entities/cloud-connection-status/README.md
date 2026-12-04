# Integration to cloud connection

[All entities](../../entities.md#connectivity-and-alarms)

**Read-only connection indicator · AIR and HYDRO**

**Integration to cloud connection** shows whether this integration's latest update
for this stove could use the Maestro cloud with your account. Home Assistant
displays **Connected** or **Disconnected**.

![Home Assistant dark-theme Integration to cloud connection entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ This Cloud indicator is not supplied by BLE.

Created for every discovered stove. It remains available during connection failures so
it can report Disconnected.

It does not prove the stove itself is online: also check
[Stove to cloud connection](../device-connection-status/README.md). This is the last
known assessment, not a continuous internet test. See
[connection troubleshooting](../../troubleshooting.md#entities-are-unavailable-or-values-stop-updating).

It does not describe the
[Integration to stove BLE connection](../bluetooth-connection/README.md).
The pilot pauses this stove's Cloud requests while BLE is active, so this
indicator cannot establish fresh stove data during that period.
A saved connection mode is a preference, not the current connection state.
