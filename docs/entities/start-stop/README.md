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
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ M1 has no BLE support.

Available when your model provides the eco start / stop setting. Separate delay and
hysteresis settings appear only if the model also supplies those controls.

BLE control is experimental and requires an enabled, verified M2 pairing and
a [BLE connection mode](../../configuration.md#bluetooth-discovery-and-pairing-labs).
The switch reports the next stove reading, not an immediate confirmation that
standby or restarting has occurred. Delay and hysteresis controls remain Cloud-only.

Related settings: [ignition delay](../ignition-delay/README.md),
[shutdown delay](../start-stop-shutdown-delay/README.md),
[negative hysteresis](../start-stop-negative-hysteresis/README.md) and
[positive hysteresis](../start-stop-positive-hysteresis/README.md).
