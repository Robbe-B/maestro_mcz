# Current state

[All entities](../../entities.md#measurements-and-status)

**Current state** is a **read-only text sensor** for the stove's operating
phase, such as startup, working, standby or cooling down. It gives more detail
than the climate control's Heat/Off choice.

![Home Assistant dark-theme Current state sensor showing Standby](overview.png)

*Home Assistant dark-theme example with sample data, not a live reading.*

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Cloud support needs the conditions below. ❌ BLE is not implemented.

AIR and HYDRO models need to supply a state during setup. Recognized labels
follow Home Assistant's language; unfamiliar text stays visible as reported.
The sensor's attributes also retain the original stove-reported text.

An unrecognized label is not itself a stove fault. See
[untranslated states](../../troubleshooting.md#current-state-is-not-translated)
if a label needs reporting.
