# Domestic hot water

[All entities](../../entities.md#water-temperatures)

**Domestic hot water** is a **water-heater entity** for a domestic hot-water
storage tank. View its target and change it when permitted. A measured tank
temperature is shown only for a probe installation, not an external thermostat.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

Requires a HYDRO model with a recognized domestic-water target control.
On M1, the domestic-tank input must be configured for a thermostat or probe.
On M2, [HYDRO installation configuration](../../entities.md#hydro-installation-configuration)
3 supports a thermostat and 4 a probe. Instantaneous hot water in configuration
2 is **not** this storage-tank entity.

The model supplies the target range. Whole-degree-only controls reject fractions;
M2 decimal controls have 0.1-degree adjustment buttons. A matched control may be
read-only when adjustment is not permitted or its limits are unusable.

There is **no tank on/off control**: the entity's On/Off state follows
[shared stove power](../climate/README.md), not active heating of the tank.
The separate [tank-temperature sensor](../domestic-hot-water-temperature/README.md)
also requires a probe. Missing readings stay unknown; lost connectivity or
installation support makes the control unavailable.
