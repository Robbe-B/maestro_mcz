# Pellet level low

[All entities](../../entities.md#connectivity-and-alarms)

**Read-only hopper warning · AIR and HYDRO with a level probe**

**Pellet level low** reports the hopper probe's reserve warning. **Problem** means low
pellets; **OK** means the probe reports enough pellets. It is not a weight or percentage
measurement.

![Home Assistant dark-theme Pellet level low entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Availability

**Stoves:** AIR and HYDRO with a level probe.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Appears only when the model offers a level-probe setting, the probe is reported enabled
and a reading is supplied. A model's ability to accept the accessory is not enough.

Disabled, missing or unclear probe readings show unknown, not low pellets. Connection
loss makes the sensor unavailable. This warning alone does not mean
[Alarm](../alarm/README.md) is active.
