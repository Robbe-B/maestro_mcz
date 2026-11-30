# Date & time

[All entities](../../entities.md#stove-clock)

**Date & time** is an **editable date/time entity** for the stove's clock.
It is **disabled by default**; enable it from
**Settings > Devices & services > Entities** if you need manual clock editing.
It does not edit the timer schedule.

![Home Assistant dark-theme Date and time entity with editable date and time fields](overview.png)

*Home Assistant dark-theme example with sample data. Enable the entity before using it.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR or HYDRO models need recognized clock controls. Reads need a valid
date, hour and minute; incomplete or invalid dates show unknown.
Writes use Home Assistant's configured timezone and only the clock components
the model exposes. M1 controls omit seconds; where seconds are absent, displayed
seconds default to zero rather than representing a separate seconds reading.

To copy the current system time instead, use
[Set system date & time](../set-system-date-time/README.md). Check the result on the stove,
particularly before relying on scheduled operation.
