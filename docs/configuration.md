# Configuration

[Documentation home](README.md) | [Installation](installation.md) | [Entities and controls](entities.md)

## Account and devices

Add the integration with the credentials you use for the official Maestro app. It retrieves the stoves linked to that account and creates devices with the features it recognizes.

You only need to add your account once, even if it has several stoves. You cannot add the same account twice.

If a stove is missing, verify that it appears under the same account in the official app, then reload the integration after making account changes. See [missing devices and entities](troubleshooting.md#devices-or-entities-are-missing).

> [!NOTE]
> Initial setup requires the Maestro cloud and an internet connection. Bluetooth is optional; the normal Cloud-only setup does not need pairing.

### Bluetooth discovery and pairing (Labs)

After setting up your Maestro account, open **Settings > System > Labs** and turn
on **Bluetooth discovery and pairing** under **Maestro MCZ**. It is off by default,
and changes take effect without restarting Home Assistant. This enables an
optional BLE modes for M2 stoves; M1 remains Cloud-only.

Home Assistant needs a working Bluetooth adapter or proxy to discover nearby
stoves. Turning the Labs feature on also activates previously saved explicit
BLE modes. Use **Cloud only** if you do not want a Bluetooth connection.
Read the [BLE support and limits](#ble-support-and-limits) before choosing another mode.

For a known stove, the discovery prompt uses its Home Assistant name when its
Bluetooth address is already known. Otherwise, it shows the advertised name.

If the prompt recognizes your stove and account, confirm to go straight to
pairing preparation without signing in or choosing the stove again.
Otherwise, choose an existing Maestro account or sign in to another one.
If you have no saved account, the sign-in screen opens directly.
First add a new stove and configure its Wi-Fi in the official
MCZ app. Then select its name in Home Assistant and follow the pairing instructions
on screen. The integration checks the model and serial number, disconnects, and
asks you to choose a connection preference:

| Connection mode | Behavior |
|---|---|
| **Cloud only (default)** | Existing Cloud readings and controls; no ongoing BLE connection. |
| **Cloud with BLE failover** | Use Cloud first, then try BLE when Cloud cannot provide current stove data. Periodically disconnect BLE to check Cloud recovery. |
| **BLE with Cloud failover** | Try BLE first; use Cloud if BLE fails and disconnects safely. |
| **BLE only** | Use BLE without Cloud fallback. Initial account and identity setup still require Cloud. |

Choose **Save** on the final screen to remember the Bluetooth details and
preference for this stove.
Closing the dialog before saving leaves the account unchanged. The selected mode
takes effect after saving, while Labs is enabled. Older pairings without a saved
preference use Cloud only; existing explicit choices are kept, not reset.
During the brief identity check, normal Cloud updates may pause.

Turning Labs off stops BLE, discovery and any setup in progress, while retaining
saved pairings and modes. Modes that allow Cloud can return to it after safe BLE
cleanup. **BLE only stays unavailable**; turning Labs off does not grant Cloud
fallback. If disconnection cannot be confirmed, the integration does not open a
second connection or resume Cloud requests for that stove.

### BLE support and limits

> [!WARNING]
> BLE is experimental and supports only M2 stoves with verified pairing and Labs
> enabled. Hardware compatibility and recovery are not yet verified. Do not rely
> on it for safety monitoring. **Cloud only** remains the default.

Only the [listed BLE features](entities.md#reading-the-support-tables) work while
BLE is active. Other entities become unavailable; commands are not silently
rerouted to Cloud. Water targets and schedule editing remain Cloud-only.
Feature pages explain model, equipment and reading requirements.

Active BLE pauses this stove's Cloud access, history and statistics; remote Cloud
status and control are unavailable. This does not affect other stoves.
Turning Labs off stops BLE but keeps saved pairings. Modes allowing Cloud return
after safe disconnection; **BLE only** has no Cloud fallback.
See [recovery timing](#pilot-timing-and-recovery) and
[connection troubleshooting](troubleshooting.md#bluetooth-pilot-and-recovery).

### Change a paired stove's mode

Open **Settings > Devices & services > Maestro MCZ**, choose the account's
**Configure** action, select the paired stove, then select a connection mode and
**Save**. Only that stove changes. These settings remain accessible with Labs
off, so you can always select **Cloud only**.

### Pilot timing and recovery

The pilot normally checks readings every **10 seconds**. After connection
failures, retries start after **30 seconds** and increase up to **5 minutes**.
Temporary invalid or incomplete BLE replies also close the connection and retry
with a fresh identity check. Modes allowing Cloud use it during this wait;
BLE only stays unavailable. A confirmed wrong stove, authentication rejection
or unsupported connection capability stops automatic attempts until you
reconsider the connection mode or Labs setting. Failed commands are never
resent by these retries; check the stove before issuing another command.

Missing or nonadvancing Cloud updates for about **60 seconds** can trigger
Cloud-first failover.

In Cloud-first mode, every **5 minutes** of BLE operation it disconnects BLE and
allows up to **60 seconds** for Cloud recovery. Ambient temperature can be
unavailable during this check. Cloud must report the stove connected and show
two distinct updates newer than the last pre-disconnection update. Unchanged
polls do not count as progress. If recovery is not established, BLE is tried again.

This is a **provisional assumption**, not proof that the stove's readings are
fresh. A successful Cloud request or an unchanged cached reply alone does not
count as recovery. Hardware tests may reveal longer upload delays or different
reconnection behavior. Never rely on this pilot for safety monitoring.

### Remove an unlinked stove

First unlink the stove from your account in the official app. In Home Assistant, go to **Settings > Devices & services > Devices**, open the stove, and choose **Delete** from its menu.

The integration checks the account's current stove list before allowing removal. A linked stove cannot be removed this way, even when it is offline; the error asks you to unlink it in the official app first. If the account needs you to sign in again or its stove list cannot be checked, the error explains that instead and the device stays in Home Assistant.

Removal is manual, not automatic. After removal, the integration reloads that account, briefly interrupting its other stove entities. For accounts using saved diagnostic reports, change the saved files and reload the account before removing an old device.

Removing a stove also forgets its saved Bluetooth details. Removing the account
forgets those details for all its stoves. With Bluetooth discovery enabled
and Home Assistant's Bluetooth running, nearby stoves can appear for setup again
while they are advertising.

## Polling interval

Home Assistant normally requests updated stove data from the cloud every 10 seconds. This interval is the same for every account. There is no polling setting in the integration's options, and intervals saved in older versions no longer apply.

For a stove using the BLE pilot, [the selected mode](#bluetooth-discovery-and-pairing-labs)
determines which connection is polled; Cloud requests pause while BLE is active.

The [lifetime statistics](entities.md#lifetime-statistics) and
[Yesterday's consumption](entities/yesterdays-consumption/README.md) refresh hourly
on separate schedules. Consumption history also refreshes at 00:05 in the
stove's timezone.

For a different live schedule, follow Home Assistant's [custom polling instructions](https://www.home-assistant.io/common-tasks/general/#defining-a-custom-polling-interval). Turning off **Enable polling for changes** in the account's **System options** stops automatic live updates and consumption requests. Cloud lifetime totals continue refreshing hourly. Include consumption in your automation if you still want it to refresh.

## Updates and response time

Normal Cloud-only operation uses the cloud. For BLE modes, see the
[shared support and limits](#ble-support-and-limits) and each feature's support table.

Board firmware, Active database and Panel firmware refresh when BLE connects
and hourly while connected, independently of automatic live polling.

After changing a setting, allow several seconds for the displayed value to update. Slow internet or cloud responses can add to the delay. More frequent updates do not guarantee a faster response to commands.

Commands are sent immediately. Changes made close together share the same follow-up updates, while displayed values remain based on what the cloud reports.

Allow the state to settle before repeating a command. If the official app also shows stale information, check the stove or cloud connection.

## Operating modes and controls

Use the [climate control](entities/climate/README.md) for shared stove power, room
temperature and presets. See [fan controls](entities/fans/README.md) and
[HYDRO water controls](entities.md#hydro-controls) for the other functions.
Each feature page includes its generation and connection support.

The [Timer switch](entities/timer/README.md) enables or disables the existing timer.
Continue using the official app for schedule editing and settings that are
not exposed in Home Assistant.

## Connectivity and limitations

These indicators describe the Maestro cloud and Bluetooth links:

| Indicator | What it represents |
|---|---|
| **Integration to cloud connection** | Whether the integration's latest update for this stove could use the Maestro cloud with your account |
| **Stove to cloud connection** | Whether the cloud reports the stove connected |
| **Integration to stove BLE connection** | Whether the integration owns an active direct Bluetooth connection to this verified M2 stove |

These indicators show the last reported connection status, which may be out of date. The device indicator can itself be unavailable when the integration cannot reach the cloud. See [connection troubleshooting](troubleshooting.md#entities-are-unavailable-or-values-stop-updating).

The **selected mode** is your saved choice. The **effective mode** also reflects
whether Labs and a verified pairing permit BLE. Neither proves a connection:
the three indicators describe the actual, separately assessed links. A pairing
or a nearby advertisement is not an active BLE connection. Cloud indicators
cannot establish current stove status while BLE suppresses Cloud updates.

Cloud outages, internet problems, or changes to the Maestro service can interrupt
control. For BLE modes, use the [shared support and limits](#ble-support-and-limits)
and [connection troubleshooting](troubleshooting.md#bluetooth-pilot-and-recovery).

---

**Next:** [Explore the available entities and controls](entities.md)
