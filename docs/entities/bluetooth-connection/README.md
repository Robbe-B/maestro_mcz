# Integration to stove BLE connection

[All entities](../../entities.md#connectivity-and-alarms)

**Read-only connection indicator · AIR and HYDRO**

**Integration to stove BLE connection** shows whether the integration has an active Bluetooth
connection to this stove. It appears only after Bluetooth setup has confirmed
and saved the link for an M2 stove.

![Home Assistant dark-theme Integration to stove BLE connection entity, disconnected, with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

The screenshot shows an inactive connection. **Connected** means the integration
owns a live Bluetooth link.
Saving Bluetooth details, seeing a nearby stove or completing the setup check
does not mean it is connected.
Home Assistant's Bluetooth map shows received advertisements, not this live
connection state. Use its connection monitor to inspect active adapter or proxy
allocations; the integration does not pin the stove to a particular proxy.
It stays available when the cloud fails so you can still see this distinction.
Turning Labs off keeps this indicator and its saved pairing, but resets the
stove's connection preference to **Cloud only**.
For pairing and what turning Labs off changes, see
[Local Bluetooth connection in Labs](../../configuration.md#bluetooth-discovery-and-pairing-labs).

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ❌ | ❌ |
| M2 | ❌ | ✅ After confirmed Bluetooth setup |

A Connected indicator does not establish that every reading is supported or
fresh. Check the [feature guide](../../entities.md) for individual requirements
or [Bluetooth recovery](../../troubleshooting.md#bluetooth-pilot-and-recovery)
for an unexpected disconnection.

The [Integration to cloud connection](../cloud-connection-status/README.md)
and [Stove to cloud connection](../device-connection-status/README.md)
indicators describe the separate cloud links.
