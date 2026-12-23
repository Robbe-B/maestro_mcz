# Pump running

[All entities](../../entities.md#pump-status)

**Read-only running indicator · HYDRO**

**Pump running** shows the circulation-pump output reported by the stove. Home Assistant
displays **Running** or **Not running**.

![Home Assistant dark-theme Pump running entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

> [!NOTE]
> This is **not a water-flow measurement** or proof that water is physically flowing. It
> cannot operate the pump.

## Availability

**Stoves:** HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ Not implemented.

Available across all HYDRO installation configurations, without a tank-temperature
probe. Missing, negative or invalid readings remain unknown; a disconnected stove makes
the sensor unavailable.

BLE needs a HYDRO model and a current, known off/on output state, not an earlier
Cloud pump reading. A valid reading can appear during a later update without
reloading. A saved model alone does not establish a pump reading.

The separate [minimum-temperature setting](../pump-minimum-temperature/README.md)
changes a threshold, not the immediate running state.
