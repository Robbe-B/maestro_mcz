# Installation

[Documentation home](README.md) | [Configuration](configuration.md) | [Troubleshooting](troubleshooting.md)

Installing the integration files and connecting your Maestro account are separate steps. Follow the method for your Home Assistant version, then complete account setup.

## Prerequisites

| Requirement | What to check |
|---|---|
| Home Assistant | Version **2026.11.0 or newer** |
| Maestro account | You can sign in to the official app with your username and password |
| Stove | Already linked to that account and online in the official app |
| Connectivity | Both Home Assistant and the stove can reach the Maestro cloud service |
| Installation access | Administrator access to Marketplace or the configuration directory for manual installation |

Complete a new stove's initial Wi-Fi setup and account linking before starting here.

There is no verified, exhaustive stove-model compatibility list in this project. A cloud-linked stove is a prerequisite, not a guarantee that every feature is supported. See [model-dependent features](entities.md#why-entities-differ-between-stoves).

## Choose an installation method

| Your Home Assistant version | Recommended method |
|---|---|
| 2026.11 or newer | [Built-in Marketplace](#install-with-marketplace) |
| Any supported version, without a download manager | [Manual installation](#install-manually) |

Starting with Home Assistant 2026.11, Marketplace replaces the separate HACS integration. Existing HACS downloads and custom repositories carry over. Do not install HACS separately on those versions. See [HACS and Marketplace](https://www.hacs.xyz/docs/marketplace/).

## Install with Marketplace

For **Home Assistant 2026.11 or newer**:

[![Open the Maestro MCZ repository in Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Robbe-B&repository=maestro_mcz&category=integration)

1. Go to **Settings > Marketplace** as an administrator and accept the community-content notice if prompted.
2. Select **Add from link**, enter `https://github.com/Robbe-B/maestro_mcz`, and select **Add**. Connect GitHub if prompted.
3. If asked for a content type, choose **Integration**.
4. Open the added repository, select **Install**, and confirm the version.
5. Follow any restart prompt, then continue with [Add your account](#add-your-account). If the setup dialog opens automatically, use that dialog.

The button above opens the repository in Home Assistant. It does not install or configure the integration automatically. If it does not work, follow the Marketplace steps above or use the repository URL directly.

See the [Marketplace custom repository guide](https://www.home-assistant.io/integrations/marketplace/#custom-repositories) if the repository cannot be added.

## Install manually

Use this method if you do not use Marketplace. You will need to install future updates manually too.

1. Download **maestro_mcz.zip** for the version you want from [Releases](https://github.com/Robbe-B/maestro_mcz/releases). Prefer the latest stable release unless you intentionally want to test a pre-release.
2. Extract the archive into a folder named `maestro_mcz`. The files, including `manifest.json`, should sit directly inside that folder.
3. Locate your [Home Assistant configuration directory](https://www.home-assistant.io/docs/configuration/) - the folder containing `configuration.yaml`.
4. Create `custom_components` there if needed. Copy the complete `maestro_mcz` folder into it, including all subfolders and assets.
5. Restart Home Assistant, then continue with [Add your account](#add-your-account).

The installed layout should look like this:

```text
<Home Assistant configuration directory>
|-- configuration.yaml
`-- custom_components
    `-- maestro_mcz
        |-- __init__.py
        |-- manifest.json
        |-- config_flow.py
        |-- maestro/
        `-- ...all other integration files and folders
```

> [!IMPORTANT]
> Copy the integration folder, not the whole repository. Avoid an extra nested `maestro_mcz` directory, and do not install the tests or documentation into Home Assistant.

For older releases without **maestro_mcz.zip**, download the source archive and use the `custom_components/maestro_mcz` folder inside it. GitHub's **Source code** downloads and direct branch downloads keep the version stored in the repository. Only **maestro_mcz.zip** receives the published release version.

## Add your account

1. Go to **Settings > Devices & services**.
2. Select **Add integration**, search for **Maestro MCZ**, and select it.
3. Enter your **Maestro account** username and password, not your Home Assistant credentials or Wi-Fi password.
4. Complete the dialog and open the integration to inspect the discovered stove devices and entities.

Add each Maestro account only once. All stoves linked to it share that account
entry in Home Assistant.

![Home Assistant's Add integration dialog showing Maestro MCZ](add_integration.png)

The appearance of the dialog may differ between Home Assistant versions.

Configuration is through the Home Assistant interface. You do not need to add a `maestro_mcz:` section to `configuration.yaml`.

If setup fails, use the [setup troubleshooting steps](troubleshooting.md#setup-or-sign-in-fails) before removing or reinstalling anything.

## Update

Make a Home Assistant backup and read the [release notes](https://github.com/Robbe-B/maestro_mcz/releases) before updating.

**Marketplace installation:** use **Settings > Updates** or the repository's Marketplace page to install the update, then restart Home Assistant.

**Manual installation:** follow the [manual installation steps](#install-manually) for the desired release, replacing the installed `maestro_mcz` folder with the complete downloaded folder, then restart Home Assistant. Do not mix files from different releases.

Keep pre-releases for deliberate testing. Documentation on `main` can describe changes that are not in your installed stable release.

## Remove

To stop using the integration, remove its entry under **Settings > Devices & services** first. Then uninstall the downloaded integration through Marketplace, or delete only its `custom_components/maestro_mcz` folder for a manual installation, and restart Home Assistant.

Removing the integration from Home Assistant does not unlink the stove from your Maestro account. Review any dashboards or automations that referenced its entities.

---

**Next:** [Account setup and update schedules](configuration.md)
