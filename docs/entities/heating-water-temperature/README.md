# Heating water temperature

[All entities](../../entities.md#water-temperatures)

**Heating water temperature** is a **read-only temperature sensor** for the
water heated inside the stove. It is not the domestic tank or buffer reading.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

HYDRO only, with a temperature reading during setup. M1 has no extra
installation-number restriction for this measurement. M2 requires
[HYDRO installation configuration](../../entities.md#hydro-installation-configuration)
1 through 6; an unknown configuration does not establish support.

The [Heating water target](../heating-water/README.md) is a separate water-heater entity
that also requires a recognized target control. This sensor can exist without
that control. Losing installation support or the connection makes it unavailable.
