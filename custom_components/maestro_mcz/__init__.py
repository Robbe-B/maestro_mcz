"""Compose per-entry clients, accounts, coordinators and Home Assistant platforms.

Own setup, unload and device-removal policy; field interpretation and entity
behavior belong to their respective adapters, not this composition root.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from types import MappingProxyType

from homeassistant.components.labs import (
    EventLabsUpdatedData,
    async_is_preview_feature_enabled,
    async_subscribe_preview_feature,
)
from homeassistant.config_entries import (
    SOURCE_IMPORT,
    ConfigEntryState,
    ConfigFlowContext,
)
from homeassistant.const import (
    CONF_HOST,
    CONF_PASSWORD,
    CONF_USERNAME,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    ConfigEntryNotReady,
    HomeAssistantError,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntry
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_BLE_ASSOCIATIONS,
    DOMAIN,
    MOCKED_FOLDER,
    PREVIEW_BLE_PAIRING,
)
from .coordinator import (
    MczAccountCoordinator,
    MczConfigEntry,
    MczConsumptionCoordinator,
    MczCountersCoordinator,
    MczRuntimeData,
)
from .maestro.cloud.account import MaestroAccount
from .maestro.cloud.binding_types import StoveGeneration
from .maestro.cloud.controller.controller import (
    MaestroAuthenticationException,
    MaestroConnectionException,
    MaestroController,
)
from .maestro.cloud.controller.controller_interface import MaestroControllerInterface
from .maestro.cloud.controller.mocked_controller import MockedController
from .maestro.cloud.model_metadata import SavedModelRequest
from .model_cache import ModelCache

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.DATETIME,
    Platform.FAN,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.WATER_HEATER,
]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the integration from code."""

    async def preview_toggled(event_data: EventLabsUpdatedData) -> None:
        if event_data["enabled"]:
            _async_rediscover_ble_preview(hass)

    unsubscribe = async_subscribe_preview_feature(
        hass, DOMAIN, PREVIEW_BLE_PAIRING, preview_toggled
    )
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, lambda _: unsubscribe())
    _async_rediscover_ble_preview(hass)

    # create a new hub when there are mocked files
    mocked_folder = await _has_mocked_folder(hass)

    if mocked_folder is not None:
        hass.async_create_task(
            hass.config_entries.flow.async_init(
                DOMAIN,  # Required: specifies which integration's flow to trigger
                context=ConfigFlowContext(source=SOURCE_IMPORT),
                data={
                    MOCKED_FOLDER: mocked_folder,
                    CONF_HOST: "MockedHost",
                    CONF_USERNAME: "DummyUsername",
                    CONF_PASSWORD: "DummyPassword",
                },
            )
        )
    return True


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
) -> bool:
    """Set up maestro_mcz from a config entry."""

    # 1. Read the optional folder containing saved diagnostics.
    mocked_folder = entry.data.get(MOCKED_FOLDER, None)

    # 2. Use the live Cloud controller or the mocked controller for saved diagnostics.
    controller: MaestroControllerInterface
    if mocked_folder is None:
        session = async_get_clientsession(hass)
        controller = MaestroController(
            session,
            entry.data[CONF_USERNAME],
            entry.data[CONF_PASSWORD],
        )
    else:
        controller = MockedController(mocked_folder)

    # 3. Load one independent account and its linked stoves.
    account = MaestroAccount(
        controller,
        mocked=mocked_folder is not None,
        on_model_fetched=(
            ModelCache(hass).async_save_model if mocked_folder is None else None
        ),
    )
    try:
        await account.async_load_stoves()
    except MaestroAuthenticationException as exception:
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN,
            translation_key="account_invalid_auth",
        ) from exception
    except MaestroConnectionException as exception:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="account_cannot_connect",
            translation_placeholders={"error": str(exception)},
            retry_after=exception.retry_after,
        ) from exception

    # 4. Schedule updates for this account.
    coordinator: MczAccountCoordinator = MczAccountCoordinator(
        hass,
        entry,
        name=entry.title,
        account=account,
    )

    # 5. Initialize stove models and fetch the first live readings.
    #    The models must be loaded before checking their generation below.
    await coordinator.async_config_entry_first_refresh()

    # 6. Store domain ownership separately from the polling lifecycle.
    entry.runtime_data = MczRuntimeData(account=account, coordinator=coordinator)

    # 7. Create per-stove statistics coordinators without fetching their data yet.
    for stove in coordinator.stoves.values():
        cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
        # 7.1. Create a counters coordinator for both M1 and M2+ stoves.
        coordinator.counters_coordinators[stove.UniqueCode] = MczCountersCoordinator(
            hass, entry, controller, cloud_stove
        )
        # 7.2. Create a consumption coordinator for M2+ only; skip it for M1.
        if cloud_stove.model_generation is StoveGeneration.M1:
            continue
        coordinator.consumption_coordinators[stove.UniqueCode] = (
            MczConsumptionCoordinator(hass, entry, controller, cloud_stove)
        )

    # 8. Set up the entity platforms.
    #    Sensor setup starts the statistics coordinators' refreshes in the background.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_setup_saved_model_stoves(
    hass: HomeAssistant, entry: MczConfigEntry, requests: Sequence[SavedModelRequest]
) -> bool:
    """Create entities for explicitly associated stoves without starting any transport.

    This composition boundary is available to future BLE setup. It adds no
    onboarding mode and does not restore Cloud responses or saved observations.
    """
    cache = ModelCache(hass)
    saved_models = [await cache.async_load_model(request) for request in requests]
    coordinator = MczAccountCoordinator(
        hass, entry, name=entry.title, account=None, saved_models=saved_models
    )
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = MczRuntimeData(account=None, coordinator=coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MczConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


@callback
def _async_rediscover_ble_preview(hass: HomeAssistant) -> None:
    """Reconsider matching cached advertisements without starting Bluetooth."""
    if (
        not async_is_preview_feature_enabled(hass, DOMAIN, PREVIEW_BLE_PAIRING)
        or "bluetooth" not in hass.config.components
    ):
        return
    from homeassistant.components import bluetooth

    _async_rediscover_ble_addresses(
        hass,
        {
            info.address
            for info in bluetooth.async_discovered_service_info(hass, connectable=True)
            if info.name.startswith("MCZ_EP")
        },
    )


@callback
def _async_rediscover_ble_addresses(hass: HomeAssistant, addresses: set[str]) -> None:
    """Release only removed links, using an already running Bluetooth manager."""
    if (
        not async_is_preview_feature_enabled(hass, DOMAIN, PREVIEW_BLE_PAIRING)
        or "bluetooth" not in hass.config.components
    ):
        return
    retained = {
        association["address"].upper()
        for entry in hass.config_entries.async_entries(DOMAIN)
        for association in entry.data.get(CONF_BLE_ASSOCIATIONS, {}).values()
    }
    if not (addresses := addresses - retained):
        return
    from homeassistant.components import bluetooth

    for address in addresses:
        bluetooth.async_rediscover_address(hass, address)


async def async_remove_entry(hass: HomeAssistant, entry: MczConfigEntry) -> None:
    """Rediscover links saved before HA discovery keys were recorded."""
    if entry.source == SOURCE_IMPORT or MOCKED_FOLDER in entry.data:
        return
    native_addresses = {
        key.key.upper()
        for key in entry.discovery_keys.get("bluetooth", ())
        if key.version == 1 and isinstance(key.key, str)
    }
    addresses = {
        association["address"].upper()
        for association in entry.data.get(CONF_BLE_ASSOCIATIONS, {}).values()
    }
    _async_rediscover_ble_addresses(hass, addresses - native_addresses)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: MczConfigEntry, device_entry: DeviceEntry
) -> bool:
    """Allow manual removal only after confirming the stove is no longer linked."""
    identifiers = {
        identifier
        for domain, identifier in device_entry.identifiers
        if domain == DOMAIN
    }
    if not identifiers:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="device_removal_cannot_verify",
        )

    mocked = entry.data.get(MOCKED_FOLDER) is not None
    if mocked:
        if entry.state is not ConfigEntryState.LOADED:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="device_removal_cannot_verify",
            )
        account = entry.runtime_data.account
    else:
        account = (
            entry.runtime_data.account
            if entry.state is ConfigEntryState.LOADED
            else MaestroAccount(
                MaestroController(
                    async_get_clientsession(hass),
                    entry.data[CONF_USERNAME],
                    entry.data[CONF_PASSWORD],
                )
            )
        )
    if account is None:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="device_removal_cannot_verify",
        )
    try:
        linked = await account.async_has_linked_stove(identifiers)
    except MaestroAuthenticationException as err:
        entry.async_start_reauth(hass)
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="account_invalid_auth",
        ) from err
    except (MaestroConnectionException, TypeError, ValueError) as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="device_removal_cannot_verify",
        ) from err

    if linked:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key=(
                "device_removal_replay_linked"
                if mocked
                else "device_removal_still_linked"
            ),
        )
    associations = entry.data.get(CONF_BLE_ASSOCIATIONS, {})
    removed_addresses = {
        association["address"].upper()
        for code, association in associations.items()
        if code in identifiers
    }
    if removed_addresses:
        remaining = {
            code: association
            for code, association in associations.items()
            if code not in identifiers
        }
        released_addresses = removed_addresses - {
            association["address"].upper() for association in remaining.values()
        }
        discovery_keys = MappingProxyType(
            {
                domain: tuple(
                    key
                    for key in keys
                    if not (
                        domain == "bluetooth"
                        and key.version == 1
                        and isinstance(key.key, str)
                        and key.key.upper() in released_addresses
                    )
                )
                for domain, keys in entry.discovery_keys.items()
            }
        )
        hass.config_entries.async_update_entry(
            entry,
            data={**entry.data, CONF_BLE_ASSOCIATIONS: remaining},
            discovery_keys=discovery_keys,
        )
        if not mocked:
            # The device registry removes the device after this hook returns.
            hass.loop.call_soon(
                _async_rediscover_ble_addresses, hass, released_addresses
            )
    hass.config_entries.async_schedule_reload(entry.entry_id)
    return True


async def _has_mocked_folder(hass: HomeAssistant) -> str | None:
    """Check if there is a mocked folder."""
    mocked_folder = Path("config/custom_components/maestro_mcz/mocked")
    if await hass.async_add_executor_job(mocked_folder.is_dir):
        return str(mocked_folder)
    return None
