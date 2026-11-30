# Buffer tank temperature

[All entities](../../entities.md#water-temperatures)

**Buffer tank temperature** is a **read-only temperature sensor** for stored
heating water. It requires a temperature probe, not just a thermostat.
It is not the domestic hot-water tank reading.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

HYDRO only, with a reading during setup. M1 needs its buffer input configured
as a probe. M2 needs
[HYDRO installation configuration](../../entities.md#hydro-installation-configuration)
6; thermostat-only configuration 5 does not qualify for this measurement.

The [Buffer tank target](../buffer-tank/README.md) and its hysteresis settings can still
be eligible for thermostat installations. Their existence does not guarantee
a measured temperature. Loss of probe eligibility or connectivity makes this
sensor unavailable.
