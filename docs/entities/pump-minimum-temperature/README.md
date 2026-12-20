# Circulation pump - on - minimum temperature

[All entities](../../entities.md#pump-status)

**Temperature number control · HYDRO water heating**

**Circulation pump - on - minimum temperature** changes the stove's pump-on temperature
threshold. It does not start or stop the pump immediately.

![Home Assistant dark-theme Circulation pump - on - minimum temperature entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Adjust in whole degrees within your model's displayed range. For the separate read-only
indication, see [Pump running](../pump-running/README.md).

> [!WARNING]
> Consult your installer before changing pump operation. The threshold is not a
> pump-running indication.

## Availability

**Stoves:** HYDRO water heating.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the model and installation conditions below. M1 remains Cloud-only.

Offered when the model supplies this pump threshold setting and valid adjustment limits.
The integration adds no
tank-probe or numbered-installation restriction. It is not guaranteed on every HYDRO
stove or offered as a general AIR feature.

BLE uses the same whole-degree control and model limits, not a separate pump
switch. Missing or stale readback prevents adjustment.
