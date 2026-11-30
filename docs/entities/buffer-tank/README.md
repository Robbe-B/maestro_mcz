# Buffer tank

[All entities](../../entities.md#water-temperatures)

**Buffer tank** is a **water-heater entity** for stored heating water.
View its target and change it when permitted. This is different from the
[domestic hot-water tank](../domestic-hot-water/README.md).

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

Requires a HYDRO model with a recognized buffer target control. On M1, the
buffer input must be configured for a thermostat or probe. On M2,
[HYDRO installation configuration](../../entities.md#hydro-installation-configuration)
5 supports a thermostat and 6 a probe. Only probe installations provide a
measured buffer temperature.

Use the model's displayed target range. Whole-degree-only controls reject
fractions; M2 decimal controls have 0.1-degree adjustment buttons.
A matched control can be read-only when adjustment is not permitted or its
limits are unusable.

There is **no buffer power switch**: On/Off follows [shared stove power](../climate/README.md),
not heat delivery to this tank. Missing temperatures stay unknown; lost
connectivity or installation support makes the entity unavailable.
The separate [buffer-temperature sensor](../buffer-tank-temperature/README.md) needs a probe.
