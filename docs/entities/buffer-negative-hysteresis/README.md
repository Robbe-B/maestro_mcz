# Buffer tank - negative hysteresis

[All entities](../../entities.md#water-temperature-margins)

**Buffer tank - negative hysteresis** is a **number control** for the margin
below the buffer target. It does not change the target itself or control
the pump directly.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

Requires a recognized setting on a HYDRO model. M1 needs the buffer input
configured for a thermostat or probe. M2 needs
[HYDRO installation configuration](../../entities.md#hydro-installation-configuration)
5 or 6. Thermostat installations remain eligible without a temperature probe.

Use the displayed range and follow your manual or installer. M1 adjusts in
whole degrees; M2 uses 0.1-degree steps. Loss of installation support makes the
setting unavailable and prevents adjustment.
