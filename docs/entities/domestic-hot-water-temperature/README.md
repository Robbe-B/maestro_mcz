# Domestic hot water temperature

[All entities](../../entities.md#water-temperatures)

**Read-only temperature sensor · HYDRO**

**Domestic hot water temperature** shows the temperature of water in the domestic
storage tank. It is a measurement, not a target setting.

![Home Assistant dark-theme Domestic hot water temperature entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

> [!NOTE]
> A thermostat reports heat demand, not a measured temperature. The
> [Domestic hot water target](../domestic-hot-water/README.md) can still be available
> without this sensor.

## Availability

**Stoves:** HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

M1 needs the domestic-tank input configured as a probe. M2 needs
[HYDRO installation configuration](../../troubleshooting.md#hydro-water-controls-and-probes)
4; thermostat-only configuration 3 does not supply this measurement. A valid reading is
needed during setup. If it appears later, reload the integration. Lost probe eligibility
or connectivity makes the sensor unavailable.
