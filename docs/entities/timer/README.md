# Timer

[All entities](../../entities.md#general-controls)

**Switch · AIR and HYDRO**

**Timer** enables or disables the schedule already stored in your stove.

![Home Assistant dark-theme Timer entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Create or edit the schedule in the official Maestro app, then use this switch to enable
or disable it.

> [!TIP]
> There is no schedule editor in this integration. If scheduled actions occur at the
> wrong time, check the [stove clock](../date-time/README.md).

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ M1 has no BLE support.

Available when your model provides a timer setting. Switching it on does not mean the
stove is heating now.

On BLE, this switch also changes only whether the saved schedule is enabled.
The separate [clock controls](../../entities.md#stove-clock) work on supported
models, but do not edit the schedule.
