# Timer

[All entities](../../entities.md#general-controls)

**Timer** is a **switch** that enables or disables the stove's existing schedule.
Create and edit that schedule in the official app; Home Assistant does not
provide a schedule editor for this integration.

![Home Assistant dark-theme Timer entity with its switch on](overview.png)

*Home Assistant dark-theme example with sample data.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

Available for AIR or HYDRO models that provide a recognized timer control.
Switching it on does not create a schedule or mean the stove is heating now.
Check the [stove clock](../date-time/README.md) if scheduled actions occur at the wrong time.
