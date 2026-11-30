# Alarm reset

[All entities](../../entities.md#connectivity-and-alarms)

**Alarm reset** is a **button** that requests a remote reset. It is not a
universal fault-clearing button. Resolve the cause and follow your stove's
manual before attempting a reset or restart.

![Home Assistant dark-theme Alarm reset entity with a Press button](overview.png)

*Home Assistant dark-theme example with sample data.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR or HYDRO models need to provide a recognized reset control.
Even when the button exists, some alarms require physical intervention and a
reset on the stove's own panel; the integration cannot bypass that restriction.

For example, MCZ manual guidance lists **A01, A02, A03, A05 and A21** as
panel-reset-only alarms. The applicable codes may differ by model.
See [Last alarm code](../last-alarm-code/README.md) and your own manual.
