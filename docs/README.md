# Maestro MCZ documentation

**From installation to everyday control.**

Bring a stove linked to your Maestro account into Home Assistant. These guides explain how to install the integration, understand its controls, and find the right information when something goes wrong.

[Repository home](../README.md) | [Install now](installation.md) | [Get help](troubleshooting.md)

## Start here

| Your goal | Read this |
|---|---|
| Add Maestro MCZ to Home Assistant | [Installation](installation.md) |
| Connect an account, choose a connection mode or change the update interval | [Configuration](configuration.md) |
| Understand a control or find a missing entity | [Entities and controls](entities.md) |
| Fix a problem or gather a useful bug report | [Troubleshooting](troubleshooting.md) |
| Suggest or make a correction to these guides | [Maintaining the documentation](maintaining-docs.md) |

## Before you begin

Initial account, model and stove-identity setup requires the Maestro cloud.
First confirm that you can sign in to the official Maestro app and see your stove online.

<p>
  <img src="app_icon.png" alt="Maestro app icon" width="72" height="72">
  <img src="old_app_icon.png" alt="Earlier Maestro app icon" width="72" height="72">
</p>

The icons above help you recognize the Maestro app. An icon alone does not mean your stove is supported.

## How the connection works

```text
Default:       Home Assistant  <-->  Maestro cloud service  <-->  Your stove
Optional M2:   Home Assistant  <------------ BLE ------------>  Your stove
```

By default, Home Assistant retrieves data and sends supported commands through the
Maestro cloud. Optional BLE modes use a direct connection for the
[supported local readings and controls](entities.md#reading-the-support-tables);
Cloud access for that stove pauses while BLE is active. The integration provides
separate [connection indicators](entities.md#connectivity-and-alarms).

> [!NOTE]
> Optional experimental M2 BLE requires Labs opt-in and verified pairing; it does
> not provide fully offline setup. Read the shared [BLE support and limits](configuration.md#ble-support-and-limits)
> before choosing a connection mode. See [Configuration](configuration.md#polling-interval)
> for polling intervals.

## What to expect

Available controls and settings depend on your stove model, operating mode, and accessories. Not every example in these guides will be available for your stove.

Cloud updates are not instantaneous. After changing a setting, allow time for the stove and cloud to report the new value. The [configuration guide](configuration.md#updates-and-response-time) explains this behavior.

---

**Next:** [Install Maestro MCZ](installation.md)
