# Exhaust temperature

[All entities](../../entities.md#measurements-and-status)

**Exhaust temperature** is a **read-only diagnostic temperature sensor** for
the stove's reported flue-gas temperature. Use it for observation and history,
not as a user-adjustable heating target or an independent safety monitor.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models need to supply this reading during setup. The integration
does not impose a tank-probe or HYDRO installation configuration requirement.
Interpret values using your model's manual; the integration does not diagnose
combustion problems from this reading.
