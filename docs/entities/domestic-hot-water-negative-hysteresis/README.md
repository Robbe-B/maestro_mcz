# Domestic hot water - negative hysteresis

[All entities](../../entities.md#water-temperature-margins)

**Domestic hot water - negative hysteresis** is a **number control** for the
margin below the domestic storage-tank target. It does not set the target
itself or switch the tank on.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

Requires a recognized setting on a HYDRO model. M1 needs the domestic-tank
input configured for a thermostat or probe. M2 needs
[HYDRO installation configuration](../../entities.md#hydro-installation-configuration)
3 or 4. A thermostat is enough for this setting; a temperature probe is not
required.

Use the model's displayed range. M1 adjusts in whole degrees and M2 in
0.1-degree steps. Follow your manual or installer for suitable values.
Loss of installation support makes the setting unavailable and prevents writes.
