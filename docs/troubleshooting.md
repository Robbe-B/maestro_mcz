# Troubleshooting

[Documentation home](README.md) | [Installation](installation.md) | [Entities and controls](entities.md)

Start by checking the official Maestro app. Comparing the same stove and account there helps separate a Home Assistant problem from a stove or cloud-service problem.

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
| Invalid authentication | Sign in to the official app with the same Maestro credentials; do not use Home Assistant or Wi-Fi credentials |
| Cannot connect | Check Home Assistant's internet access and whether the official app can reach the service |
| No stoves found | Confirm the stove is linked to that exact account and visible in the official app |
| Already configured | Open the existing account entry instead of adding it again |
| Unexpected error | Record the integration version, reproduce once, and collect the relevant logs |

If you changed your Maestro password, confirm that the new password works in the official app. When Home Assistant detects that the saved password no longer works, it asks you to sign in again.

1. Open **Settings > Devices & services** and find the **Maestro MCZ** account that needs attention.
2. Open the sign-in prompt and enter the current password for the account shown.
3. Submit the form. Home Assistant checks the password and reloads the integration.

Your account, devices, and entities are kept; you do not need to remove and re-add the integration. If the password is rejected, correct it and try again. A connection error means Home Assistant could not reach the service; check internet access and try again later.

## Entities are unavailable or values stop updating

Check **Integration to cloud connection** and **Stove to cloud connection**, then compare with the official app.

**Integration to stove BLE connection** reports the pilot's actual direct link,
not merely a saved pairing. Cloud only does not open an ongoing BLE connection.
For discovery and pairing, use the [Labs setting](configuration.md#bluetooth-discovery-and-pairing-labs).
Turning it off stops BLE but keeps saved details and the connection indicator.
See [pilot recovery](#bluetooth-pilot-and-recovery) before diagnosing unavailable
entities as a Cloud failure.

| Observation | Interpretation and next step |
|---|---|
| Cloud connection is off | Investigate Home Assistant's cloud access, authentication, and integration logs |
| Cloud is connected; device connection is off | Check the stove's network/cloud connection and its status in the official app |
| Device connection is unavailable | The integration may be unable to reach the cloud; do not infer stove connectivity from this alone |
| Both indicators are on, but values look old | They reflect the last reported state; compare values in the app, wait for a refresh, and collect logs if it persists |
| Only a fan is unavailable | Check whether the current operating mode exposes that fan's controls |

If one stove's update fails, its controls and readings become unavailable while other stoves on the account keep updating. They return automatically after a successful update. Sign-in problems and cloud-requested waiting periods can still affect the whole account.

After correcting a connection problem, try reloading the account entry from **Settings > Devices & services**. Reinstalling files is usually not the first step for a cloud outage.

### Bluetooth pilot and recovery

The pilot is experimental. With BLE connected, the standalone
**Ambient temperature**, **Exhaust temperature**, **Board temperature**,
**Auger screw speed**, **Exhaust fan speed** and **Current mode** sensors, limited
[Current state](entities/current-state/README.md) and the **Alarm** warning
and the [lifetime totals](entities.md#lifetime-statistics) and
[Next maintenance](entities/next-maintenance/README.md) countdown are supported,
along with [Motherboard firmware](entities/motherboard-firmware/README.md) and
[Active database](entities/active-database/README.md) and
[Panel firmware](entities/panel-firmware/README.md). The existing
[Start / stop](entities/start-stop/README.md) eco switch and
[Timer](entities/timer/README.md) saved-schedule switch also work on supported models,
as does the [Manual power](entities/manual-power/README.md) dropdown with model-declared levels.
Model-supported [AIR fans](entities/fans/README.md) and the
[HYDRO room fan](entities/room-fan/README.md) use the same existing fan controls.
Silent applies to all room fans and can make them unavailable until it is left;
fan commands for Auto, numbered speeds or Off clear it globally.
The existing [climate control](entities/climate/README.md) also supports Heat/Off,
room temperature, the model-selected target and presets. Its display follows
reported state, not just command acknowledgements. Unknown or stale power readings
prevent a power command. Schedule editing and water targets still
require Cloud. Information readings refresh on connection and hourly.
The existing [Tones](entities/tones/README.md) dropdown and the
[ambient](entities/ambient-negative-hysteresis/README.md) and
[eco start / stop](entities/start-stop-negative-hysteresis/README.md) hysteresis
controls also work when the model declares their choices and limits. Missing or
stale BLE readings make these controls unavailable; old Cloud values cannot
authorize a command.
The [ignition](entities/ignition-delay/README.md) and
[shutdown](entities/start-stop-shutdown-delay/README.md) standby delays also work
in whole seconds. BLE reads these two settings together in a separate small read
on each normal update; it does not display a requested value as confirmed before
readback. This is a narrow exception to the usual full-block reads.
Eligible [HYDRO temperature margins](entities.md#water-temperature-margins) and
[pump-on minimum temperature](entities/pump-minimum-temperature/README.md) also
work, using the existing normal updates without extra reads.
The existing [clock controls](entities.md#stove-clock) also work with complete
model-supported clock settings and fresh Bluetooth readback. They use Home
Assistant's timezone and do not synchronize automatically. If a clock command
fails, check the physical stove before retrying; an acknowledgment can be lost
after the command reaches it.
Other stove entities and consumption history are unavailable rather than
being kept on stale Cloud values. Cloud uploads and requests for that stove
pause, so the official app loses remote status and control too.

To restore normal operation, open the account's **Configure** action, select the
stove and save **Cloud only**. This works even with Labs off. Cloud can resume
after BLE disconnects safely; a cleanup failure prevents overlapping connections.
Turning Labs off alone leaves **BLE only** unavailable without Cloud fallback.
Existing explicit BLE preferences activate again when Labs is enabled.

If Bluetooth cannot disconnect safely, Home Assistant may be unable to unload
or reload the integration. Resolve any Bluetooth adapter or proxy trouble first.
If Home Assistant still cannot reload the account, restart Home Assistant.
Retrying reload alone is not guaranteed to clear a failed disconnection.

Cloud-first mode briefly disconnects BLE every five minutes to check for Cloud
recovery. Expect a possible temperature interruption of up to a minute during
each check. Recovery needs the Cloud to report the stove connected and two
distinct updates newer than the pre-disconnection update. Repeated unchanged
replies do not count. This timing and freshness check are assumptions awaiting
hardware tests, not guarantees. Retry waits grow from 30 seconds to five minutes.

The selected mode is the saved preference; the effective mode reflects Labs and
pairing eligibility. Neither replaces the actual connection indicators.
For testing, download diagnostics after a failure or transition. The export
contains already-cached connection decisions, timing and available BLE evidence;
it does not connect, probe, refresh readings or change the selected mode.
Recorded evidence is not a fresh measurement, a compatibility guarantee or
support for additional controls. Review identifiers and network details before
sharing it.

## Devices or entities are missing

Confirm that the device is linked to the account used in Home Assistant. Reload the integration if you added a stove to the account after setup.

After a restart during a Cloud outage, a previously paired stove using either
failover mode or BLE only can resume if enough verified setup information was
saved. Another Cloud-only stove on the same account being unready does not by
itself prevent this. A stove without enough saved information must wait for
Cloud recovery; its controls become available when Cloud recovers.

For an individual entity, check whether it is disabled in the entity registry
and whether the feature applies to your model and operating mode.
[Date & time](entities/date-time/README.md) is intentionally disabled by default.
The [entity index](entities.md) links to a support table and model or equipment
conditions for each feature. The BLE pilot supports the
[listed BLE observations, information and switches](entities.md#reading-the-support-tables),
not other readings or controls.

Controls need valid adjustment limits or choices from the stove. If these are
missing, the integration leaves the affected control out instead of guessing.
An older stove's climate presets also need a recognized firmware version;
power and a valid room target can still be available without presets.
Check the integration logs and include reviewed diagnostics when reporting this.

The integration does not expose every app feature. In particular, the
[Timer switch](entities/timer/README.md) does not provide schedule editing.
For HYDRO, a tank thermostat can support a target without a measured temperature;
see [HYDRO installation configuration](entities.md#hydro-installation-configuration)
before treating a missing control or reading as a regression.

If you report an unsupported feature, include the stove model, the app screen showing the feature, and reviewed diagnostics. Do not include credentials, serial numbers, or network details in screenshots.

To find a disabled entity, open **Settings > Devices & services > Entities**,
filter by **Maestro MCZ**, and include disabled entities. Enable only what you
need. Most live temperature and status sensors need a reading during setup:
if the reading first appears later, reload the integration. System information,
lifetime totals and yesterday's consumption can appear after a later
successful update without reloading.

### HYDRO water controls and probes

A **thermostat** reports heat demand; a **temperature probe** supplies a
measured temperature. Tank targets and hysteresis settings can therefore be
available without a separate tank-temperature sensor.

| M2 installation | Water targets and margins that can be offered | Tank-temperature reading |
|---|---|---|
| 1 / 2 | Heating water | No storage-tank reading; 2 is instantaneous hot water |
| 3 | Heating water and domestic hot water | Domestic tank thermostat: no measured tank temperature |
| 4 | Heating water and domestic hot water | Domestic tank probe |
| 5 | Heating water and buffer tank | Buffer thermostat: no measured buffer temperature |
| 6 | Heating water and buffer tank | Buffer probe |

The model must also provide the particular setting or reading; the installation
number alone does not guarantee every entity.

The existing HYDRO hysteresis numbers support experimental M2 BLE with their
normal 0.1-degree steps. Pump-on minimum temperature retains its one-degree step
and model requirements. Water targets remain Cloud-only.
If BLE starts with only saved model metadata, installation-dependent controls
stay deferred: the saved model does not contain confirmed equipment information.
Use **Cloud only** to obtain a live update before switching back to BLE.

For **M1**, heating water does not use this numbered table. Domestic and buffer
tanks need their respective input configured for a thermostat or probe;
measured tank temperatures need a probe. An unused or unknown input does not
establish support.

> [!WARNING]
> HYDRO installation configuration describes physical equipment. Do not change
> it to reveal entities in Home Assistant; leave installation changes to your
> installer.

### Statistics and saved readings

Cloud lifetime statistics refresh at startup and hourly, independently of live
controls. Yesterday's consumption refreshes at startup, at 00:05 in the stove's
timezone (or Home Assistant's when none is supplied), and hourly for corrections.
The old day's value can remain until 00:05. Turning off automatic polling
stops live updates and scheduled consumption requests; hourly Cloud lifetime
totals continue independently.

Manually refreshing an entity also requests available Cloud lifetime totals.
Slow totals arrive separately without holding up live readings or controls.

The [BLE pilot](#bluetooth-pilot-and-recovery) also pauses history and statistics
requests for the active BLE stove. Consumption remains unavailable until an
allowed Cloud path resumes. The supported lifetime totals instead use fresh
Bluetooth readings, in whole hours for operating time; stale or disconnected
readings become unavailable. Old Cloud totals are not presented as live BLE readings.

Saved readings can remain visible while the stove is offline. A cloud or
statistics/history request failure makes them unavailable; a statistics failure
does not interrupt live controls. Missing totals are **not zero**.

After recovery, a saved lifetime total can return if the last statistics
request succeeded. Consumption also has to represent **yesterday**: delayed
publication can leave it missing even when other entities work. See the
[consumption page](entities/yesterdays-consumption/README.md) for what this
estimate means.

## Stove reports an alarm

1. Compare the stove's panel, [Alarm](entities/alarm/README.md) and
   [Current state](entities/current-state/README.md) to check the current
   indication. **Last alarm code** can remain after a fault has cleared.
2. Record the **exact code, message and stove model**. Use the
   [known alarm meanings](entities/last-alarm-code/README.md#known-alarm-meanings)
   as a short reference, then consult your model's manual. Codes can mean
   different things on different models; do not convert a bare number into
   an A-code by assumption.
3. Follow the manual or your installer's guidance to address the cause.
   A translated description is not a diagnosis or permission to restart.
   Contact your installer or MCZ service if the cause is unclear.
4. Reset only after resolving the cause and only as the manual permits.
   [Alarm reset](entities/alarm-reset/README.md) requests a remote reset where
   available; some alarms need intervention or a reset on the stove's panel.

> [!WARNING]
> Do not bypass safety devices or repeatedly reset an unexplained alarm.
> A code's inclusion in the reference does not mean it is remotely resettable.

**Current state** translates recognized alarm messages into Home Assistant's
language. **Last alarm code** shows the stove's reported value without decoding
it, so the two entities need not display the same description.

## Current state is not translated

An unfamiliar state stays visible as reported by the stove. A missing-translation warning in **Settings > System > Logs** is not itself a stove fault.

Search [existing issues](https://github.com/Robbe-B/maestro_mcz/issues), then report the untranslated text, your stove model, and the warning if it has not been reported. Each distinct untranslated state is logged only once per account until the integration is reloaded. Review logs for private details before sharing them.

## A command is delayed or a value changes back

Commands travel through the Maestro cloud and updated values arrive separately. Allow several seconds for the post-command refreshes, and longer if the cloud or stove is slow.

Compare the result in the official app before repeatedly sending the same command. More frequent updates cannot eliminate cloud delay. See [updates and response time](configuration.md#updates-and-response-time).

Signing in, reading values and sending commands each use up to three attempts for temporary connection or server problems, with short, increasing waits. If the cloud asks for a longer wait, Home Assistant delays the next update instead.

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

Each Bluetooth update collects **Live values**, **Status** (Bluetooth state
registers, not the Cloud Status response), **Operational settings**,
**Standby delays** and **Status exchange**. The last supplies the clock reading;
its other raw fields do not grant additional controls.
[Supported BLE observations and lifetime totals](entities.md#reading-the-support-tables),
including the maintenance countdown, are interpreted;
the remaining raw values are retained for diagnosis, not exposed as additional sensors.
These reads are experimental and still need confirmation on physical stoves.
If any requested block fails, the whole live update becomes unavailable.
Successfully collected blocks keep their own capture times in diagnostics;
a newer block does not make an older reading fresh.
An unknown BLE mode makes only Current mode unavailable. A warning is logged once
per distinct code, and diagnostics retain the original reading; no mode is guessed.
An unmapped status or alarm code makes only Current state unavailable.
Its original evidence stays in diagnostics. BLE includes Standby and startup phases,
but not Cloud's hot/cold variants, power levels or special cleaning/shutdown labels.
Check the separate Alarm warning even while
Current state shows Cooling down.

The report's capture time is when you downloaded it. Individual BLE measurements
keep their own collection times; Cloud timestamps remain those reported by Cloud.
None of these alone guarantees that the stove supplied a fresh update.
Downloading diagnostics does not refresh readings or change a connection.

Older reports remain usable by the updated replay readers. New reports use a
separate file-format version, not the integration's version number. Shared reports
hide pairing identifiers and credentials. BLE replay needs an identity-bearing
private recording; a redacted report cannot safely verify which physical stove
its saved Bluetooth data belongs to.

## Report a problem

Search [existing issues](https://github.com/Robbe-B/maestro_mcz/issues) first, then use the [bug report template](https://github.com/Robbe-B/maestro_mcz/issues/new?template=bug_report.md).

Include your **Home Assistant version**, **integration version**, **installation method**, **stove model**, and the steps to reproduce. Describe expected and actual behavior, whether the same action works in the official app, and the two connection indicators at the time.

Attach reviewed logs, diagnostics, and screenshots where helpful. For a new capability rather than a broken one, use the [feature request template](https://github.com/Robbe-B/maestro_mcz/issues/new?template=feature_request.md).

---

**Back to:** [Documentation home](README.md)
