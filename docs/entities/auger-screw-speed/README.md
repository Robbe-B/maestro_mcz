# Auger screw speed

[All entities](../../entities.md#measurements-and-status)

**Auger screw speed** is a **read-only diagnostic sensor**, in revolutions
per minute, for the reported speed of the screw that feeds pellets.
It does not let you directly command the pellet-feed motor.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models need to supply the reading during setup. No particular
HYDRO installation configuration is required. Interpret it alongside the
stove's current phase rather than assuming any one speed is always correct.
