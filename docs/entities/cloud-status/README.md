# Cloud status

[All entities](../../entities.md#connectivity-and-alarms)

**Read-only diagnostic sensor · AIR and HYDRO**

**Cloud status** explains whether the Cloud connection is connected, paused,
waiting to retry or needs attention. It is separate from the existing on/off
Cloud connection indicators.

![Home Assistant dark-theme Cloud status sensor with neutral sample data](overview.png)

*Home Assistant default dark-theme example with sample data.*

When Bluetooth owns the stove, for example, this sensor shows **Paused**.
It does not poll Cloud alongside Bluetooth. During a Cloud outage, it stays
readable even when ordinary Cloud readings are unavailable.

| Status | Meaning |
|---|---|
| Inactive | The Cloud connection is not running |
| Connected | The integration update and reported stove-to-Cloud link succeeded |
| Disconnected | The integration update failed or Maestro reports the stove disconnected |
| Waiting to retry | Cloud requested a wait before the next request |
| Sign-in required | Cloud authentication needs attention |
| Paused | The selected connection mode is not currently using Cloud |
| Checking recovery | The integration is checking whether Cloud can resume |
| Needs attention | Uncertain Bluetooth cleanup prevents Cloud from resuming safely |

Open the entity for details. When disconnected, its reason distinguishes an
unavailable integration update from a stove reported disconnected from Maestro
Cloud. When known, a retry wait is shown in seconds as a snapshot at the last
update, **not a live countdown or a promised connection time**.
A normal Cloud poll does not invent a Connecting state.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ With a configured Cloud account | ❌ |
| M2 | ✅ With a configured Cloud account | ❌ |

This diagnostic does not change feature availability or retry policy.
[BLE status](../ble-status/README.md) uses the same vocabulary for its own
connection evidence. See [connection troubleshooting](../../troubleshooting.md)
for recovery steps.
