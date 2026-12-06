# Integration to stove BLE connection

[All entities](../../entities.md#connectivity-and-alarms)

**Read-only connection indicator · AIR and HYDRO**

**Integration to stove BLE connection** shows whether the integration has an active Bluetooth
connection to this stove. It appears only after Bluetooth setup has confirmed
and saved the link for an M2 stove.

![Home Assistant dark-theme Integration to stove BLE connection entity, disconnected, with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

The screenshot shows an inactive connection. **Connected** means the integration
owns a live Bluetooth link for the experimental read-only pilot.
Saving Bluetooth details, seeing a nearby stove or completing the setup check
does not mean it is connected.
It stays available when the cloud fails so you can still see this distinction.
Start pairing through [Bluetooth discovery and pairing in Labs](../../configuration.md#bluetooth-discovery-and-pairing-labs).
Turning Labs off keeps this indicator and its saved setup details.
It disconnects BLE; modes allowing Cloud can return after safe cleanup, while
BLE only remains unavailable without Cloud fallback.

| Generation | Connection indicator | BLE pilot |
|---|---|---|
| M1 | ❌ | ❌ |
| M2 | ✅ After confirmed Bluetooth setup | ✅ Ambient temperature, Current mode, limited Current state and Alarm, with Labs enabled |

Only the standalone [Ambient temperature](../ambient-temperature/README.md)
and [Current mode](../current-mode/README.md) sensors, a limited
[Current state](../current-state/README.md) reading, plus the
[Alarm](../alarm/README.md) warning, work while BLE is active.
Current mode is an observation, not preset or control support. Other stove readings and all commands are
unavailable; Cloud updates, history and statistics pause, and the official app
loses remote status and control. A Connected indicator does not establish that
every reading is supported or fresh. Hardware compatibility is unverified.
See [connection modes and recovery checks](../../configuration.md#pilot-timing-and-recovery).

The [Integration to cloud connection](../cloud-connection-status/README.md)
and [Stove to cloud connection](../device-connection-status/README.md)
indicators describe the separate cloud links.
