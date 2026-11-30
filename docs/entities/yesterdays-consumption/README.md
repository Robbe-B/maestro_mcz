# Yesterday's consumption

[All entities](../../entities.md#consumption-history)

**Yesterday's consumption** is a **read-only energy sensor**, in kWh, showing
the cloud's estimate for yesterday. It is **not electricity drawn by the stove**,
a live meter or an Energy dashboard source. No historical import is provided.

![Home Assistant dark-theme Yesterday's consumption sensor showing a sample 8.5 kWh](overview.png)

*Home Assistant dark-theme example with sample data, not a real consumption reading.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ❌ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

M2 AIR and HYDRO stoves qualify only after the cloud returns a reading for
yesterday, including a genuine zero. The stove's timezone is used, or
Home Assistant's if none is supplied. Attributes show the consumption date
and last successful retrieval time.

It refreshes at startup, at 00:05, and hourly to pick up corrections.
The old day's value may remain until 00:05; delayed publication can then leave
the new reading missing. Missing data does not mean zero or prove lack of support.

A saved reading can remain available with the stove offline. Cloud or history
request failures, or a missing reading for yesterday, make it unavailable.
After recovery a saved reading returns only if it still represents yesterday
and the last history request succeeded. Disabling polling stops scheduled
history requests; see [polling settings](../../configuration.md#polling-interval).
