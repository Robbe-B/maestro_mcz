# Domestic hot water - positive hysteresis

[All entities](../../entities.md#water-temperature-margins)

**Temperature-margin number control · HYDRO**

**Domestic hot water - positive hysteresis** adjusts the margin above the domestic hot
water target. It is not a second target or an on/off control.

![Home Assistant dark-theme Domestic hot water - positive hysteresis entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Use the displayed range. M1 adjustments are in whole degrees; M2 uses 0.1-degree steps.

> [!WARNING]
> Follow your stove manual or installer when choosing a temperature margin. The image
> shows sample values, not recommended settings.

## Availability

**Stoves:** HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the model and installation conditions below. M1 remains Cloud-only.

Available when your model supplies the setting and valid adjustment limits.
M1 needs the domestic-tank input
configured for a thermostat or probe. M2 needs
[HYDRO installation configuration](../../troubleshooting.md#hydro-water-controls-and-probes)
3 or 4. A thermostat is enough; a measured tank temperature is not required. Lost
installation support makes it unavailable and prevents adjustment.

BLE uses the same control and limits, with current installation evidence even
after a BLE-only restart. Eligible controls appear without reloading or a prior
Cloud reading. Missing or stale readback prevents adjustment;
[saved model metadata alone](../../troubleshooting.md#hydro-water-controls-and-probes)
does not confirm the installation.
