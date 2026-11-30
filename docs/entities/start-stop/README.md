# Start / stop

[All entities](../../entities.md#general-controls)

**Switch · AIR and HYDRO**

**Start / stop** enables or disables the stove's eco start / stop function. How it
enters standby and restarts depends on your stove and installation.

![Home Assistant dark-theme Start / stop entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Turn the switch on to enable the function, or off to disable it.

> [!NOTE]
> This is **not the main power switch**. Use [Heat or Off](../climate/README.md) to
> enable heating or request shutdown.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Available when your model provides the eco start / stop setting. Separate delay and
hysteresis settings appear only if the model also supplies those controls.

Related settings: [ignition delay](../ignition-delay/README.md),
[shutdown delay](../start-stop-shutdown-delay/README.md),
[negative hysteresis](../start-stop-negative-hysteresis/README.md) and
[positive hysteresis](../start-stop-positive-hysteresis/README.md).
