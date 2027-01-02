# Troubleshooting

[Documentation home](README.md) | [Installation](installation.md) | [Entities and controls](entities.md)

Find the symptom below. Check the stove's panel before repeating a command or
trying to clear an alarm.

## Find your symptom

| Symptom | Start here |
|---|---|
| Maestro MCZ is not listed when adding an integration | [Integration does not appear](#integration-does-not-appear) |
| Login fails or no stoves are found | [Setup or sign-in fails](#setup-or-sign-in-fails) |
| Controls are unavailable or readings are stale | [Connection and update problems](#entities-are-unavailable-or-values-stop-updating) |
| A control is missing | [Missing devices or entities](#devices-or-entities-are-missing) |
| An alarm or alarm code is shown | [Stove alarms and code meanings](#stove-reports-an-alarm) |
| Current state is not translated | [Untranslated states](#current-state-is-not-translated) |
| A command appears not to work immediately | [Delayed commands](#a-command-is-delayed-or-a-value-changes-back) |
| You need to report a bug | [Collect evidence](#collect-logs-and-diagnostics) |

## Integration does not appear

Confirm that you restarted Home Assistant after downloading the files. A browser refresh alone is not enough.

For a manual installation, verify that `manifest.json` is directly inside `<configuration directory>/custom_components/maestro_mcz`, not in an additional nested folder. Copy the complete integration, not just its Python files.

Check that your Home Assistant version meets the release's minimum requirement, then inspect **Settings > System > Logs** for `maestro_mcz` errors. Do not mix files from different releases.

## Setup or sign-in fails

| What you see | What to check |
|---|---|
| Invalid authentication | Use the Maestro credentials for the linked account, not Home Assistant or Wi-Fi credentials |
| Cannot connect | Check Home Assistant's internet access and whether the official app can reach the service |
| No stoves found | Confirm the stove is linked to that exact account and visible in the official app |
| Already configured | Open the existing account entry instead of adding it again |
| Unexpected error | Record the integration version, reproduce once, and collect the relevant logs |

If you changed your Maestro password, confirm that the new password works in the official app. When Home Assistant detects that the saved password no longer works, it asks you to sign in again.

1. Open **Settings > Devices & services** and find the **Maestro MCZ** account that needs attention.
2. Open the sign-in prompt and enter the current password for the account shown.
3. Submit the form. Home Assistant checks the password and reloads the integration.

Your account, devices, and entities are kept. You do not need to remove and re-add the integration. If the password is rejected, correct it and try again. A connection error means Home Assistant could not reach the service. Check internet access and try again later.

## Entities are unavailable or values stop updating

First check which connection is active using the
[three connection indicators](configuration.md#connectivity-and-limitations).
If Bluetooth is active, start with [Bluetooth recovery](#bluetooth-pilot-and-recovery).
For Cloud, use these checks:

| Observation | Interpretation and next step |
|---|---|
| Cloud connection is off | Investigate Home Assistant's cloud access, authentication, and integration logs |
| Cloud is connected but device connection is off | Check the stove's network and Cloud connection |
| Device connection is unavailable | Check the integration-to-Cloud connection first. This alone does not prove the stove is offline. |
| Both indicators are on, but values look old | Wait for a refresh, then collect logs if the problem persists. Indicators reflect the last reported status. |
| Only a fan is unavailable | Check whether the current operating mode exposes that fan's controls |

If one stove's update fails, its controls and readings become unavailable while other stoves on the account keep updating. They return automatically after a successful update. Sign-in problems and cloud-requested waiting periods can still affect the whole account.

After correcting a connection problem, try reloading the account entry from **Settings > Devices & services**. Reinstalling files is usually not the first step for a cloud outage.

<a id="bluetooth-pilot-and-recovery"></a>

### Bluetooth connection problems

Check the affected [feature's support table](entities.md) before treating an
unsupported or equipment-dependent control as a connection fault.
Open [BLE status](entities/ble-status/README.md) or
[Cloud status](entities/cloud-status/README.md) to
distinguish an initial connection, a retry wait, intentional inactivity and a
blocked attempt. A retry wait is the value at the last update, not a live countdown.

If pairing reports that the connection only supports **20 bytes**, Bluetooth
setup has not confirmed enough capacity to communicate with the stove. The
integration waits for that capacity before checking the stove's identity. Local
Linux adapters also check the negotiated connection capacity when the initial
report stays at 20 bytes. A genuinely insufficient connection still fails safely.
Update Home Assistant and the adapter or proxy software, then retry pairing.

If setup fails while enabling Bluetooth notifications, download the logs from
**Settings → System → Logs**. The warning beginning **BLE notification setup
failed** includes the original exception and traceback without requiring debug
logging; a later cleanup message is not necessarily its cause.
For additional connection details, enable **debug logging** from the integration's
menu and reproduce one failed attempt. BLE failure details distinguish connection
setup, an unfinished send operation and an incomplete reply. When known, warnings
also explain which response or identity check failed.
Review logs for private details before sharing them.

Home Assistant's Bluetooth map shows received advertisements and their source,
not proof of an active stove connection. A confirmed pairing identifies the
stove by its Bluetooth address in the device registry; Home Assistant still
chooses the adapter or proxy. A stove that stops advertising while connected may
not appear in the map. Use **BLE status** and the Bluetooth **connection monitor**
to check connection progress and actual adapter/proxy allocations.

To restore normal operation, open the account's **Configure** action, select the
stove and save **Cloud only**. Alternatively, turn **Local Bluetooth connection**
off in Labs to save **Cloud only** for all paired stoves. Cloud can resume
after Bluetooth disconnects safely. For details, see
[the Labs setting](configuration.md#bluetooth-discovery-and-pairing-labs).

If Bluetooth cannot disconnect safely, Home Assistant may be unable to unload
or reload the integration. Resolve any Bluetooth adapter or proxy trouble first.
If Home Assistant still cannot reload the account, restart Home Assistant.
Retrying reload alone is not guaranteed to clear a failed disconnection.

If the problem continues, [download diagnostics](#collect-logs-and-diagnostics)
after the failure or transition. The [connection section](#read-a-diagnostics-report)
helps distinguish the saved mode from the actual connection.

#### Automatic retries and Cloud recovery

In **BLE only**, a failed previously working connection gets one prompt reconnect
after safe disconnection, if a usable Bluetooth path remains. Readings are
unavailable until the new connection succeeds. If that attempt fails, retries
wait **30, 60, 120, 240, then 300 seconds**, staying at **5 minutes** thereafter.
Initial connection failures start with a **30-second** wait.

Modes allowing Cloud prioritize Cloud fallback instead of that prompt reconnect.
Their BLE retries start after **30 seconds** and increase up to **5 minutes**.
Invalid or incomplete replies close the connection too. Each retry opens a fresh
connection and checks the stove's identity again. It never repeats a command.
An unexpected reply does not by itself mean your pairing has expired. After safe
disconnection, these reply errors use the normal automatic retry schedule.
Confirmed identity or authentication rejections still need attention rather than
repeated automatic attempts.

If an adapter or proxy disappears, Cloud fallback waits until Home Assistant
confirms the old Bluetooth connection is closed. A failed disconnect request
alone does not establish that the connection is still open or safely closed.

Once Cloud fallback is working, retries leave it running while Home Assistant
has no usable Bluetooth connection path, including an unavailable or busy proxy.
When a path appears ready, the integration pauses Cloud before trying Bluetooth.
That check does not reserve a connection or prove reachability, so the attempt
can still fail.
Warnings explain a new failure and whether fallback or retries are possible.
Successful reconnections appear at the informational logging level, included
when you [enable debug logging](#collect-logs-and-diagnostics).

A confirmed wrong stove, authentication rejection or unsupported connection
capability stops automatic attempts. Check the cause before reconsidering the
connection mode or Labs setting. Connection retries never resend a failed command.

In **Cloud with BLE failover**, missing or nonadvancing Cloud updates for about
**60 seconds** can trigger failover. During BLE operation, the integration
disconnects it every **5 minutes** and allows up to **60 seconds** for Cloud
recovery. Temperature readings can be unavailable during this check.

Cloud must report the stove connected and show two distinct updates newer than
the last pre-disconnection update. A successful request or unchanged reply does
not count as progress. If recovery is not established, BLE is tried again.

These are **provisional recovery assumptions**, not proof of fresh stove data.
Hardware tests may reveal longer upload delays or different reconnection behavior.

## Devices or entities are missing

Confirm that the device is linked to the account used in Home Assistant. Reload the integration if you added a stove to the account after setup.

After a restart during a Cloud outage, a previously paired stove using either
failover mode or BLE only can resume if enough verified setup information was
saved. Another Cloud-only stove on the same account being unready does not by
itself prevent this. A stove without enough saved information must wait for
Cloud recovery. Its controls become available when Cloud recovers.

For an individual entity, check whether it is disabled in the entity registry
and whether the feature applies to your model and operating mode.
[Date & time](entities/date-time/README.md) is intentionally disabled by default.
The [entity index](entities.md) links to a support table and model or equipment
conditions for each feature.

For absent controls, check the integration logs for missing model limits,
choices or installation information. [Older stove presets](entities/climate/README.md#availability)
also need a recognized firmware version. Power and a valid room target can
still be available without presets.

The integration does not expose every app feature. In particular, the
[Timer switch](entities/timer/README.md) does not provide schedule editing.
For HYDRO, a tank thermostat can support a target without a measured temperature.
See [HYDRO installation configuration](configuration.md#hydro-installation-configuration)
before treating a missing control or reading as a regression.

If you report an unsupported feature, include the stove model, the app screen showing the feature, and reviewed diagnostics. Do not include credentials, serial numbers, or network details in screenshots.

To find a disabled entity, open **Settings > Devices & services > Entities**,
filter by **Maestro MCZ**, and include disabled entities. Enable only what you
need. After a successful update, check again for newly eligible entities.
See [why entities differ](entities.md#why-entities-differ-between-stoves) for
the meaning of absent, unknown and unavailable.

### HYDRO water controls and probes

Use the [HYDRO installation table](configuration.md#hydro-installation-configuration)
to check whether your equipment supplies a target, a measured temperature or
both. A thermostat-only tank can have a target without a temperature reading.

If a target is visible but cannot be adjusted, check that its required current
readings and limits are available. [Heating water](entities/heating-water/README.md#availability)
also needs the stove's current maximum on BLE.
Each [water-control guide](entities.md#water-temperatures) lists the exact
requirements. [Pump running](entities/pump-running/README.md) instead needs a
known current pump output.

> [!WARNING]
> HYDRO installation configuration describes physical equipment. Do not change
> it to reveal entities in Home Assistant. Leave installation changes to your
> installer.

### Statistics and saved readings

For missing lifetime totals, request an entity refresh and check diagnostics for
the last statistics request. Totals arrive separately from live values.
After recovery, a saved total can return if its last request succeeded.
See [saved-total availability](entities.md#statistics-refresh-behavior).

For consumption, confirm that Cloud is active and that the reading represents
**yesterday**. Delayed publication can leave it missing even when other entities
work. The previous day's value can remain until 00:05.
Check [refresh schedules and disabled polling](configuration.md#polling-interval)
before expecting an immediate change, and the
[consumption guide](entities/yesterdays-consumption/README.md) for availability
and what the estimate means.

## Stove reports an alarm

1. Compare the stove's panel, [Alarm](entities/alarm/README.md) and
   [Current state](entities/current-state/README.md) to check the current
   indication. **Last alarm code** can remain after a fault has cleared.
2. Record the **exact code, message and stove model**. Use the
   [known alarm meanings](entities/last-alarm-code/README.md#known-alarm-meanings)
   as a short reference, then consult your model's manual. Codes can mean
   different things on different models. Do not convert a bare number into
   an A-code by assumption.
3. Follow the manual or your installer's guidance to address the cause.
   A translated description is not a diagnosis or permission to restart.
   Contact your installer or MCZ service if the cause is unclear.
4. Reset only after resolving the cause and only as the manual permits.
   [Alarm reset](entities/alarm-reset/README.md) requests a remote reset where
   available. Some alarms need intervention or a reset on the stove's panel.

> [!WARNING]
> Do not bypass safety devices or repeatedly reset an unexplained alarm.
> A code's inclusion in the reference does not mean it is remotely resettable.

**Current state** translates recognized alarm messages into Home Assistant's
language. [Last alarm code](entities/last-alarm-code/README.md#reading-the-code)
is historical and has different Cloud/BLE formats, so the two entities need not
display the same description.

## Current state is not translated

An unfamiliar Cloud state stays visible as reported by the stove. A missing-translation warning in **Settings > System > Logs** is not itself a stove fault.

Search [existing issues](https://github.com/Robbe-B/maestro_mcz/issues), then report the untranslated text, your stove model, and the warning if it has not been reported. Each distinct untranslated state is logged only once per account until the integration is reloaded. Review logs for private details before sharing them.

## A command is delayed or a value changes back

Allow time for [the stove's reported result](configuration.md#updates-and-response-time).
Then check the physical stove before sending the command again.

Cloud sign-in, readings and commands use up to three attempts for temporary
connection or server problems, with short, increasing waits. If the service
requests a longer wait, Home Assistant delays the next update.
Bluetooth does not repeat an uncertain command.

A command may reach the stove even when its confirmation is lost. Retrying can execute it more than once, including toggling power again. If a command reports an error or the result is unexpected, check the stove or the official app before sending another command. Home Assistant retries failed setup and continues scheduled updates after temporary connection problems.

If the problem is reproducible, record the exact control, operating mode, expected result, and what both Home Assistant and the app show.

## Collect logs and diagnostics

1. Open **Settings > Devices & services** and find **Maestro MCZ**.
2. Use the integration's menu to **Enable debug logging**, if available.
3. Reproduce the problem once.
4. **Disable debug logging** to finish the capture and download the log.
5. Use the account entry or device menu to **Download diagnostics**, preferably while the problem is present.

Menu placement can differ by Home Assistant version. The [Home Assistant troubleshooting guide](https://www.home-assistant.io/docs/configuration/troubleshooting/#debug-logs-and-diagnostics) explains the standard workflow.

> [!WARNING]
> Review every file and screenshot before sharing it. Diagnostics attempt to redact selected credentials and identifiers, but logs and other fields can still reveal private information. Remove usernames, passwords, tokens, stove identifiers, serial numbers, MAC addresses, Wi-Fi details, and identifying device names. Never assume a diagnostic download is fully anonymous.

If diagnostics cannot be downloaded, include the error and the relevant reviewed log excerpt rather than delaying the report.

### Read a diagnostics report

Each stove has the same sections, in this order:

| Section | What it explains |
|---|---|
| Identity and model | Which stove and supported controls the report describes |
| Connection | Selected mode, actual active path, recent switching decisions and experimental recovery assumptions |
| Cloud | Last Cloud replies, consumption and lifetime statistics |
| BLE | Actual direct connection, collected data blocks and supported decoded readings, counters and maintenance |

For example, during BLE failover the connection section can show **BLE** active
while the Cloud section still contains an older reply saying the stove was online.
That older reply is retained evidence, not the current connection indicator.
Missing information is shown as `null`, not a zero reading.

The connection section also retains the latest BLE failure's category, operation
stage and UTC time, even after recovery. This is one in-memory record per stove,
not a history. Reloading the integration or restarting Home Assistant clears it.
It contains no exception text or packet data. Current connection and retry fields
still describe the present state, not the retained failure.

Each Bluetooth update collects **Live values**, **Status** (Bluetooth state
registers, not the Cloud Status response), **Operational settings**,
**Standby delays** and **Status exchange**. The last supplies the clock reading.
Its other raw fields do not grant additional controls.
Supported readings are decoded. Remaining raw values are retained for diagnosis,
not exposed as additional sensors.
Ambient, exhaust and board temperatures and actual equipment speeds share the
Live values collection, without separate requests for each sensor.
If any requested block fails, the whole live update becomes unavailable.
Successfully collected blocks keep their own capture times in diagnostics.
A newer block does not make an older reading fresh.
An unknown BLE mode makes only Current mode unavailable. A warning is logged once
per distinct code, and diagnostics retain the original reading. No mode is guessed.
An unmapped status or alarm code makes only Current state unavailable.
Its original evidence stays in diagnostics. The
[Current state guide](entities/current-state/README.md#current-ble-limitations)
explains implemented M2 phases and unverified cross-connection equivalence.
Check the separate Alarm warning even while
Current state shows Cooling down.

The report's capture time is when you downloaded it. Individual BLE measurements
keep their own collection times. Cloud timestamps remain those reported by Cloud.
None of these alone guarantees that the stove supplied a fresh update.
Downloading diagnostics does not connect, refresh readings or change a mode.
Retained data is not a fresh measurement, a compatibility guarantee or support
for additional controls.

Older reports remain usable by the updated replay readers. New reports use a
separate file-format version, not the integration's version number. Shared reports
hide pairing identifiers and credentials. BLE replay needs an identity-bearing
private recording. A redacted report cannot safely verify which physical stove
its saved Bluetooth data belongs to.

## Report a problem

Search [existing issues](https://github.com/Robbe-B/maestro_mcz/issues) first, then use the [bug report template](https://github.com/Robbe-B/maestro_mcz/issues/new?template=bug_report.md).

Include your **Home Assistant version**, **integration version**, **installation method**, **stove model**, and steps to reproduce. Describe expected and actual behavior and record the connection mode and relevant connection indicators at the time.

Attach reviewed logs, diagnostics, and screenshots where helpful. For a new capability rather than a broken one, use the [feature request template](https://github.com/Robbe-B/maestro_mcz/issues/new?template=feature_request.md).

---

**Back to:** [Documentation home](README.md)
