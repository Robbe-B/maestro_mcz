# Pump running

[All entities](../../entities.md#pump-status)

**Pump running** is a **read-only binary sensor** for the circulation-pump
indication reported by a HYDRO stove. Active output means running; zero means
stopped. This is **not a water-flow measurement** or proof of physical flow.

![Home Assistant dark-theme Pump running binary sensor showing Running with no switch](overview.png)

*Home Assistant dark-theme example with sample data, not a live pump reading.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

HYDRO models qualify across all HYDRO installation configurations, without
tank-temperature probes. A valid reading is needed to show running or stopped.
Missing, negative or malformed readings stay unknown, never a guessed stopped
state. A disconnected stove makes it unavailable.

The sensor cannot operate the pump. The separate
[minimum-temperature setting](../pump-minimum-temperature/README.md) changes a threshold,
not its immediate running state.
