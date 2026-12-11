# Start / stop - positive hysteresis

[All entities](../../entities.md#general-controls)

**Temperature-margin number control · AIR and HYDRO**

**Start / stop - positive hysteresis** adjusts the margin above the room-temperature
target for eco start / stop. It does not change the target itself.

![Home Assistant dark-theme Start / stop - positive hysteresis entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Adjust in whole degrees within the displayed range. This applies to
[Start / stop](../start-stop/README.md), not the separate
[ambient margin](../ambient-positive-hysteresis/README.md). Consult your manual for how
the stove uses it to enter standby.

> [!WARNING]
> These are advanced regulation settings. Follow your stove manual or installer rather
> than choosing a margin from the example image.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ Not supported.

Available when your model provides this setting and valid adjustment limits.
The displayed limits come from your stove. Experimental BLE uses the same
control and requires a current connected reading. BLE accepts whole degrees or
tenths, not finer fractions. See the
[Bluetooth pilot limits](../../configuration.md#bluetooth-discovery-and-pairing-labs).
