# Current mode

[All entities](../../entities.md#measurements-and-status)

**Current mode** is a **read-only text sensor** for the mode reported by the
stove. Recognized labels include **Manual**, **Auto**, **Overnight**, **Comfort**
and **Turbo**; unfamiliar values remain as reported.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models need to supply the reading during setup.
This sensor does not create preset controls or prove that every listed
preset is usable on your model. Change supported presets through the
[climate entity](../climate/README.md).

Do not confuse mode with [Current state](../current-state/README.md): a stove can be
in an automatic mode while its current phase is standby.
