# Ambient - negative hysteresis

[All entities](../../entities.md#general-controls)

**Temperature-margin number control · AIR and HYDRO**

**Ambient - negative hysteresis** adjusts the margin below the room-temperature target
for room-temperature regulation. It does not change the target itself.

![Home Assistant dark-theme Ambient - negative hysteresis entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Adjust in whole degrees within the displayed range. Its effect depends on the stove's
operating mode and installation. This is separate from the
[eco start / stop margin](../start-stop-negative-hysteresis/README.md).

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
