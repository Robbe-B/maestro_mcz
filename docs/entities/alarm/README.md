# Alarm

[All entities](../../entities.md#connectivity-and-alarms)

**Alarm** is a **read-only diagnostic binary sensor** indicating the stove's
current reported error state. On means an error is reported; Off does not
certify safe operation.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models qualify when the error reading is provided.
Missing data is unknown; lost live connectivity makes it unavailable.
Use [Last alarm code](../last-alarm-code/README.md) and the stove's panel or manual
to understand the problem.

The integration is not a safety system or fault-diagnosis service.
A [low-pellet warning](../pellet-level-low/README.md) does not by itself mean Alarm is on.
