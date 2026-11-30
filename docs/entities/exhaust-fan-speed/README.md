# Exhaust fan speed

[All entities](../../entities.md#measurements-and-status)

**Exhaust fan speed** is a **read-only diagnostic sensor**, in revolutions
per minute, for the reported flue-gas fan speed. It is not one of the
adjustable [room-air fans](../fans/README.md).

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models need to supply this reading during setup.
There is no speed-setting action on this entity. Use your stove's manual or
service support when interpreting unusual values; the reading alone is
not a fault diagnosis.
