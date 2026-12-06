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
| M2 | ✅ | ✅ Experimental, after verified pairing and with Labs enabled |

✅ Subject to the conditions below. M1 BLE is not supported.

Appears when the stove supplies the error reading. Missing data stays unknown; live
connection loss makes it unavailable.

The [read-only BLE pilot](../../configuration.md#bluetooth-discovery-and-pairing-labs)
can update this same warning on a verified M2 stove. Hardware and firmware
compatibility still need testing. It reports an active error, not its code or
a safety assessment, and does not enable alarm reset. The screenshot shows the
same warning with sample data, not proof of a BLE connection.

[Pellet level low](../pellet-level-low/README.md) is a separate warning and does not by
itself turn Alarm on.
