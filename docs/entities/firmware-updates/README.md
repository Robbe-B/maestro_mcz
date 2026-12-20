# Firmware updates

[Entities and controls](../../entities.md)

**Board firmware** and **Panel firmware** are read-only Home Assistant update
entities for supported M2 AIR and HYDRO stoves. Each shows its Cloud-reported
installed version and latest candidate, with release information when provided.
These are separate from the existing firmware diagnostic sensors; the panel
update does not use the connection-module version reported by that sensor.

![Board and Panel firmware update entities, with an available update and an up-to-date component](overview.png)

Home Assistant default dark-theme examples use sample data, not real-device
firmware versions.

## Checking versions

The integration checks firmware information on initial Cloud setup and daily,
independently of ordinary stove polling. Refreshing an update entity requests
another check. An update is reported when the service's latest version differs
from the installed version; the integration does not interpret version numbers
as dates or assume they follow a standard numbering scheme.

When a complete, recognized Cloud candidate list omits a component whose
installed version is known, that component has **no available update**.
Home Assistant displays the installed version as both versions to represent
that result, not as a separately reported Cloud candidate. Diagnostics keeps
the absent candidate and identifies this derived display value.

Release descriptions use the service's translated text, with its English
fallback. Missing descriptions stay empty. **Release number** is the service's
release identifier, not a release date. **Last successful update** records when
the information was retrieved, not when firmware was installed.

![Board firmware details showing installed and latest versions and release information without an Install action](details.png)

**Skip** dismisses that candidate in Home Assistant; it does not change the stove.

## Support and limits

| Generation | Cloud | BLE |
|---|---|---|
| M1 | ❌ | ❌ |
| M2 | ✅ | ❌ |

The model must positively identify M2, and the service must report the component.
An unknown installed version, failed firmware checks and an inactive Cloud path
make the entity unavailable. Unrecognized candidate groups or a supplied component
with a missing version leave update status unknown, not up-to-date. The installed
version remains available in the entity's `installed_version` state attribute.
Saved models and diagnostics recordings do not supply a
firmware catalogue. BLE remains an experimental pilot and does not check firmware.

![Board firmware showing installed version and up-to-date status after confirmed no applicable update](no-update.png)

This default dark-theme example uses sample data. For ambiguous **Unknown**
update status, Home Assistant hides the version table; the installed version
remains in Developer tools state attributes and integration diagnostics.

There is **no Install action** in Home Assistant. Checking versions here never
starts an update or requests installation confirmation.

## Investigating an unavailable component

Refresh the entity, then download the integration diagnostics. The Cloud
firmware section includes each component's cached versions, availability reason,
last check result and successful capture time. A failed check keeps older values
but does not make them current. Missing firmware versions are not replaced by
the separate firmware diagnostic sensors.
The latest-response records preserve component names exactly, including unknown
groups, so a missing candidate can be distinguished from an unrecognized name.
Record counts and any truncation are explicit; retained responses are marked stale
after a failed check or while Cloud is inactive.
