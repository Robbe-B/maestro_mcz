# Tones

[All entities](../../entities.md#general-controls)

**Dropdown · AIR and HYDRO**

**Tones** changes the stove's sound level.

![Home Assistant dark-theme Tones entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

## Using the control

Choose an offered sound level, such as **Silent**, **Normal** or **High**. This does not
silence fans or bypass safety alarms.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ✅ |

✅ Subject to the conditions below. ❌ Not supported.

Available when your model provides this setting and usable choices.
The displayed choices come from your stove. Experimental BLE uses the same
dropdown and requires a current connected reading. See the
[Bluetooth pilot limits](../../configuration.md#bluetooth-discovery-and-pairing-labs).
