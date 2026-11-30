# Room fan

[All entities](../../entities.md#room-fan)

**Room fan** is a **fan entity** for room ventilation on models that provide
the HYDRO room-fan control. It does not control water circulation or stove power.
Adjust the fan speed or choose a preset such as **Auto** or **Silent** when
your model offers it.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

The model must supply this recognized, enabled room-fan control; being a HYDRO
stove alone is not enough. Unlike the mode-dependent [AIR fans](../fans/README.md), this
control does not require a matching climate preset. The stove's Silent setting
can still make it unavailable.

Speed percentages select the stove's available levels, not measured airflow.
Use [Pump running](../pump-running/README.md) to see the separate pump indication.
