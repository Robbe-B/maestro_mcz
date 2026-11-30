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

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Available when your model provides a timer setting. Switching it on does not mean the
stove is heating now.
