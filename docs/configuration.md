# Configuration

[Documentation home](README.md) | [Installation](installation.md) | [Entities and controls](entities.md)

## Account and devices

Follow [Add your account](installation.md#add-your-account) for initial setup.
One account entry includes all its linked stoves. Bluetooth is optional.
The default Cloud-only connection needs no pairing.

```text
Default:       Home Assistant  <-->  Maestro cloud service  <-->  Your stove
Optional M2:   Home Assistant  <-------- Bluetooth -------->  Your stove
```

<a id="bluetooth-discovery-and-pairing-labs"></a>

### Local Bluetooth connection (Labs)

After setting up your Maestro account, open **Settings > System > Labs** and turn
on **Local Bluetooth connection** under **Maestro MCZ**. It is off by default,
and changes take effect without restarting Home Assistant.
Bluetooth is also called **BLE** in the connection choices.

Home Assistant needs a working Bluetooth adapter or proxy to discover nearby
stoves. Turning the Labs feature on makes Bluetooth setup and connection choices
available. Choose a BLE mode to use Bluetooth. Enabling Labs alone does not
restore a mode reset by disabling it.
Read the [BLE support and limits](#ble-support-and-limits) before choosing another mode.

For a known stove, the discovery prompt uses its Home Assistant name when its
Bluetooth address is already known. Otherwise, it shows the advertised name.

If the prompt recognizes your stove and account, confirm to go straight to
pairing preparation without signing in or choosing the stove again.
Otherwise, choose an existing Maestro account or sign in to another one.
If you have no saved account, the sign-in screen opens directly.
The stove must already meet the [setup requirements](installation.md#prerequisites).
Select its name in Home Assistant and follow the pairing instructions
on screen. The integration checks the model and exact serial number, disconnects, and
asks you to choose a connection preference:

| Connection mode | Behavior |
|---|---|
| **Cloud only (default)** | Use Cloud readings and controls without an ongoing Bluetooth connection. |
| **Cloud with BLE failover** | Use Cloud first, then try BLE when Cloud cannot provide current stove data. Periodically disconnect BLE to check Cloud recovery. |
| **BLE with Cloud failover** | Try Bluetooth first. Use Cloud if Bluetooth fails and disconnects safely. |
| **BLE only** | Use BLE without Cloud fallback. Initial account and identity setup still require Cloud. |

Choose **Save** on the final screen to remember the Bluetooth details and
preference for this stove.
Closing the dialog before saving leaves the account unchanged. The selected mode
takes effect after saving, while Labs is enabled. Older pairings without a saved
preference use Cloud only.
During the brief identity check, normal Cloud updates may pause.

Turning Labs off stops BLE, discovery and open Bluetooth settings or setup.
It saves **Cloud only** for every paired stove on every account, including stoves
previously set to **BLE only**, while keeping verified pairings and account details.
Cloud can resume only after safe Bluetooth disconnection. If disconnection cannot
be confirmed, that stove remains unavailable rather than opening a second
connection or resuming Cloud requests.

These defaults also apply when Home Assistant starts with Labs off. Turning Labs
back on does not restore previous BLE modes. Choose a mode again if needed.

### BLE support and limits

> [!WARNING]
> Bluetooth is experimental. It needs an eligible M2 stove, verified pairing and
> Labs enabled. Hardware compatibility and recovery still need physical testing,
> especially on HYDRO installations. Do not rely on it for safety monitoring.

Each [feature page](entities.md) lists its Cloud/BLE support and required model,
equipment and readings. Unsupported features become unavailable on Bluetooth.
Missing or stale readings are not replaced with older Cloud values.
Bluetooth never resends an uncertain command or falls back to Cloud to repeat it.

Only one connection is active for a stove. While Bluetooth is active, its Cloud
requests and remote Cloud status/control pause. Other stoves are unaffected.

Home Assistant chooses an available local adapter or Bluetooth proxy for each
connection. Pairing identifies the existing stove in HA's Bluetooth tools; it
does not pin that stove to one proxy. The Bluetooth map shows advertisements,
while the connection monitor shows active connection allocations.

| Limit | What to expect |
|---|---|
| M1 stoves | Cloud-only. They do not have the required Bluetooth hardware. |
| Initial setup | Cloud account, model and identity setup is still required. This is not fully local onboarding. |
| Consumption history | Cloud-only, including yesterday's consumption. Lifetime totals are separate and do support BLE. |
| Available firmware updates | Cloud-only. Installed firmware readings also work over BLE. |
| Wi-Fi probe temperature | M2 applicability and a separate BLE equivalent are unconfirmed. Ambient temperature is not a substitute. |
| Schedule editing and firmware installation | Not provided by this integration on either connection. |

For interruptions, use [Bluetooth recovery](troubleshooting.md#bluetooth-pilot-and-recovery).

### Change a paired stove's mode

Open **Settings > Devices & services > Maestro MCZ**, choose the account's
**Configure** action, select the paired stove, then select a connection mode and
**Save**. Only that stove changes. Connection choices appear only while
**Local Bluetooth connection** is enabled in Labs. With Labs off, **Configure**
shows a brief explanation instead of a stove or mode selector. **Cloud only** is
already selected automatically.

<a id="pilot-timing-and-recovery"></a>

### Switching connections

Brief interruptions can occur while switching connections. See
[automatic retries and Cloud recovery](troubleshooting.md#automatic-retries-and-cloud-recovery)
for timing, temporary gaps and when automatic attempts stop.
The separate [BLE status](entities/ble-status/README.md) and
[Cloud status](entities/cloud-status/README.md)
diagnostics explain progress and retry waits without changing the existing
connection indicators.

### Remove an unlinked stove

First unlink the stove from your account in the official app. In Home Assistant, go to **Settings > Devices & services > Devices**, open the stove, and choose **Delete** from its menu.

The integration checks the account's current stove list before allowing removal. A linked stove cannot be removed this way, even when it is offline. The error asks you to unlink it first. If you need to sign in again or the stove list cannot be checked, the device stays in Home Assistant and the error explains why.

Removal is manual, not automatic. After removal, the integration reloads that account, briefly interrupting its other stove entities. For accounts using saved diagnostic reports, change the saved files and reload the account before removing an old device.

Removing a stove also forgets its saved Bluetooth details. Removing the account
forgets those details for all its stoves. With Bluetooth discovery enabled
and Home Assistant's Bluetooth running, nearby stoves can appear for setup again
while they are advertising.

### HYDRO installation configuration

A **thermostat** reports heat demand. A **temperature probe** supplies a measured
temperature. Tank targets and temperature margins can therefore be available
without a tank-temperature sensor.

| M2 installation | Water targets and margins that can be offered | Tank-temperature reading |
|---|---|---|
| 1 / 2 | Heating water | No storage-tank reading. 2 is instantaneous hot water. |
| 3 | Heating water and domestic hot water | Domestic tank thermostat, without measured tank temperature |
| 4 | Heating water and domestic hot water | Domestic tank probe |
| 5 | Heating water and buffer tank | Buffer thermostat, without measured buffer temperature |
| 6 | Heating water and buffer tank | Buffer probe |

The model must also provide each setting or reading. A saved model alone does
not confirm installed equipment. BLE uses the current installation information
and measurements, including after a BLE-only restart without earlier Cloud
readings. Newly eligible controls and readings appear after a complete update.
Missing equipment evidence or stale readings leave them unavailable.

For **M1**, heating water does not use this numbered table. Domestic and buffer
tanks need their respective input configured for a thermostat or probe. Measured
tank temperatures need a probe. An unused or unknown input does not establish
support. Individual [water-control guides](entities.md#water-temperatures) explain
which readings are required for adjustment.

> [!WARNING]
> This configuration describes physical equipment. Do not change it to reveal
> entities in Home Assistant. Leave installation changes to your installer.

## Polling interval

These are the normal refresh times. Separate checks do not hold up live readings
or commands.

| Information | Refresh schedule |
|---|---|
| Live readings and controls | Every 10 seconds through the active connection |
| Cloud lifetime statistics | At startup and hourly |
| Yesterday's consumption | At startup, at 00:05 in the stove's timezone, and hourly for corrections |
| BLE firmware readings, Active database and Last alarm code | On connection and hourly while connected |
| Cloud firmware-update information | On initial Cloud setup and daily. Refreshing an update entity requests another check. |

The live interval is the same for every account. There is no interval option in
the integration, and old saved intervals no longer apply. Consumption uses Home
Assistant's timezone if the stove supplies none. BLE lifetime totals follow live
updates, not the Cloud statistics schedule.

For a different live schedule, follow Home Assistant's [custom polling instructions](https://www.home-assistant.io/common-tasks/general/#defining-a-custom-polling-interval).
Turning off **Enable polling for changes** in the account's **System options**
stops automatic live updates and consumption requests. Cloud lifetime totals,
BLE information and Cloud firmware checks keep their separate schedules while
their connection is active. Include consumption in your automation if you still
want it to refresh. Manually refreshing an entity also requests available Cloud
lifetime totals, which arrive separately.

## Updates and response time

Commands are sent immediately through the active connection. The display waits
for the stove's reported value rather than assuming a command worked.
Changes made close together share follow-up updates.

Allow several seconds for the result. Slow Cloud or stove responses can take
longer, and faster polling does not guarantee faster commands. If a command fails
or a value changes back, follow [delayed-command checks](troubleshooting.md#a-command-is-delayed-or-a-value-changes-back)
before sending it again.

## Operating modes and controls

Use the [climate control](entities/climate/README.md) for shared stove power, room
temperature and presets. See [fan controls](entities/fans/README.md) and
[HYDRO water controls](entities.md#hydro-controls) for the other functions.
The [Timer switch](entities/timer/README.md) controls an existing schedule.
Each feature guide explains its supported actions and limits.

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

---

**Next:** [Explore the available entities and controls](entities.md)
