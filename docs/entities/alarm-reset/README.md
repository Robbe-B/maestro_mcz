# Alarm reset

[All entities](../../entities.md#connectivity-and-alarms)

**Button · AIR and HYDRO**

**Alarm reset** requests a remote reset of a stove alarm.

![Home Assistant dark-theme Alarm reset entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Press the button only after resolving the cause and following your stove manual's reset
procedure. Check [Alarm](../alarm/README.md) and
[Current state](../current-state/README.md) first: **Last alarm code** can refer
to an earlier fault.

Use the [known alarm meanings](../last-alarm-code/README.md#known-alarm-meanings)
as a reference and follow [alarm troubleshooting](../../troubleshooting.md#stove-reports-an-alarm).

> [!WARNING]
> A remote reset cannot clear every alarm safely. Some MCZ manuals require panel resets
> for **A01, A02, A03, A05 and A21**; the applicable codes depend on your model.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ Not supported.

Available when your model provides a usable remote-reset setting. Some alarms require physical
intervention and a reset on the stove's panel; the integration cannot bypass this.

Experimental M2 BLE support uses the same button when the model enables the control
and the direct connection is active. Each press sends one request, without retrying
an uncertain result. An acknowledged request does not confirm that the fault cleared:
check subsequent **Alarm** and **Current state** readings. The integration does not
clear **Last alarm code** itself; later readings reflect the stove's reported history.
Reset outcomes and timing have not been verified on physical hardware.
