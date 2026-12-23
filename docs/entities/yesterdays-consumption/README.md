# Yesterday's consumption

[All entities](../../entities.md#consumption-history)

**Read-only energy estimate · kWh · AIR and HYDRO**

**Yesterday's consumption** shows the cloud's estimate for yesterday. Its attributes
include the consumption date and last successful retrieval time.

![Home Assistant dark-theme Yesterday's consumption entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

> [!NOTE]
> This is **not electricity drawn by the stove**, a live meter or an Energy dashboard
> source. There is no historical import.

## Availability

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ❌ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. This dated history is intentionally Cloud-only.

M2 only, after the cloud supplies yesterday's reading, including zero. The stove's
timezone is used, or Home Assistant's if none is supplied. Delayed publication
can leave the new reading missing. See [refresh schedules](../../configuration.md#polling-interval).

A saved value can remain visible with the stove offline, but not during
cloud/history-request failures or when yesterday's reading is missing. Disabling polling
stops scheduled requests. See
[history and saved readings](../../troubleshooting.md#statistics-and-saved-readings).
