# Alarm

[All entities](../../entities.md#connectivity-and-alarms)

**Read-only diagnostic warning · AIR and HYDRO**

**Alarm** indicates whether the stove is reporting an error. Home Assistant shows
**Problem** for an active error and **OK** when no error is reported.

![Home Assistant dark-theme Alarm entity with sample data](overview.png)

*Home Assistant dark-theme example with sample data.*

> [!WARNING]
> This is not a safety system. **OK** does not certify safe operation. Use the stove
> panel and manual, together with [Last alarm code](../last-alarm-code/README.md), to
> understand a problem.

See [known alarm meanings](../last-alarm-code/README.md#known-alarm-meanings)
for a code reference and [alarm troubleshooting](../../troubleshooting.md#stove-reports-an-alarm)
for the checks to make before considering a reset.

## Availability

**Stoves:** AIR and HYDRO.

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ✅ | ❌ |
| M2 | ✅ | ❌ |

✅ Subject to the conditions below. ❌ BLE is not implemented.

Appears when the stove supplies the error reading. Missing data stays unknown; live
connection loss makes it unavailable.

[Pellet level low](../pellet-level-low/README.md) is a separate warning and does not by
itself turn Alarm on.
