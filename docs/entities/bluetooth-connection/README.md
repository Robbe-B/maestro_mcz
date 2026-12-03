# Integration to stove BLE connection

[All entities](../../entities.md#connectivity-and-alarms)

**Read-only connection indicator · AIR and HYDRO**

**Integration to stove BLE connection** shows whether the integration has an active Bluetooth
connection to this stove. It appears only after Bluetooth setup has confirmed
and saved the link for an M2 stove.

![Home Assistant dark-theme Integration to stove BLE connection entity, disconnected, with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

The current integration does not keep a Bluetooth connection open, so this
indicator shows **Disconnected**. Saving Bluetooth details, seeing a nearby
stove or completing the setup check does not mean it is connected.
It stays available when the cloud fails so you can still see this distinction.
Start pairing through [Bluetooth discovery and pairing in Labs](../../configuration.md#bluetooth-discovery-and-pairing-labs).
Turning Labs off keeps this indicator and its saved setup details.

| Generation | Connection indicator | Live BLE readings and controls |
|---|---|---|
| M1 | ❌ | ❌ |
| M2 | ✅ After confirmed Bluetooth setup | ❌ |

Live BLE readings, controls and automatic failover are not implemented.
The [Integration to cloud connection](../cloud-connection-status/README.md)
and [Stove to cloud connection](../device-connection-status/README.md)
indicators describe the separate cloud links.
