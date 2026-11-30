# Start / stop

[All entities](../../entities.md#general-controls)

**Start / stop** is a **switch** for the stove's eco start / stop function.
It is **not the main power switch**. Use [Heat or Off](../climate/README.md) to control
shared stove power.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models need to provide the recognized eco setting. Its effect on
standby and restart follows the stove's own operation and installation.

Separate controls may expose [ignition delay](../ignition-delay/README.md),
[shutdown delay](../shutdown-delay/README.md), and
[negative](../start-stop-negative-hysteresis/README.md) /
[positive hysteresis](../start-stop-positive-hysteresis/README.md). Enabling this switch
does not guarantee that all those settings are exposed.
