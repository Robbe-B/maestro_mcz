# Configuration

[Documentation home](README.md) | [Installation](installation.md) | [Entities and controls](entities.md)

## Account and devices

Add the integration with the credentials you use for the official Maestro app. It retrieves the stoves linked to that account and creates devices with the features it recognizes.

You only need to add your account once, even if it has several stoves. You cannot add the same account twice.

If a stove is missing, verify that it appears under the same account in the official app, then reload the integration after making account changes. See [missing devices and entities](troubleshooting.md#devices-or-entities-are-missing).

> [!NOTE]
> This setup requires the Maestro cloud and an internet connection. You do not need the stove's local network address or Bluetooth pairing.

### Bluetooth discovery and pairing (Labs)

After setting up your Maestro account, open **Settings > System > Labs** and turn
on **Bluetooth discovery and pairing** under **Maestro MCZ**. It is off by default,
and changes take effect without restarting Home Assistant. It is for M2 stoves
only; M1 remains cloud-only.

Home Assistant needs a working Bluetooth adapter or proxy to discover nearby
stoves. Turning the Labs feature on does not start a Bluetooth connection.
Physical stove and adapter compatibility has not yet been verified.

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

| Preference | Intended behavior when BLE operation is available |
|---|---|
| **Cloud with BLE failover** (default) | Most complete features; the official MCZ app stays usable except during BLE failover. |
| **BLE with Cloud failover** | Local control first; the official app cannot show current status or control the stove remotely while BLE is active. |
| **BLE only (Cloud for initial setup only)** | Local control without Cloud failover; the same official-app limitation applies. |

An active BLE connection suppresses normal cloud traffic. Cloud-only history and
statistics may be unavailable without cloud updates. Local BLE control is intended
to respond quickly, but hardware compatibility and performance remain unverified.

**This release only saves your preference.** Readings and controls still use the
cloud, even if you select BLE only. BLE control and automatic failover are not
implemented.

Choose **Save** on the final screen to remember the Bluetooth details and
preference for this stove.
Closing the dialog before saving leaves the account unchanged.
Turning the Labs feature off stops discovery and any setup in progress,
closes a temporary identification connection, and keeps previously saved details.
Cloud readings and controls continue normally.

Saving these details does not enable Bluetooth readings, controls or automatic
failover. An **Integration to stove BLE connection** indicator appears on the stove and shows
**Disconnected** because no ongoing Bluetooth connection is started.
Existing saved pairings without a preference keep their current Cloud behavior.
During the brief identity check, normal cloud updates may pause.

### Remove an unlinked stove

First unlink the stove from your account in the official app. In Home Assistant, go to **Settings > Devices & services > Devices**, open the stove, and choose **Delete** from its menu.

The integration checks the account's current stove list before allowing removal. A linked stove cannot be removed this way, even when it is offline; the error asks you to unlink it in the official app first. If the account needs you to sign in again or its stove list cannot be checked, the error explains that instead and the device stays in Home Assistant.

Removal is manual, not automatic. After removal, the integration reloads that account, briefly interrupting its other stove entities. For accounts using saved diagnostic reports, change the saved files and reload the account before removing an old device.

Removing a stove also forgets its saved Bluetooth details. Removing the account
forgets those details for all its stoves. With experimental discovery enabled
and Home Assistant's Bluetooth running, nearby stoves can appear for setup again
while they are advertising.

## Polling interval

Home Assistant normally requests updated stove data from the cloud every 10 seconds. This interval is the same for every account. There is no polling setting in the integration's options, and intervals saved in older versions no longer apply.

The [lifetime statistics](entities.md#lifetime-statistics) and
[Yesterday's consumption](entities/yesterdays-consumption/README.md) refresh hourly
on separate schedules. Consumption history also refreshes at 00:05 in the
stove's timezone.

For a different schedule, follow Home Assistant's [custom polling instructions](https://www.home-assistant.io/common-tasks/general/#defining-a-custom-polling-interval). Turning off **Enable polling for changes** in the account's **System options** also stops automatic statistics and consumption requests; include those sensors in your automation if you still want them to refresh.

## Updates and response time

This integration reads updates through the cloud, not directly from the stove.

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
| **Integration to stove BLE connection** | Whether the integration has an active Bluetooth connection to a stove with saved Bluetooth details; currently Disconnected |

These indicators show the last reported connection status, which may be out of date. The device indicator can itself be unavailable when the integration cannot reach the cloud. See [connection troubleshooting](troubleshooting.md#entities-are-unavailable-or-values-stop-updating).

Cloud outages, internet problems, or changes to the Maestro service can interrupt control. This setup cannot control the stove without the cloud, and not every official app feature is available.

---

**Next:** [Explore the available entities and controls](entities.md)
