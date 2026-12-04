"""Compose per-entry clients, accounts, coordinators and Home Assistant platforms.

Own setup, unload and device-removal policy; field interpretation and entity
behavior belong to their respective adapters, not this composition root.
"""

from __future__ import annotations

import logging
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
    CONF_CONNECTION_PREFERENCE,
    CONF_STOVE_METADATA,
    DOMAIN,
    MOCKED_FOLDER,
    PREVIEW_BLE_PAIRING,
    BleConnectionPreference,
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
from .maestro.cloud.model_metadata import SavedModelError, SavedModelRequest
from .maestro.cloud.responses.stove_info import StoveInfo
from .maestro.cloud.stove import CloudStove
from .maestro.features.identity import StoveIdentity
from .model_cache import ModelCache

_LOGGER = logging.getLogger(__name__)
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
    cache = ModelCache(hass)
    associations = entry.data.get(CONF_BLE_ASSOCIATIONS, {})
    metadata = entry.data.get(CONF_STOVE_METADATA, {})
    ble_only_codes = {
        code
        for code, association in associations.items()
        if association.get(CONF_CONNECTION_PREFERENCE)
        == BleConnectionPreference.BLE_ONLY
    }
    ble_codes = {
        code
        for code, association in associations.items()
        if association.get(
            CONF_CONNECTION_PREFERENCE, BleConnectionPreference.CLOUD_ONLY
        )
        != BleConnectionPreference.CLOUD_ONLY
    }
    if mocked_folder is None and metadata and set(metadata) <= ble_only_codes:
        requests = []
        for code, saved in metadata.items():
            association = associations[code]
            if (
                not isinstance(saved, dict)
                or not {"name", "model_id", "sensor_set_type_id"} <= saved.keys()
                or any(
                    not isinstance(saved[key], str) or not saved[key].strip()
                    for key in ("name", "model_id", "sensor_set_type_id")
                )
                or association.get("serial_number") != code
                or association.get("model_id") != saved["model_id"]
                or association.get("sensor_set_type_id") != saved["sensor_set_type_id"]
            ):
                raise ConfigEntryNotReady("Saved BLE-only stove association is invalid")
            requests.append(
                SavedModelRequest(
                    StoveIdentity(code, saved["name"], None, serial_number=code),
                    saved["model_id"],
                    saved["sensor_set_type_id"],
                )
            )
        try:
            return await async_setup_saved_model_stoves(hass, entry, requests)
        except (SavedModelError, OSError) as error:
            raise ConfigEntryNotReady(
                f"BLE-only requires its validated saved model: {error}"
            ) from error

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
        on_model_fetched=(cache.async_save_model if mocked_folder is None else None),
    )
    bootstrap_error: (
        MaestroAuthenticationException | MaestroConnectionException | None
    ) = None
    try:
        await account.async_load_stoves()
    except (MaestroAuthenticationException, MaestroConnectionException) as exception:
        if not (metadata and ble_codes):
            if isinstance(exception, MaestroAuthenticationException):
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN, translation_key="account_invalid_auth"
                ) from exception
            raise ConfigEntryNotReady(
                translation_domain=DOMAIN,
                translation_key="account_cannot_connect",
                translation_placeholders={"error": str(exception)},
                retry_after=exception.retry_after,
            ) from exception
        # A mixed account must not make an explicit BLE path depend on HTTP.
        cached_stoves = []
        try:
            for code, saved in metadata.items():
                fields = {
                    "name",
                    "device_id",
                    "model_id",
                    "sensor_set_type_id",
                    "time_zone_iana",
                }
                if (
                    not isinstance(code, str)
                    or not code.strip()
                    or not isinstance(saved, dict)
                    or set(saved) != fields
                    or any(
                        not isinstance(saved[key], str) or not saved[key].strip()
                        for key in fields - {"time_zone_iana"}
                    )
                    or saved["time_zone_iana"] is not None
                    and not isinstance(saved["time_zone_iana"], str)
                ):
                    raise SavedModelError("Invalid cached account membership metadata")
                request = SavedModelRequest(
                    StoveIdentity(code, saved["name"], None),
                    saved["model_id"],
                    saved["sensor_set_type_id"],
                )
                cached_stove = CloudStove(
                    controller,
                    StoveInfo(
                        {
                            "Node": {
                                "Id": saved["device_id"],
                                "Name": saved["name"],
                                "UniqueCode": code,
                                "ModelId": saved["model_id"],
                                "SensorSetTypeId": saved["sensor_set_type_id"],
                                "TimezoneIANA": saved["time_zone_iana"],
                            },
                            "AccessControl": {},
                        }
                    ),
                )
                try:
                    definition = await cache.async_load_model(request)
                except (SavedModelError, OSError):
                    if code in ble_codes:
                        raise
                    _LOGGER.warning(
                        "Cloud stove '%s' has no validated cached model; waiting for Cloud",
                        saved["name"],
                    )
                else:
                    cached_stove.use_saved_model(definition)
                cached_stoves.append(cached_stove)
        except (SavedModelError, OSError) as error:
            raise ConfigEntryNotReady(
                f"Offline BLE startup requires validated saved metadata: {error}"
            ) from error
        account = MaestroAccount(controller, cached_stoves)
        bootstrap_error = exception
        _LOGGER.warning(
            "Using confirmed cached membership for BLE startup; Cloud remains unavailable: %s",
            exception,
        )

    if mocked_folder is None and associations:
        # Membership is metadata only; preserve it so a BLE-only restart needs no account HTTP.
        membership = {
            code: {
                "name": stove.Name,
                "model_id": stove.ModelId,
                "sensor_set_type_id": stove.SensorSetTypeId,
                "device_id": stove.Id,
                "time_zone_iana": stove.time_zone_iana,
            }
            for code, stove in account.stoves.items()
        }
        if entry.data.get(CONF_STOVE_METADATA) != membership:
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_STOVE_METADATA: membership}
            )
        for code in ble_only_codes & account.stoves.keys():
            bootstrap_stove = account.stoves[code]
            association = associations[code]
            if association.get("serial_number") != code:
                raise ConfigEntryNotReady("BLE-only saved physical identity is invalid")
            request = SavedModelRequest(
                bootstrap_stove.identity,
                bootstrap_stove.ModelId,
                bootstrap_stove.SensorSetTypeId,
            )
            try:
                saved_model = await cache.async_load_model(request)
            except (SavedModelError, OSError) as error:
                _LOGGER.warning(
                    "BLE-only metadata needs a live Cloud bootstrap: %s", error
                )
            else:
                bootstrap_stove.use_saved_model(saved_model)

    # 4. Schedule updates for this account.
    coordinator: MczAccountCoordinator = MczAccountCoordinator(
        hass,
        entry,
        name=entry.title,
        account=account,
    )
    if isinstance(bootstrap_error, MaestroAuthenticationException):
        coordinator.cloud_auth_failed = True
        entry.async_start_reauth(hass)
    elif bootstrap_error is not None and bootstrap_error.retry_after is not None:
        coordinator.cloud_retry_at = hass.loop.time() + bootstrap_error.retry_after

    # Publish ownership before any independently scheduled BLE work can start.
    entry.runtime_data = MczRuntimeData(account=account, coordinator=coordinator)

    # 5. Initialize stove models and fetch the first live readings.
    #    The models must be loaded before checking their generation below.
    await coordinator.async_config_entry_first_refresh()

    # 7. Create per-stove statistics coordinators without fetching their data yet.
    _prepare_cloud_statistics(hass, entry, controller)
    missing_models = {
        code for code, stove in account.stoves.items() if stove.Model is None
    }
    refreshing_platforms = False

    async def refresh_platforms() -> None:
        # Rebuild HA presentation only; keep the physical stove and BLE session owned.
        nonlocal refreshing_platforms
        try:
            if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
                _LOGGER.error(
                    "Could not rediscover recovered model controls; reload the integration"
                )
                return
            _prepare_cloud_statistics(hass, entry, controller)
            await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        finally:
            refreshing_platforms = False
            models_updated()

    @callback
    def models_updated() -> None:
        nonlocal refreshing_platforms
        if refreshing_platforms or entry.state is not ConfigEntryState.LOADED:
            return
        recovered = {
            code for code in missing_models if account.stoves[code].Model is not None
        }
        if recovered:
            missing_models.difference_update(recovered)
            refreshing_platforms = True
            entry.async_create_background_task(
                hass, refresh_platforms(), name="Discover recovered stove controls"
            )

    if missing_models:
        entry.async_on_unload(coordinator.async_add_listener(models_updated))

    # 8. Set up the entity platforms.
    #    Sensor setup starts the statistics coordinators' refreshes in the background.
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coordinator.async_setup_transports()
    return True


def _prepare_cloud_statistics(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    controller: MaestroControllerInterface,
) -> None:
    """Prepare independently scheduled statistics once a stove's model is known."""
    coordinator = entry.runtime_data.coordinator
    for stove in coordinator.stoves.values():
        cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
        if cloud_stove.Model is None:
            continue
        # 7.1. Create a counters coordinator for both M1 and M2+ stoves.
        if stove.UniqueCode not in coordinator.counters_coordinators:
            coordinator.counters_coordinators[stove.UniqueCode] = (
                MczCountersCoordinator(hass, entry, controller, cloud_stove)
            )
        # 7.2. Create a consumption coordinator for M2+ only; skip it for M1.
        if cloud_stove.model_generation is StoveGeneration.M1:
            continue
        if stove.UniqueCode not in coordinator.consumption_coordinators:
            coordinator.consumption_coordinators[stove.UniqueCode] = (
                MczConsumptionCoordinator(hass, entry, controller, cloud_stove)
            )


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
    entry.runtime_data = MczRuntimeData(account=None, coordinator=coordinator)
    await coordinator.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await coordinator.async_setup_transports()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MczConfigEntry) -> bool:
    """Unload a config entry."""
    if not await entry.runtime_data.coordinator.async_stop_transports():
        return False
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
