# Date & time

[All entities](../../entities.md#stove-clock)

**Editable date/time entity · AIR and HYDRO**

**Date & time** lets you view and manually edit the stove clock. It does not edit the
timer schedule.

![Home Assistant dark-theme Date and time entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Edit the date and time, then check the result on the stove. For a one-button copy of the
current time, use [Set system date & time](../set-system-date-time/README.md).

> [!TIP]
> This entity is **disabled by default**. Open **Settings > Devices & services >
> Entities**, include disabled entities and enable it only if you need manual clock
> editing.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ Not supported.

Available when your model provides stove-clock settings. Reads need a valid date, hour
and minute; incomplete or invalid dates show unknown. Writes use Home Assistant's
timezone and only the clock components your model supports. M1 omits seconds; displayed
seconds then default to zero.

Experimental M2 BLE requires your model's complete clock settings and a fresh,
valid Bluetooth reading. It uses the same entity and Home Assistant timezone,
including seconds. BLE accepts years **2000–2099** and preserves the stove's
clock-display format; it does not change daylight-saving settings. Changes appear
after a successful reading, not immediately after a command. Check the physical
clock before relying on its timer; hardware compatibility still needs testing.
