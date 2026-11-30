# Wi-Fi probe temperature

[All entities](../../entities.md#measurements-and-status)

**Wi-Fi probe temperature** is a **read-only temperature sensor** for the
wireless probe reading supplied by the stove. It does not pair a probe or
choose which temperature controls the stove.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models can expose it when the cloud supplies this reading during
setup. The integration does not assume that every model has a wireless probe.
It does not communicate directly with the probe; the connection is still Cloud,
not BLE.
