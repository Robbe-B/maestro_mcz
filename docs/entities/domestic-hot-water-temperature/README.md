# Domestic hot water temperature

[All entities](../../entities.md#water-temperatures)

**Domestic hot water temperature** is a **read-only temperature sensor** for
the domestic hot-water storage tank. It requires a temperature probe;
a thermostat's on/off demand is not a measured temperature.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

HYDRO only, with a reading during setup. M1 needs the domestic-tank input
configured as a probe, not a thermostat or an unused input. M2 needs
[HYDRO installation configuration](../../entities.md#hydro-installation-configuration)
4. Configuration 3 is thermostat-only and does not qualify for this sensor.

The [Domestic hot water control](../domestic-hot-water/README.md) has different eligibility:
thermostat installations can keep a target without this temperature sensor.
Loss of probe eligibility or connectivity makes an existing sensor unavailable.
