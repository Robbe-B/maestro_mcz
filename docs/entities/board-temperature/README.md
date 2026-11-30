# Board temperature

[All entities](../../entities.md#measurements-and-status)

**Board temperature** is a **read-only diagnostic temperature sensor** for
the stove's electronics-board temperature. It is not room temperature or
a setting you can change.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models need to supply this reading during setup. There is no
additional tank-probe or HYDRO installation configuration requirement.
Follow the stove manual for acceptable conditions; this cloud reading is
not a safety system.
