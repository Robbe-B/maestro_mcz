# BLE status

[All entities](../../entities.md#connectivity-and-alarms)

**Read-only diagnostic sensor · M2 AIR and HYDRO**

**BLE status** explains whether the Bluetooth connection is waiting, connecting,
connected or needs attention. It appears after confirmed Bluetooth pairing and
is separate from the on/off **Integration to stove BLE connection** indicator.

![Home Assistant dark-theme BLE status sensor with neutral sample data](overview.png)

*Home Assistant default dark-theme example with sample data.*

After selecting **BLE only**, for example, this sensor can show **Connecting and
acquiring readings**. Ordinary readings may be unavailable during the handover.
**Connected** means identity verification and the complete initial acquisition
succeeded, not that every feature is supported.

**Connecting** includes a two-second settling pause, notification setup and
confirming the Bluetooth connection's communication capacity before identity
verification and the initial readings. A connection that cannot carry a complete
request is not reported as connected.

| Status | Meaning |
|---|---|
| Inactive | Bluetooth is not currently selected or running |
| Waiting to start | An attempt is queued behind owned work |
| Connecting and acquiring readings | The initial connection and readings are in progress |
| Connected | The verified connection and initial readings succeeded |
| Waiting to retry | A failed attempt is waiting for its next automatic retry |
| Needs attention | Automatic attempts are blocked, including uncertain cleanup |
| Connection unavailable | Bluetooth is not currently permitted or eligible |
| Checking recovery | The integration is checking whether Cloud can resume |

Open the entity for its transition reason and, when known, failure category,
failure stage and retry wait in seconds. The wait is a snapshot at the last
update, **not a live countdown or a promised connection time**.
An invalid Bluetooth reply closes the connection and normally leads to
**Waiting to retry**, not a permanent pairing failure.
This diagnostic stays readable during outages without making other entities
available or changing retry policy.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ❌ | ❌ No BLE hardware |
| M2 | ❌ | ✅ After confirmed Bluetooth setup |

Bluetooth remains experimental. For the other connection, see
[Cloud status](../cloud-status/README.md). For recovery steps and retry limits,
see [Bluetooth connection problems](../../troubleshooting.md#bluetooth-pilot-and-recovery).
