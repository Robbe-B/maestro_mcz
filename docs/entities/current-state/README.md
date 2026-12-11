# Current state

[All entities](../../entities.md#measurements-and-status)

**Read-only status sensor · AIR and HYDRO**

**Current state** shows the stove's operating phase, such as startup, working, standby
or cooling down. It gives more detail than the climate control's Heat/Off choice.

![Home Assistant dark-theme Current state entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

> [!NOTE]
> Known labels follow Home Assistant's language. Unfamiliar Cloud text stays visible as
> reported; this is not itself a stove fault. The original text is also kept in the
> sensor's attributes.

For recognized alarm messages, the label includes the code and a short
description. See [known alarm meanings](../last-alarm-code/README.md#known-alarm-meanings)
and [alarm troubleshooting](../../troubleshooting.md#stove-reports-an-alarm).
**Last alarm code** is a separate historical reading, not the current fault status.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ Experimental, after verified pairing and with Labs enabled |

✅ Subject to the conditions below. M1 BLE is not supported.

Appears when the stove supplies this reading during setup. If it first becomes available
later, reload the integration. Live connection loss makes the sensor unavailable.

For a label that needs reporting, see
[untranslated states](../../troubleshooting.md#current-state-is-not-translated).

The [BLE pilot](../../configuration.md#bluetooth-discovery-and-pairing-labs)
reports Power on, Off, Standby, Working, On, Cold test and Feed screw loading.
During startup it shows Startup check, Cleaning, Loading phase, Startup phase 1 or 2,
Stabilization or Anti-condensation phase. Unrecognized startup detail keeps the
general Startup label. During shutdown it shows Shutting down, without changing
state for separate shutdown stages. Cooling down takes priority over an alarm label.
Otherwise recognized active alarms include their A-code.
Check the separate [Alarm](../alarm/README.md) warning even when this sensor shows
Cooling down. Unrecognized status or alarm codes make only this sensor unavailable.

### Current BLE limitations

BLE is available only for eligible M2 stoves. Shutdown uses the same Shutting down
state as Cloud. Full state-value parity remains unverified; other state values may
still differ after failover, which can affect automations relying on an exact state.

Hardware compatibility still needs testing. These observations enable no controls.
