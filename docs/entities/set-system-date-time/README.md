# Set system date & time

[All entities](../../entities.md#stove-clock)

**Clock synchronization button · AIR and HYDRO**

**Set system date & time** copies Home Assistant's current system time to the stove,
using Home Assistant's configured timezone.

![Home Assistant dark-theme Set system date and time entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Press the button, then check the time on the stove, especially before relying on its
timer.

> [!TIP]
> This does not edit the schedule. To choose a date and time manually, use
> [Date & time](../date-time/README.md).

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ Not supported.

Available when your model provides stove-clock settings; enabled by default. Only
supported clock components are sent. M1 clock controls do not include seconds.

Experimental M2 BLE uses the same clock operation as [Date & time](../date-time/README.md)
and requires complete model-supported clock settings and fresh Bluetooth readback.
It copies Home Assistant's time, including seconds, only when you press the button;
it never synchronizes automatically. BLE accepts years **2000–2099**, preserves
the clock-display format and leaves daylight-saving settings unchanged. Check the
physical clock after a command; hardware compatibility still needs testing.
