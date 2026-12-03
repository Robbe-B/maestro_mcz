"""Independent coordinators for live data, consumption history, and statistics."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta, tzinfo
from functools import partial

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BLE_ASSOCIATIONS,
    DEFAULT_POLLING_INTERVAL,
    DOMAIN,
    MOCKED_FOLDER,
)
from .device import get_device_info
from .maestro.cloud.account import MaestroAccount
from .maestro.cloud.controller.controller import (
    MaestroAuthenticationException,
    MaestroConnectionException,
)
from .maestro.cloud.controller.controller_interface import MaestroControllerInterface
from .maestro.cloud.counters import resolve_counters
from .maestro.cloud.model_features import decode_model_features, get_cloud_features
from .maestro.cloud.model_matching import BleModelEligibility, get_ble_model_eligibility
from .maestro.cloud.model_metadata import SavedModelDefinition, SavedModelError
from .maestro.cloud.responses.counters import Counters
from .maestro.cloud.stove import CloudStove
from .maestro.connection import TransportConnectionStatus
from .maestro.features.errors import FeatureUnavailable
from .maestro.stove import MaestroStove

_LOGGER = logging.getLogger(__name__)
CONSUMPTION_UPDATE_INTERVAL = timedelta(hours=1)
COUNTERS_UPDATE_INTERVAL = timedelta(hours=1)


def _create_stove(
    cloud_stove: CloudStove, ble_associated: Callable[[], bool]
) -> MaestroStove:
    """Inject Cloud-resolved operations below the physical stove's generic boundary."""
    return MaestroStove(
        lambda: cloud_stove.identity,
        lambda: cloud_stove.is_connected,
        cloud=TransportConnectionStatus(
            configured=lambda: True,
            connected=lambda: cloud_stove.is_connected,
            service_connected=lambda: cloud_stove.is_integration_connected_to_cloud,
            stove_connected=lambda: cloud_stove.is_stove_connected_to_cloud,
        ),
        ble=TransportConnectionStatus(configured=ble_associated),
        features=get_cloud_features(cloud_stove, lambda: dt_util.DEFAULT_TIME_ZONE),
    )


def _create_saved_model_stove(saved: SavedModelDefinition) -> MaestroStove:
    """Keep confirmed identity and model name without implying a connection."""
    identity = replace(saved.request.identity, model_name=saved.model.model_name)
    return MaestroStove(
        lambda: identity,
        lambda: False,
        features=decode_model_features(
            saved.model, saved.request.sensor_set_type_id
        ).features,
    )


@dataclass(frozen=True)
class MczRuntimeData:
    """Keep the optional Cloud account separate from the entry's HA lifecycle."""

    account: MaestroAccount | None
    coordinator: MczAccountCoordinator


type MczConfigEntry = ConfigEntry[MczRuntimeData]


class MczAccountCoordinator(DataUpdateCoordinator[None]):
    """Schedule account refreshes and adapt service failures to HA's lifecycle.

    MaestroAccount owns the stoves and their caches; this coordinator owns live
    polling, delayed post-command refreshes and device-registry synchronization.
    Field interpretation and entity presentation belong outside this class.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: MczConfigEntry,
        name: str,
        account: MaestroAccount | None,
        *,
        saved_models: Sequence[SavedModelDefinition] = (),
    ) -> None:
        """Initialize coordinator."""
        super().__init__(
            hass=hass,
            logger=_LOGGER,
            config_entry=config_entry,
            name=name,
            update_interval=(
                timedelta(seconds=DEFAULT_POLLING_INTERVAL)
                if account is not None
                else None
            ),
        )
        self._account = account
        self._stoves: dict[str, MaestroStove] = {}
        self._cloud_stoves: dict[str, CloudStove] = {}
        self.saved_models = {
            saved.request.identity.unique_code: saved for saved in saved_models
        }
        if len(self.saved_models) != len(saved_models):
            raise SavedModelError("Multiple saved models were supplied for one stove")
        for code, saved in self.saved_models.items():
            if self.has_cloud_stove(code):
                continue
            self._stoves[code] = _create_saved_model_stove(saved)
        self.consumption_coordinators: dict[str, MczConsumptionCoordinator] = {}
        self.counters_coordinators: dict[str, MczCountersCoordinator] = {}
        self._command_refresh_task: asyncio.Task[None] | None = None
        self._commands_stopped = False

    def _has_ble_association(self, stove: CloudStove) -> bool:
        """Require saved physical/model confirmation for this live Cloud stove."""
        entry = self.config_entry
        if (
            entry is None
            or MOCKED_FOLDER in entry.data
            or not self.has_cloud_stove(stove.UniqueCode)
        ):
            return False
        association = entry.data.get(CONF_BLE_ASSOCIATIONS, {}).get(stove.UniqueCode)
        if not association:
            return False
        return (
            get_ble_model_eligibility(stove.Model, stove.ModelId, stove.SensorSetTypeId)
            is BleModelEligibility.CONFIRMED
            and bool(association.get("address"))
            and association.get("serial_number") == stove.UniqueCode
            and association.get("model_id") == stove.ModelId
            and association.get("sensor_set_type_id") == stove.SensorSetTypeId
        )

    async def _async_setup(self) -> None:
        """Set up the coordinator."""
        if not self.stoves:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="account_no_stoves",
            )
        if self._account is None:
            return
        try:
            await self._account.async_initialize()
            _ = self.stoves
        except MaestroAuthenticationException as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="account_invalid_auth",
            ) from err
        except MaestroConnectionException as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="account_cannot_connect",
                translation_placeholders={"error": str(err)},
                retry_after=err.retry_after,
            ) from err

    async def _async_update_data(self) -> None:
        """Fetch data from API endpoint."""
        if not self.stoves:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="account_no_stoves",
            )
        if self._account is None:
            return

        try:
            await self._account.async_refresh()
            _ = self.stoves
        except MaestroAuthenticationException as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="account_invalid_auth",
            ) from err
        except MaestroConnectionException as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="account_cannot_connect",
                translation_placeholders={"error": str(err)},
                retry_after=err.retry_after,
            ) from err

        assert self.config_entry is not None
        registry = dr.async_get(self.hass)
        for stove in self.stoves.values():
            if not self.has_cloud_stove(stove.UniqueCode):
                continue
            device = registry.async_get_device_by_identifier(
                (DOMAIN, stove.UniqueCode), self.config_entry.entry_id
            )
            if device is not None:
                device_info = get_device_info(stove)
                registry.async_update_device(
                    device.id,
                    serial_number=device_info.serial_number,
                    sw_version=device_info.sw_version,
                )

    async def update_data_after_set(self) -> None:
        """Share the existing delayed refresh sequence across overlapping commands."""
        if self._commands_stopped:
            return
        if self._command_refresh_task is None:
            assert self.config_entry is not None
            self._command_refresh_task = self.config_entry.async_create_background_task(
                self.hass,
                self._async_refresh_after_set(),
                name=f"{self.name} post-command refresh",
                eager_start=False,
            )
        # Cancelling one service caller must not cancel another caller's refreshes.
        await asyncio.shield(self._command_refresh_task)

    @contextmanager
    def command_errors(self) -> Iterator[None]:
        """Translate domain failures and request reauthentication at the HA boundary."""
        try:
            yield
        except FeatureUnavailable as error:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="feature_unavailable"
            ) from error
        except MaestroAuthenticationException as error:
            assert self.config_entry is not None
            self.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="command_invalid_auth"
            ) from error
        except MaestroConnectionException as error:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_cannot_connect",
                translation_placeholders={"error": str(error)},
            ) from error

    async def _async_refresh_after_set(self) -> None:
        """Allow the cloud to propagate a change before each of the two reads."""
        try:
            await asyncio.sleep(3)
            await self.async_refresh()
            await asyncio.sleep(3)
            await self.async_refresh()
        finally:
            self._command_refresh_task = None

    async def async_shutdown(self) -> None:
        """Cancel shared post-command work along with ordinary polling on unload."""
        self._commands_stopped = True
        if (task := self._command_refresh_task) is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            self._command_refresh_task = None
        await super().async_shutdown()

    @property
    def stoves(self) -> Mapping[str, MaestroStove]:
        """Return physical stoves without exposing Cloud sessions to entity classes."""
        cloud_stoves = self._account.stoves if self._account is not None else {}
        for code, saved_definition in self.saved_models.items():
            if code not in cloud_stoves and code in self._cloud_stoves:
                del self._cloud_stoves[code]
                self._stoves[code] = _create_saved_model_stove(saved_definition)
        for code, cloud_stove in cloud_stoves.items():
            if (saved := self.saved_models.get(code)) is not None and (
                saved.request.model_id != cloud_stove.ModelId
                or saved.request.sensor_set_type_id != cloud_stove.SensorSetTypeId
            ):
                raise SavedModelError(
                    "Saved model conflicts with the linked Cloud stove"
                )
            if self._cloud_stoves.get(code) is not cloud_stove:
                self._cloud_stoves[code] = cloud_stove
                self._stoves[code] = _create_stove(
                    cloud_stove, partial(self._has_ble_association, cloud_stove)
                )
            elif (
                cloud_stove._model_features is not None
                and self._stoves[code].features is cloud_stove._model_features.features
            ):
                self._stoves[code].features = get_cloud_features(
                    cloud_stove, lambda: dt_util.DEFAULT_TIME_ZONE
                )
        return {
            code: self._stoves[code]
            for code in dict.fromkeys((*cloud_stoves, *self.saved_models))
        }

    def has_cloud_stove(self, unique_code: str) -> bool:
        """Whether this physical stove has a configured Cloud implementation."""
        return self._account is not None and unique_code in self._account.stoves

    def cloud_stove(self, unique_code: str) -> CloudStove:
        """Supply runtime wiring and raw Cloud diagnostics, never entity composition."""
        if self._account is None:
            raise FeatureUnavailable("No Cloud account is configured for this stove")
        return self._account.stoves[unique_code]


@dataclass(frozen=True)
class CountersData:
    """A successful statistics response and its retrieval time."""

    values: Counters
    last_updated: datetime


class MczCountersCoordinator(DataUpdateCoordinator[CountersData]):
    """Own one stove's independent statistics polling and HA failure reporting.

    Timestamp parsed counter replies without converting their raw units or
    delaying live controls; entity readers apply the declared unit divisors.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: MczConfigEntry,
        controller: MaestroControllerInterface,
        stove: CloudStove,
    ) -> None:
        """Use an hourly schedule separate from live stove updates."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{config_entry.title} / {stove.Name} counters",
            update_interval=COUNTERS_UPDATE_INTERVAL,
        )
        self._controller = controller
        self.stove = stove
        self.features = resolve_counters(
            stove, lambda: self.data.values if self.data is not None else None
        )

    async def _async_update_data(self) -> CountersData:
        """Keep optional statistics failures separate from account controls."""
        try:
            counters = await self._controller.get_counters_for_stove(
                self.stove.Id, self.stove.Name
            )
        except MaestroAuthenticationException as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="counters_invalid_auth",
            ) from err
        except MaestroConnectionException as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="counters_cannot_connect",
                translation_placeholders={"error": str(err)},
                retry_after=err.retry_after,
            ) from err
        except (TypeError, ValueError) as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="counters_invalid_response",
            ) from err
        return CountersData(values=counters, last_updated=dt_util.utcnow())


@dataclass(frozen=True)
class ConsumptionData:
    """An explicitly dated snapshot; missing history is not a zero reading."""

    date: date
    value: float | None
    last_updated: datetime


class MczConsumptionCoordinator(DataUpdateCoordinator[ConsumptionData]):
    """Own dated-history polling, local-day selection and midnight invalidation.

    The controller/history model parses the reply; this coordinator selects
    yesterday's exact bucket and manages HA scheduling and failure reporting
    independently of live stove controls.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: MczConfigEntry,
        controller: MaestroControllerInterface,
        stove: CloudStove,
    ) -> None:
        """Use the stove's calendar when deciding which day was yesterday."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{config_entry.title} / {stove.Name} consumption",
            update_interval=CONSUMPTION_UPDATE_INTERVAL,
        )
        self._controller = controller
        self.stove = stove
        self._time_zone: tzinfo | None = None
        self._unsub_midnight: CALLBACK_TYPE | None = None

    @property
    def yesterday(self) -> date:
        """Return yesterday in the stove's local calendar, not UTC."""
        return dt_util.now(self._time_zone).date() - timedelta(days=1)

    async def _async_update_data(self) -> ConsumptionData:
        """Request only the week needed to find yesterday's exact dated bucket."""
        if self._time_zone is None:
            self._time_zone = await dt_util.async_get_time_zone(
                self.stove.time_zone_iana or self.hass.config.time_zone
            )
            if self._time_zone is None:
                _LOGGER.warning(
                    "Invalid consumption timezone for %s; using Home Assistant's timezone",
                    self.stove.Name,
                )
                self._time_zone = dt_util.DEFAULT_TIME_ZONE
            self._schedule_midnight()
        day = self.yesterday
        try:
            history = await self._controller.get_consumption_for_stove(
                self.stove.UniqueCode, day
            )
        except MaestroAuthenticationException as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="consumption_invalid_auth",
            ) from err
        except MaestroConnectionException as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="consumption_cannot_connect",
                translation_placeholders={"error": str(err)},
                retry_after=err.retry_after,
            ) from err
        except ValueError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="consumption_invalid_response",
            ) from err

        value = history.consumption_for_date(day)
        return ConsumptionData(
            date=day,
            value=value,
            last_updated=dt_util.utcnow(),
        )

    @callback
    def _schedule_midnight(self) -> None:
        """Expire yesterday's snapshot when the stove's calendar day changes."""
        next_day = dt_util.now(self._time_zone).date() + timedelta(days=1)
        midnight = datetime.combine(next_day, time(0, 5), self._time_zone)
        self._unsub_midnight = async_track_point_in_utc_time(
            self.hass, self._async_midnight, dt_util.as_utc(midnight)
        )

    @callback
    def _async_midnight(self, _now: datetime) -> None:
        """Invalidate the old date immediately, even when polling is disabled."""
        self._unsub_midnight = None
        self.async_update_listeners()
        self._schedule_midnight()
        if self.config_entry is not None and not self.config_entry.pref_disable_polling:
            self.config_entry.async_create_background_task(
                self.hass,
                self.async_request_refresh(),
                name=f"{self.name} midnight refresh",
            )

    async def async_shutdown(self) -> None:
        """Cancel the calendar callback along with the ordinary polling timer."""
        if self._unsub_midnight is not None:
            self._unsub_midnight()
            self._unsub_midnight = None
        await super().async_shutdown()
