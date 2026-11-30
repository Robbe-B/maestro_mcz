# Circulation pump - on - minimum temperature

[All entities](../../entities.md#pump-status)

**Circulation pump - on - minimum temperature** is a **temperature number
control** for the stove's pump-on threshold. It does not start or stop the pump
immediately, and its value is not a running-state indication.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

This setting is intended for HYDRO water heating and is offered when the model
supplies the recognized threshold control. It has no additional tank-probe or
numbered HYDRO installation configuration restriction in the integration.
Do not assume it is available on every HYDRO stove or a general AIR feature.

Use the displayed model range and whole-degree steps. Consult your installer
before changing pump operation. For the separate read-only indication,
see [Pump running](../pump-running/README.md).
