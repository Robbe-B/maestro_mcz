"""Schedule live transports and auxiliary acquisition, with separately dated consumption."""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Iterator,
    Mapping,
    Sequence,
)
from contextlib import asynccontextmanager, contextmanager, suppress
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, tzinfo
from functools import partial
from typing import Literal

from bleak.exc import BleakError
from homeassistant.components.labs import (
    EventLabsUpdatedData,
    async_is_preview_feature_enabled,
    async_subscribe_preview_feature,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BLE_ASSOCIATIONS,
    CONF_CONNECTION_PREFERENCE,
    CONF_STOVE_METADATA,
    DEFAULT_POLLING_INTERVAL,
    DOMAIN,
    MOCKED_FOLDER,
    PREVIEW_BLE_PAIRING,
    BleConnectionPreference,
)
from .device import get_device_info
from .maestro.ble.ble_client import (
    MczBleAuthError,
    MczBleClient,
    MczBleConfigurationError,
    MczBleConnectionError,
    MczBleIdentityError,
    MczBleModbusError,
    MczBleProtocolError,
    ble_failure_reason,
)
from .maestro.ble.controller.controller import MaestroBleController
from .maestro.ble.data import MEASUREMENT_BLOCKS, BleData
from .maestro.ble.features import installation_facts as ble_installation_facts
from .maestro.ble.features import measurement_blocks as ble_measurement_blocks
from .maestro.cloud.account import MaestroAccount
from .maestro.cloud.controller.controller import (
    MaestroAuthenticationException,
    MaestroConnectionException,
)
from .maestro.cloud.controller.controller_interface import MaestroControllerInterface
from .maestro.cloud.features import prepare_features as prepare_cloud_features
from .maestro.cloud.model_features import CloudModelFeatures, decode_model_features
from .maestro.cloud.model_matching import BleModelEligibility, get_ble_model_eligibility
from .maestro.cloud.model_metadata import SavedModelDefinition, SavedModelError
from .maestro.cloud.operations.updates import supports_firmware_updates
from .maestro.cloud.stove import CloudStove
from .maestro.connection import (
    ConnectionState,
    TransportConnectionStatus,
    TransportReleaseError,
)
from .maestro.feature_mappings import (
    ConfiguredFeatures,
    join_prepared_features,
)
from .maestro.features.catalogue import StoveFeatures
from .maestro.features.errors import FeatureUnavailable
from .maestro.features.installation import InstallationFacts
from .maestro.stove import MaestroStove
from .runtime.ble import (
    BlePathUnavailable,
    BleSourceRuntime,
    resolve_connectable_device,
)
from .runtime.cloud import CloudSourceRuntime
from .runtime.source import SourceRuntime
from .transport_failover import TransportFailover

_LOGGER = logging.getLogger(__name__)
CONSUMPTION_UPDATE_INTERVAL = timedelta(hours=1)
COUNTERS_UPDATE_INTERVAL = timedelta(hours=1)
FIRMWARE_UPDATE_INTERVAL = timedelta(days=1)
INFORMATION_UPDATE_INTERVAL = timedelta(hours=1)


@callback
def async_reset_ble_connection_preferences(
    hass: HomeAssistant, entry: ConfigEntry
) -> bool:
    """Persist Labs-off defaults without changing verified pairing or account data.

    Entry listeners apply the new selection through the existing exclusive
    handover; saving Cloud only does not itself admit any Cloud requests.
    """
    associations = entry.data.get(CONF_BLE_ASSOCIATIONS)
    if not isinstance(associations, Mapping):
        return False
    changed = {
        code: {
            **association,
            CONF_CONNECTION_PREFERENCE: BleConnectionPreference.CLOUD_ONLY.value,
        }
        for code, association in associations.items()
        if isinstance(association, Mapping)
        and association.get(
            CONF_CONNECTION_PREFERENCE, BleConnectionPreference.CLOUD_ONLY
        )
        != BleConnectionPreference.CLOUD_ONLY
    }
    if not changed:
        return False
    return hass.config_entries.async_update_entry(
        entry,
        data={**entry.data, CONF_BLE_ASSOCIATIONS: {**associations, **changed}},
    )


type BleFailureCategory = Literal[
    "identity",
    "authentication",
    "configuration",
    "protocol",
    "timeout",
    "cancelled",
    "connection",
    "cleanup",
]
type BleFailureStage = Literal[
    "preparation",
    "preflight",
    "connection_and_identity",
    "live_readings",
    "information",
    "command",
    "cleanup",
]


@dataclass(frozen=True)
class BleFailure:
    """One bounded diagnostic observation, independent of successful transitions."""

    category: BleFailureCategory
    stage: BleFailureStage
    captured_at: datetime


def _ble_failure_category(error: BaseException) -> BleFailureCategory:
    if isinstance(error, MczBleIdentityError):
        return "identity"
    if isinstance(error, MczBleAuthError):
        return "authentication"
    if isinstance(error, MczBleConfigurationError) or (
        isinstance(error, MczBleModbusError) and error.exception_code in (1, 2, 3)
    ):
        return "configuration"
    if isinstance(error, (MczBleProtocolError, ValueError)):
        return "protocol"
    if isinstance(error, TimeoutError):
        return "timeout"
    if isinstance(error, asyncio.CancelledError):
        return "cancelled"
    return "connection"


@dataclass(kw_only=True)
class StoveTransportState(TransportFailover):
    """Keep explicit selection policy separate from the retained BLE resource owner."""

    features: ConfiguredFeatures = field(default_factory=ConfiguredFeatures)
    source: BleSourceRuntime
    last_failure: BleFailure | None = None


def _create_stove(
    cloud_stove: CloudStove,
    ble_associated: Callable[[], bool],
    ble_connected: Callable[[], bool],
    firmware: Callable[[], str | None],
) -> MaestroStove:
    """Inject Cloud-resolved operations below the physical stove's generic boundary."""
    return MaestroStove(
        lambda: replace(
            cloud_stove.identity,
            software_version=firmware() or cloud_stove.identity.software_version,
        ),
        lambda: cloud_stove.is_connected or ble_connected(),
        cloud=TransportConnectionStatus(
            configured=lambda: True,
            connected=lambda: cloud_stove.is_connected,
            service_connected=lambda: cloud_stove.is_integration_connected_to_cloud,
            stove_connected=lambda: cloud_stove.is_stove_connected_to_cloud,
        ),
        ble=TransportConnectionStatus(
            configured=ble_associated, connected=ble_connected
        ),
        features=prepare_cloud_features(cloud_stove, lambda: dt_util.DEFAULT_TIME_ZONE),
    )


def _create_saved_model_stove(
    saved: SavedModelDefinition,
    ble_associated: Callable[[], bool] | None = None,
    ble_connected: Callable[[], bool] | None = None,
    firmware: Callable[[], str | None] = lambda: None,
    *,
    features: StoveFeatures,
) -> MaestroStove:
    """Keep confirmed identity and model name without implying a connection."""
    identity = replace(saved.request.identity, model_name=saved.model.model_name)
    return MaestroStove(
        lambda: replace(
            identity, software_version=firmware() or identity.software_version
        ),
        ble_connected or (lambda: False),
        cloud=(
            TransportConnectionStatus(
                configured=lambda: True,
                connected=lambda: False,
                service_connected=lambda: False,
                stove_connected=lambda: False,
            )
            if ble_associated is not None
            else None
        ),
        ble=(
            TransportConnectionStatus(
                configured=ble_associated, connected=ble_connected
            )
            if ble_associated is not None
            else None
        ),
        features=features,
    )


@dataclass(frozen=True)
class MczRuntimeData:
    """Keep the optional Cloud account separate from the entry's HA lifecycle."""

    account: MaestroAccount | None
    coordinator: MczAccountCoordinator


type MczConfigEntry = ConfigEntry[MczRuntimeData]


@dataclass(frozen=True)
class BlePairingConnection:
    """Keep temporary ownership beyond HA's synchronous flow removal.

    A failed disconnect outlives its setup flow, including before an account
    entry exists. The component retains that client until explicit cleanup
    succeeds. No automatic reconnect or background retry is scheduled.
    """

    client: MczBleClient
    task: asyncio.Task[object] | None


_BLE_PAIRING_CONNECTIONS = f"{DOMAIN}.ble_pairing_connections"


@callback
def ble_pairing_connections(hass: HomeAssistant) -> dict[str, BlePairingConnection]:
    """Initialize component-lifetime ownership only when pairing is requested."""
    connections: dict[str, BlePairingConnection]
    if _BLE_PAIRING_CONNECTIONS not in hass.data:
        connections = hass.data[_BLE_PAIRING_CONNECTIONS] = {}

        async def shutdown(event: Event) -> None:
            for address, connection in list(connections.items()):
                await async_close_ble_pairing(hass, address, connection)

        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, shutdown)
    else:
        connections = hass.data[_BLE_PAIRING_CONNECTIONS]
    return connections


async def async_close_ble_pairing(
    hass: HomeAssistant, address: str, connection: BlePairingConnection
) -> bool:
    """Join a removed flow and release its reservation only after confirmed cleanup."""
    connections = ble_pairing_connections(hass)
    if connections.get(address) is not connection:
        return True
    try:
        task = connection.task
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        await connection.client.disconnect()
    except BleakError, TimeoutError:
        _LOGGER.warning(
            "Temporary BLE cleanup failed, connection remains reserved", exc_info=True
        )
        return False
    if connections.get(address) is connection:
        del connections[address]
    return True


@callback
def ble_address_owned(
    hass: HomeAssistant,
    address: str,
    *,
    coordinator: MczAccountCoordinator | None = None,
    current: StoveTransportState | None = None,
) -> bool:
    """Use one address-admission check for temporary and runtime connections."""
    normalized = address.casefold()
    if normalized in hass.data.get(_BLE_PAIRING_CONNECTIONS, {}):
        return True
    owners = [coordinator] if coordinator is not None else []
    for entry in hass.config_entries.async_entries(DOMAIN):
        runtime: MczRuntimeData | None = getattr(entry, "runtime_data", None)
        if runtime is not None and runtime.coordinator is not coordinator:
            owners.append(runtime.coordinator)
    for owner in owners:
        for code, state in owner.transports.items():
            if (
                state is current
                or not state.source.reserved
                or state.source.controller is None
            ):
                continue
            owned_address = state.source.controller.address
            if owned_address is None and owner.config_entry is not None:
                owned_address = (
                    owner.config_entry.data.get(CONF_BLE_ASSOCIATIONS, {})
                    .get(code, {})
                    .get("address")
                )
            if owned_address is not None and owned_address.casefold() == normalized:
                return True
    return False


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
        self.cloud_sources: dict[str, CloudSourceRuntime] = {}
        self._retired_sources: list[SourceRuntime] = []
        self._feature_compositions: dict[str, ConfiguredFeatures] = {}
        self.saved_models = {
            saved.request.identity.unique_code: saved for saved in saved_models
        }
        self._saved_model_features: dict[str, CloudModelFeatures] = {}
        if len(self.saved_models) != len(saved_models):
            raise SavedModelError("Multiple saved models were supplied for one stove")
        for code, saved in self.saved_models.items():
            if self.has_cloud_stove(code):
                continue
            paired = code in config_entry.data.get(CONF_BLE_ASSOCIATIONS, {})
            self._stoves[code] = _create_saved_model_stove(
                saved,
                partial(self._ble_eligible, code) if paired else None,
                partial(self._ble_connected, code) if paired else None,
                partial(self._ble_firmware, code),
                features=self._saved_features(code),
            )
        self._command_refresh_task: asyncio.Task[None] | None = None
        self._commands_stopped = False
        self.transports: dict[str, StoveTransportState] = {}
        self._transport_lock = asyncio.Lock()
        self._transports_stopped = False
        self.cloud_retry_at = 0.0
        self.cloud_auth_failed = False
        self.reconcile_features()

    def _saved_features(
        self, code: str, facts: InstallationFacts | None = None
    ) -> StoveFeatures:
        """Project cached declarations without letting composition mutate their template."""
        saved = self.saved_models[code]
        previous = self._saved_model_features.get(code)
        if previous is None or previous.model != saved.model:
            previous = self._saved_model_features[code] = decode_model_features(
                saved.model, saved.request.sensor_set_type_id, facts=facts
            )
        elif facts is not None and previous.facts != facts:
            previous.project_installation(facts)
        return previous.features.copy()

    def selected_mode(self, code: str) -> BleConnectionPreference:
        assert self.config_entry is not None
        return BleConnectionPreference(
            self.config_entry.data.get(CONF_BLE_ASSOCIATIONS, {})
            .get(code, {})
            .get(CONF_CONNECTION_PREFERENCE, BleConnectionPreference.CLOUD_ONLY)
        )

    def _ble_eligible(self, code: str) -> bool:
        if self._account is not None and code in self._account.stoves:
            return self._has_ble_association(self._account.stoves[code])
        assert self.config_entry is not None
        association = self.config_entry.data.get(CONF_BLE_ASSOCIATIONS, {}).get(
            code, {}
        )
        saved = self.saved_models.get(code)
        return (
            saved is not None
            and MOCKED_FOLDER not in self.config_entry.data
            and bool(association.get("address"))
            and association.get("serial_number") == code
            and association.get("model_id") == saved.request.model_id
            and association.get("sensor_set_type_id")
            == saved.request.sensor_set_type_id
            and get_ble_model_eligibility(
                saved.model, saved.request.model_id, saved.request.sensor_set_type_id
            )
            is BleModelEligibility.CONFIRMED
        )

    def _ble_connected(self, code: str) -> bool:
        state = self.transports.get(code)
        return (
            state is not None
            and state.source.controller is not None
            and state.source.controller.is_connected
        )

    def _ble_firmware(self, code: str) -> str | None:
        """Use the same prepared firmware reading for the physical device's metadata."""
        state = self.transports.get(code)
        return state.source.operations.software_version if state is not None else None

    def ble_status(self, code: str) -> ConnectionState:
        """Project owned policy/work, not another connection state machine.

        Connecting covers identity and the complete initial acquisition. The
        existing binary connection view keeps its independent physical-link meaning.
        """
        state = self.transports.get(code)
        if state is None:
            return ConnectionState.INACTIVE
        if state.blocked:
            return ConnectionState.BLOCKED
        if self._transports_stopped:
            return ConnectionState.INACTIVE
        if state.phase == "connecting":
            return ConnectionState.CONNECTING
        if state.source.task is not None and state.phase != "ble":
            return ConnectionState.QUEUED
        if state.phase == "ble" and self._ble_connected(code):
            return ConnectionState.CONNECTED
        if state.effective is BleConnectionPreference.CLOUD_ONLY:
            return ConnectionState.INACTIVE
        if not self._ble_eligible(code) or not async_is_preview_feature_enabled(
            self.hass, DOMAIN, PREVIEW_BLE_PAIRING
        ):
            return ConnectionState.DISABLED
        if state.phase == "checking_cloud":
            return ConnectionState.CHECKING_RECOVERY
        if state.failures:
            return ConnectionState.RETRY_WAIT
        return ConnectionState.INACTIVE

    def cloud_status(self, code: str) -> ConnectionState:
        """Distinguish intentional inactivity, account failures and the two real hops."""
        state = self.transports.get(code)
        if state is not None and state.reason == "ble_cleanup_failed":
            return ConnectionState.BLOCKED
        if self._transports_stopped or not self.has_cloud_stove(code):
            return ConnectionState.INACTIVE
        cloud = self.stoves[code].cloud
        if cloud is None or not cloud.configured:
            return ConnectionState.INACTIVE
        if state is not None and (
            state.source.reserved
            or state.effective is BleConnectionPreference.BLE_ONLY
            or state.phase not in ("cloud", "checking_cloud")
        ):
            return ConnectionState.PAUSED
        if self.cloud_auth_failed or isinstance(
            self.last_exception, ConfigEntryAuthFailed
        ):
            return ConnectionState.AUTHENTICATION_REQUIRED
        if self.cloud_retry_at > self.hass.loop.time() or (
            isinstance(self.last_exception, UpdateFailed)
            and self.last_exception.retry_after is not None
        ):
            return ConnectionState.RETRY_WAIT
        if state is not None and state.phase == "checking_cloud":
            return ConnectionState.CHECKING_RECOVERY
        if not self.last_update_success or cloud.service_connected is not True:
            return ConnectionState.DISCONNECTED
        return (
            ConnectionState.CONNECTED
            if cloud.stove_connected is True
            else ConnectionState.DISCONNECTED
        )

    def connection_status_attributes(
        self, code: str, *, source: Literal["cloud", "ble"]
    ) -> dict[str, str | int | None]:
        """Expose safe cached evidence; retry seconds are a publication-time snapshot."""
        state = self.transports.get(code)
        attributes: dict[str, str | int | None] = {}
        phase = self.ble_status(code) if source == "ble" else self.cloud_status(code)
        if state is not None:
            attributes["transition_reason"] = state.reason
            if source == "ble" and phase in ("blocked", "retry_wait"):
                failure = state.last_failure
                if failure is not None:
                    attributes["last_failure_category"] = failure.category
                    attributes["last_failure_stage"] = failure.stage
        if source == "cloud" and phase == ConnectionState.DISCONNECTED:
            cloud = self.stoves[code].cloud
            attributes["transition_reason"] = (
                "stove_disconnected"
                if self.last_update_success
                and cloud is not None
                and cloud.service_connected is True
                else "cloud_update_unavailable"
            )
        if phase == "retry_wait":
            retry_at = (
                state.retry_at
                if source == "ble" and state is not None
                else self.cloud_retry_at
            )
            if (
                source == "cloud"
                and not retry_at
                and isinstance(self.last_exception, UpdateFailed)
            ):
                delay = self.last_exception.retry_after
                if delay is not None:
                    attributes["retry_in_seconds"] = max(0, math.ceil(delay))
            else:
                attributes["retry_in_seconds"] = max(
                    0, math.ceil(retry_at - self.hass.loop.time())
                )
        return attributes

    def _effective_mode(self, code: str) -> BleConnectionPreference:
        return TransportFailover.effective_mode(
            self.selected_mode(code),
            eligible=self._ble_eligible(code),
            enabled=not self._transports_stopped
            and async_is_preview_feature_enabled(
                self.hass, DOMAIN, PREVIEW_BLE_PAIRING
            ),
        )

    def _cloud_permission(self, code: str, enabled: bool) -> None:
        if self.has_cloud_stove(code):
            self.cloud_stove(code).set_cloud_enabled(
                enabled
                and not self.cloud_auth_failed
                and self.hass.loop.time() >= self.cloud_retry_at
            )

    @property
    def consumption_coordinators(self) -> Mapping[str, MczConsumptionCoordinator]:
        """Expose dated-history consumers without a second acquisition owner."""
        return {
            code: source.history
            for code, source in self.cloud_sources.items()
            if source.history is not None
        }

    async def async_setup_transports(self) -> None:
        """Bind native lifecycle once; Labs does not become a second setting store."""
        assert self.config_entry is not None

        async def labs_changed(event: EventLabsUpdatedData) -> None:
            # Disabling persists Cloud only at component scope, including unloaded
            # entries. Its entry update owns the handover, not a second reset here.
            if event["enabled"]:
                await self.async_reconcile_transports(reset=True)
                await self.async_request_refresh()

        async def entry_changed(hass: HomeAssistant, entry: MczConfigEntry) -> None:
            if not async_is_preview_feature_enabled(
                hass, DOMAIN, PREVIEW_BLE_PAIRING
            ) and async_reset_ble_connection_preferences(hass, entry):
                return
            if self._account is not None and entry.data.get(CONF_BLE_ASSOCIATIONS):
                membership = {
                    code: {
                        "name": stove.Name,
                        "model_id": stove.ModelId,
                        "sensor_set_type_id": stove.SensorSetTypeId,
                        "device_id": stove.Id,
                        "time_zone_iana": stove.time_zone_iana,
                    }
                    for code, stove in self._account.stoves.items()
                }
                if entry.data.get(CONF_STOVE_METADATA) != membership:
                    hass.config_entries.async_update_entry(
                        entry, data={**entry.data, CONF_STOVE_METADATA: membership}
                    )
            if self._account is None and any(
                self.selected_mode(code) is not BleConnectionPreference.BLE_ONLY
                for code in self.stoves
            ):
                await hass.config_entries.async_reload(entry.entry_id)
                return
            await self.async_reconcile_transports(reset=True)
            await self.async_request_refresh()

        self.config_entry.async_on_unload(
            async_subscribe_preview_feature(
                self.hass, DOMAIN, PREVIEW_BLE_PAIRING, labs_changed
            )
        )
        self.config_entry.async_on_unload(
            self.config_entry.add_update_listener(entry_changed)
        )
        await self.async_reconcile_transports()

    async def _release_ble(
        self, state: StoveTransportState, *, preserve_failure: bool = False
    ) -> bool:
        """Confirm cleanup before another path is admitted; retain failed ownership."""
        try:
            await state.source.async_release()
        except (BleakError, TimeoutError, TransportReleaseError) as error:
            if not preserve_failure:
                state.last_failure = BleFailure("cleanup", "cleanup", dt_util.utcnow())
            state.cleanup_failed()
            _LOGGER.error(
                "BLE cleanup for %s failed (%s); both transports remain unavailable "
                "until physical release is confirmed",
                state.source.device.name,
                type(error).__name__,
            )
            return False
        return True

    async def async_reconcile_transports(self, *, reset: bool = False) -> None:
        """Serialize policy changes and drain old work before enabling another path."""
        for source in tuple(self._retired_sources):
            await source.async_shutdown()
            self._retired_sources.remove(source)
            code = source.device.unique_code
            if code in self.cloud_sources:
                self._cloud_permission(
                    code, self._active_feature_source(code) == "cloud"
                )
        if (
            not reset
            and self._transport_lock.locked()
            and all(
                (state.mode, state.effective)
                == (self.selected_mode(code), self._effective_mode(code))
                if (state := self.transports.get(code)) is not None
                else self.selected_mode(code) is BleConnectionPreference.CLOUD_ONLY
                for code in self.stoves
            )
        ):
            # Ordinary polls do not need policy admission or wait for a connecting stove.
            # Model/fact publications reconcile their own prepared sources explicitly.
            return
        if reset:
            await self._async_cancel_connection_updates()
        async with self._transport_lock:
            self.reconcile_features()
            for code in self.transports.keys() - self.stoves.keys():
                state = self.transports[code]
                await state.source.async_shutdown()
                del self.transports[code]
            for code, stove in self.stoves.items():
                if (
                    self.selected_mode(code) is BleConnectionPreference.CLOUD_ONLY
                    and code not in self.transports
                ):
                    continue
                state = self.transports.get(code)
                if state is None:
                    state = self.transports[code] = StoveTransportState(
                        features=self._feature_compositions[code],
                        source=BleSourceRuntime(stove.identity),
                    )
                mode, effective = self.selected_mode(code), self._effective_mode(code)
                if not reset and (state.mode, state.effective) == (mode, effective):
                    # A late backend disconnect may settle previously uncertain
                    # cleanup. Rejoin it here before resuming the retained policy.
                    if (
                        state.reason == "ble_cleanup_failed"
                        and state.source.controller is not None
                        and state.source.controller.lifecycle_for(
                            stove.identity
                        ).release_complete
                        and await self._release_ble(state, preserve_failure=True)
                    ):
                        self._record_ble_failure(code, state)
                    self._wire_readings(code, stove, state)
                    continue
                if state.source.task is not None:
                    state.source.task.cancel()
                    with suppress(asyncio.CancelledError):
                        await state.source.task
                    state.source.task = None
                self._cloud_permission(code, False)
                await self._release_cloud(code)
                if not await self._release_ble(state):
                    continue
                state.source.controller = None
                use_cloud = state.configure(
                    mode,
                    eligible=self._ble_eligible(code),
                    enabled=not self._transports_stopped
                    and async_is_preview_feature_enabled(
                        self.hass, DOMAIN, PREVIEW_BLE_PAIRING
                    ),
                    now=self.hass.loop.time(),
                )
                self._cloud_permission(code, use_cloud)
                self._wire_readings(code, stove, state)
            self._update_devices()

    async def _async_cancel_connection_updates(self) -> None:
        """Cancel acquisitions before taking admission, allowing their owned cleanup to finish.

        Commands are not cancelled: an admitted write must finish its acknowledgement.
        Acquisitions can hold admission while connecting or reading a complete batch.
        """
        sources = tuple(self.source_runtimes())
        for source in sources:
            if source.task is not None:
                source.task.cancel()
        for source in sources:
            await source.async_cancel_acquisition()

    def source_runtimes(self, code: str | None = None) -> Iterator[SourceRuntime]:
        """Enumerate retained owners, never construct a controller or prepare operations."""
        for device_code, source in self.cloud_sources.items():
            if code is None or code == device_code:
                yield source
        for device_code, state in self.transports.items():
            if code is None or code == device_code:
                yield state.source
        if code is None:
            yield from self._retired_sources

    def prepare_transport_features(self) -> None:
        """Attach supported alternatives before entities retain their operations.

        Cloud-only needs stable consumers too, but must not create a failover
        policy, discover unobserved readings or acquire a physical BLE resource.
        """
        self.reconcile_features()
        for code, stove in self.stoves.items():
            self._wire_readings(code, stove, self.transports.get(code))

    def _wire_readings(
        self,
        code: str,
        stove: MaestroStove,
        state: StoveTransportState | None = None,
        *,
        data: BleData | None = None,
        information_data: BleData | None = None,
    ) -> None:
        resources = self._feature_compositions[code]
        if code not in self.cloud_sources:
            join_prepared_features(
                stove.features,
                StoveFeatures(),
                resources,
                source="cloud",
                active_source=partial(self._active_feature_source, code),
                require_existing_readings=True,
            )
        eligible = self._ble_eligible(code)
        if state is not None and eligible:
            state.source.operations.prepare(
                stove.features,
                connected=partial(self._ble_connected, code),
                write=partial(self._async_write_ble_register, code),
                write_sequence=partial(self._async_write_ble_registers, code),
                write_multiple=partial(self._async_write_ble_multiple, code),
                timezone=lambda: dt_util.DEFAULT_TIME_ZONE,
                data=data,
                information_data=information_data,
            )
        for source in self.source_runtimes(code):
            if state is not None and source is state.source and not eligible:
                continue
            join_prepared_features(
                stove.features,
                source.features,
                resources,
                source=source.name,
                active_source=partial(self._active_feature_source, code),
                require_existing_readings=source.requires_existing_readings,
            )
        # A removed or not-yet-created BLE owner must also withdraw its old alternatives.
        if state is None:
            join_prepared_features(
                stove.features,
                StoveFeatures(),
                resources,
                source="ble",
                active_source=partial(self._active_feature_source, code),
                require_existing_readings=True,
            )
        # Model declarations do not discover entities until a source has observed them.
        stove.features.readings = [
            item for item in stove.features.readings if item.operation.supported
        ]
        stove.features.binary_readings = [
            item for item in stove.features.binary_readings if item.operation.supported
        ]

    def _active_feature_source(self, code: str) -> str | None:
        state = self.transports.get(code)
        if state is None:
            return "cloud"
        return state.phase if state.phase in ("cloud", "ble") else None

    async def _async_write_ble_register(
        self,
        code: str,
        address: int,
        value: int | Callable[[], int],
        *,
        validate: Callable[[], None] | None = None,
    ) -> None:
        """Submit one acknowledged word through the same command lifecycle."""

        def commands() -> tuple[tuple[int, int], ...]:
            return ((address, value() if callable(value) else value),)

        await self._async_write_ble_registers(code, commands, validate=validate)

    async def _async_write_ble_registers(
        self,
        code: str,
        commands: tuple[tuple[int, int], ...]
        | Callable[[], tuple[tuple[int, int], ...]],
        *,
        validate: Callable[[], None] | None = None,
    ) -> None:
        """Prepare against current owner data under the lock, then send without replay or rollback."""
        async with self._ble_command(code, validate) as controller:
            prepared = commands() if callable(commands) else commands
            for address, value in prepared:
                await controller.write_register(address, value)

    async def _async_write_ble_multiple(
        self,
        code: str,
        address: int,
        values: tuple[int, ...] | Callable[[], tuple[int, ...]],
        *,
        validate: Callable[[], None] | None = None,
    ) -> None:
        """Submit one contiguous command through the same bounded ownership lifecycle."""
        async with self._ble_command(code, validate) as controller:
            prepared = values() if callable(values) else values
            await controller.write_registers(address, prepared)

    @asynccontextmanager
    async def _ble_command(
        self, code: str, validate: Callable[[], None] | None
    ) -> AsyncIterator[MaestroBleController]:
        """Retain physical ownership until the complete acknowledged command has ended."""
        async with self._transport_lock:
            state = self.transports[code]
            if (
                self._commands_stopped
                or self._transports_stopped
                or state.phase != "ble"
                or not self._ble_eligible(code)
                or self.selected_mode(code) is BleConnectionPreference.CLOUD_ONLY
                or not async_is_preview_feature_enabled(
                    self.hass, DOMAIN, PREVIEW_BLE_PAIRING
                )
                or state.source.controller is None
                or not state.source.controller.is_connected
            ):
                raise FeatureUnavailable("BLE is not the active connection")
            if validate is not None:
                validate()
            try:
                yield state.source.controller
            except (asyncio.CancelledError, BleakError, TimeoutError) as error:
                if state.source.task is not None:
                    state.source.task.cancel()
                    with suppress(asyncio.CancelledError):
                        await state.source.task
                self._retain_ble_failure(state, error, "command")
                if await self._release_ble(state, preserve_failure=True):
                    self._record_ble_failure(code, state)
                self.async_update_listeners()
                raise

    def _schedule_connection_update(
        self, code: str, state: StoveTransportState, *, check_cloud: bool = False
    ) -> None:
        if state.source.task is not None or state.blocked or self._transports_stopped:
            return
        assert self.config_entry is not None
        reason = state.secondary_reason(
            cloud_connected=self.has_cloud_stove(code)
            and self.cloud_stove(code).is_connected
        )
        state.source.task = self.config_entry.async_create_background_task(
            self.hass,
            self._async_update_connection(
                code, state, check_cloud=check_cloud, reason=reason
            ),
            name=f"{self.name} stove connection update",
            eager_start=False,
        )
        if state.phase != "ble":
            self.async_update_listeners()

    def _address_owned(self, address: str, current: StoveTransportState) -> bool:
        return ble_address_owned(self.hass, address, coordinator=self, current=current)

    async def _async_update_connection(
        self, code: str, state: StoveTransportState, *, check_cloud: bool, reason: str
    ) -> None:
        """Admit one complete acquisition, including publication, before queued commands."""
        try:
            async with self._transport_lock:
                if (
                    self._transports_stopped
                    or state.blocked
                    or self.selected_mode(code) is not state.mode
                    or not async_is_preview_feature_enabled(
                        self.hass, DOMAIN, PREVIEW_BLE_PAIRING
                    )
                ):
                    return
                await self._async_acquire_connection(
                    code, state, check_cloud=check_cloud, reason=reason
                )
        finally:
            state.source.task = None
            if not self._commands_stopped:
                if self._ble_connected(code):
                    self.async_set_updated_data(None)
                else:
                    self.async_update_listeners()

    async def _async_acquire_connection(
        self, code: str, state: StoveTransportState, *, check_cloud: bool, reason: str
    ) -> None:
        """Connect/read under lifecycle admission; partial batches revoke the owned session."""
        stage: BleFailureStage = "preparation"
        previous_failure = state.last_failure
        previous_failures = state.failures
        previously_healthy = state.phase == "ble" and previous_failures == 0
        cloud_fallback_active = (
            state.mode is BleConnectionPreference.BLE_WITH_CLOUD_FAILOVER
            and state.phase == "cloud"
            and self.has_cloud_stove(code)
            and self.cloud_stove(code).is_connected
        )
        try:
            if check_cloud:
                if self.has_cloud_stove(code):
                    await self._release_cloud(code)
                # BLE suppresses stove-to-Cloud updates: disconnect before checking recovery.
                baseline = self._cloud_marker(code)
                if not await self._release_ble(state):
                    return
                state.cloud_check_started(now=self.hass.loop.time(), baseline=baseline)
                if self.has_cloud_stove(code):
                    self.cloud_stove(code).set_cloud_enabled(
                        True, observations_only=True
                    )
                return
            if not self._ble_eligible(code):
                raise MczBleConfigurationError(
                    "Saved BLE identity/model is no longer eligible"
                )
            if state.source.controller is None and not await async_setup_component(
                self.hass, "bluetooth_adapters", {}
            ):
                raise MczBleConnectionError(
                    "Bluetooth adapters could not be initialized"
                )
            assert self.config_entry is not None
            address = (
                state.source.controller.address
                if state.source.controller is not None
                and state.source.controller.address is not None
                else self.config_entry.data[CONF_BLE_ASSOCIATIONS][code]["address"]
            )
            if self._address_owned(address, state):
                raise MczBleConnectionError(
                    "Another setup or account owns this Bluetooth link"
                )
            if state.source.controller is None:
                state.source.controller = MaestroBleController(
                    self.stoves[code].identity,
                    partial(resolve_connectable_device, self.hass, address),
                )
            stage = "preflight"
            if not state.source.controller.can_start:
                raise MczBleConnectionError(
                    "No connectable Bluetooth device is currently known"
                )
            stage = "preparation"
            # Cached readiness is not a connection. Drain the old source before
            # start resolves a fresh device and acquires physical ownership.
            state.source.reserved = True
            if self.has_cloud_stove(code):
                await self._release_cloud(code)
            new_session = not state.source.controller.is_connected
            if new_session:
                if state.source.information is not None:
                    await state.source.information.async_pause()
                state.source.operations.invalidate_information()
                state.transition("connecting", reason)
                self.async_update_listeners()
            stage = "connection_and_identity"
            await state.source.controller.async_start()
            stage = "live_readings"
            if new_session:
                state.source.operations.invalidate_measurements(new_session=True)
            # Keep the last complete, still-fresh capture during routine acquisition.
            # Failed batches revoke it during cleanup; commands wait for this lock.
            blocks = []
            stove = self._stoves[code]
            catalogue = stove.features
            saved = (
                self.saved_models.get(code) if not self.has_cloud_stove(code) else None
            )
            for block in MEASUREMENT_BLOCKS:
                registers = await state.source.controller.read_registers(
                    block.address, block.word_count
                )
                if (
                    registers.address != block.address
                    or len(registers.values) != block.word_count
                ):
                    raise ValueError(f"Invalid BLE {block.name} register block")
                blocks.append(registers)
            facts = ble_installation_facts(BleData(tuple(blocks)))
            if saved is not None:
                catalogue = self._saved_features(code, facts)
            else:
                cloud = self.cloud_stove(code)
                catalogue = prepare_cloud_features(
                    cloud, lambda: dt_util.DEFAULT_TIME_ZONE, facts=facts
                )
            for block in ble_measurement_blocks(catalogue):
                if block in MEASUREMENT_BLOCKS:
                    continue
                registers = await state.source.controller.read_registers(
                    block.address, block.word_count
                )
                if (
                    registers.address != block.address
                    or len(registers.values) != block.word_count
                ):
                    raise ValueError(f"Invalid BLE {block.name} register block")
                blocks.append(registers)
            stove.features = catalogue
            state.source.controller.data = BleData(tuple(blocks))
            previous_phase = state.phase
            information_refreshed = False
            if new_session or not state.source.controller.information.registers:
                stage = "information"
                if state.source.information is None:
                    assert self.config_entry is not None
                    state.source.information = MczInformationAcquisitionCoordinator(
                        self, code, state
                    )
                    state.source.retain_subscription(
                        state.source.information.async_add_listener(
                            partial(self._publish_information, code, state)
                        )
                    )
                state.source.information.update_interval = INFORMATION_UPDATE_INTERVAL
                # Initial information belongs to this admitted connection acquisition.
                # Native hourly refreshes acquire the same admission independently.
                await state.source.controller.async_refresh_information()
                information_refreshed = True
            self._wire_readings(code, stove, state, data=state.source.controller.data)
            state.source.operations.publish_measurements(state.source.controller.data)
            # Only a complete replacement session replenishes the reconnect budget.
            state.secondary_available(now=self.hass.loop.time(), reason=reason)
            if information_refreshed:
                assert state.source.information is not None
                state.source.information.async_set_updated_data(None)
            if new_session or previous_phase != "ble":
                _LOGGER.info(
                    "BLE connection for %s %s; readings now use BLE",
                    self.stoves[code].Name,
                    "recovered after Cloud fallback"
                    if cloud_fallback_active
                    else "established",
                )
        except asyncio.CancelledError:
            if await self._release_ble(state) and state.phase == "connecting":
                state.transition("unavailable", "ble_connection_cancelled")
            raise
        except (BleakError, TimeoutError, ValueError) as error:
            self._retain_ble_failure(state, error, stage)
            assert state.last_failure is not None
            if not await self._release_ble(state, preserve_failure=True):
                self._log_ble_failure(code, state, error)
                return
            self._record_ble_failure(
                code,
                state,
                previously_healthy=previously_healthy
                and stage in ("live_readings", "information"),
            )
            if (
                previous_failures == 0
                or previous_failure is None
                or previous_failure.category != state.last_failure.category
                or previous_failure.stage != stage
            ):
                self._log_ble_failure(code, state, error)

    def _log_ble_failure(
        self, code: str, state: StoveTransportState, error: BaseException
    ) -> None:
        """Report retained safe evidence and an already-decided outcome, never raw replies."""
        failure = state.last_failure
        assert failure is not None
        if state.reason == "ble_cleanup_failed":
            outcome = (
                "both transports remain unavailable until BLE cleanup is confirmed"
            )
        else:
            cloud = self.cloud_stove(code) if self.has_cloud_stove(code) else None
            if cloud is not None and cloud.cloud_enabled:
                outcome = (
                    "staying on Cloud"
                    if cloud.is_connected
                    else "Cloud fallback enabled; waiting for a successful update"
                )
            else:
                outcome = "no active source"
            outcome += (
                "; automatic BLE retries are blocked"
                if state.blocked
                else "; BLE retry scheduled"
            )
        if failure.stage == "preflight":
            cause = "no connectable device is currently known"
            if isinstance(error, BlePathUnavailable):
                cause = (
                    "no current connectable path is known"
                    if error.reason == "no_route"
                    else "known Bluetooth paths are not ready to connect"
                )
            _LOGGER.warning(
                "BLE attempt for %s skipped during preflight (%s, %s): %s; %s",
                self.stoves[code].Name,
                failure.category,
                type(error).__name__,
                cause,
                outcome,
            )
        else:
            detail = ble_failure_reason(error)
            _LOGGER.warning(
                "BLE update for %s failed during %s (%s, %s)%s; %s",
                self.stoves[code].Name,
                failure.stage.replace("_", " "),
                failure.category,
                type(error).__name__,
                f"; reason: {detail}" if detail is not None else "",
                outcome,
            )

    @callback
    def _retain_ble_failure(
        self, state: StoveTransportState, error: BaseException, stage: BleFailureStage
    ) -> None:
        """Retain only safe categories before cleanup can obscure the originating failure."""
        state.last_failure = BleFailure(
            _ble_failure_category(error), stage, dt_util.utcnow()
        )

    @callback
    def _record_ble_failure(
        self,
        code: str,
        state: StoveTransportState,
        *,
        previously_healthy: bool = False,
    ) -> None:
        """Apply the retained failure after release, never replay the failed request.

        Only confirmed identity, authentication or connection-capability
        violations require explicit reconsideration. Malformed replies remain
        invalid, but a new verified session may recover after normal backoff.
        Modbus illegal function/address/value replies identify unsupported
        requests; device busy and server failures may recover.
        """
        assert state.last_failure is not None
        category = state.last_failure.category
        terminal = True
        if category == "identity":
            reason = "ble_identity_rejected"
        elif category == "authentication":
            reason = "ble_authentication_rejected"
        elif category == "configuration":
            reason = "ble_configuration_rejected"
        else:
            terminal = False
            reason = (
                "ble_protocol_retry_backoff"
                if category == "protocol"
                else "ble_retry_backoff"
            )
        now = self.hass.loop.time()
        cloud_allowed = state.secondary_failed(
            now=now,
            terminal=terminal,
            reason=reason,
            previously_healthy=previously_healthy,
        )
        self._cloud_permission(code, cloud_allowed)
        if not state.blocked and state.retry_at == now:
            # Run after this acquisition releases admission and clears its task handle.
            self.hass.loop.call_soon(self._tick_transports)

    @callback
    def _publish_information(self, code: str, state: StoveTransportState) -> None:
        """Bridge independent information captures into the ordinary entity listeners."""
        if (
            not self._ble_connected(code)
            or state.source.controller is None
            or state.source.information is None
            or not state.source.information.last_update_success
        ):
            return
        self._wire_readings(
            code,
            self.stoves[code],
            state,
            information_data=state.source.controller.information,
        )
        state.source.operations.publish_information(state.source.controller.information)
        self._update_devices()
        self.async_update_listeners()

    async def _async_refresh_information(
        self, code: str, state: StoveTransportState
    ) -> None:
        """Keep independent information reads and failure cleanup inside lifecycle admission."""
        async with self._transport_lock:
            if (
                not state.source.reserved
                or state.source.controller is None
                or self._transports_stopped
            ):
                raise UpdateFailed("BLE information is inactive for this stove")
            previously_healthy = state.phase == "ble" and state.failures == 0
            try:
                await state.source.controller.async_refresh_information()
            except (BleakError, TimeoutError, ValueError) as error:
                self._retain_ble_failure(state, error, "information")
                if await self._release_ble(state, preserve_failure=True):
                    self._record_ble_failure(
                        code, state, previously_healthy=previously_healthy
                    )
                self._log_ble_failure(code, state, error)
                self.async_update_listeners()
                raise UpdateFailed("BLE information acquisition failed") from error

    def _cloud_marker(self, code: str) -> int | None:
        if not self.has_cloud_stove(code):
            return None
        status = self.cloud_stove(code).Status
        if status is None:
            return None
        # LastSTDT is a provisional server observation, never host time or proof.
        return status.last_stdt if type(status.last_stdt) is int else None

    def _tick_transports(self) -> None:
        if self._transport_lock.locked() or self._transports_stopped:
            return
        now = self.hass.loop.time()
        for code, state in self.transports.items():
            if (
                state.source.task is not None
                or state.mode is BleConnectionPreference.CLOUD_ONLY
            ):
                continue
            cloud = self.cloud_stove(code) if self.has_cloud_stove(code) else None
            previous_phase = state.phase
            action = state.next_action(
                now=now,
                eligible=self._ble_eligible(code),
                enabled=async_is_preview_feature_enabled(
                    self.hass, DOMAIN, PREVIEW_BLE_PAIRING
                ),
                cloud_connected=cloud is not None and cloud.is_connected,
                cloud_observed_connected=cloud is not None
                and cloud.cloud_observed_connected,
                marker=self._cloud_marker(code),
                cloud_admitted=not self.cloud_auth_failed
                and now >= self.cloud_retry_at,
            )
            if action == "cloud":
                self._cloud_permission(code, True)
                if previous_phase == "checking_cloud" and state.phase == "cloud":
                    _LOGGER.info(
                        "Cloud recovery observations accepted for %s; Cloud selected",
                        self.stoves[code].Name,
                    )
            elif action is not None:
                self._schedule_connection_update(
                    code, state, check_cloud=action == "check_cloud"
                )

    async def async_stop_transports(self) -> bool:
        """Unload only after every owned client has actually completed cleanup."""
        self._transports_stopped = True
        await self._async_cancel_connection_updates()
        for source in self.source_runtimes():
            await source.async_pause_acquisitions()
        stopped = True
        async with self._transport_lock:
            for source in self.source_runtimes():
                try:
                    await source.async_release()
                except (BleakError, TimeoutError, TransportReleaseError):
                    _LOGGER.exception(
                        "Source cleanup failed; retaining runtime ownership"
                    )
                    for state in self.transports.values():
                        if state.source is source:
                            state.cleanup_failed()
                    stopped = False
            if stopped:
                for source in self.source_runtimes():
                    await source.async_shutdown()
        return stopped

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
            await self.async_reconcile_transports()
            if any(
                self.selected_mode(code) is not BleConnectionPreference.CLOUD_ONLY
                for code in self.stoves
            ):
                self.update_interval = timedelta(seconds=DEFAULT_POLLING_INTERVAL)
            return
        independent_ble = any(
            self.selected_mode(code) is not BleConnectionPreference.CLOUD_ONLY
            and self._ble_eligible(code)
            for code in self._account.stoves
        )
        if independent_ble and (
            self.cloud_auth_failed or self.hass.loop.time() < self.cloud_retry_at
        ):
            await self.async_reconcile_transports()
            return
        try:
            await self._account.async_initialize(allow_partial=independent_ble)
            self.reconcile_features()
            await self.async_reconcile_transports()
        except MaestroAuthenticationException as err:
            if independent_ble:
                self.cloud_auth_failed = True
                assert self.config_entry is not None
                self.config_entry.async_start_reauth(self.hass)
                await self.async_reconcile_transports()
                return
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="account_invalid_auth",
            ) from err
        except MaestroConnectionException as err:
            if independent_ble:
                if err.retry_after is not None:
                    self.cloud_retry_at = self.hass.loop.time() + err.retry_after
                _LOGGER.warning(
                    "Cloud model loading is unavailable; retaining independent BLE: %s",
                    err,
                )
                await self.async_reconcile_transports()
                return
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
        await self.async_reconcile_transports()
        if self._account is None:
            self._tick_transports()
            return
        if self.cloud_auth_failed or self.hass.loop.time() < self.cloud_retry_at:
            self._tick_transports()
            return
        if self.cloud_retry_at:
            self.cloud_retry_at = 0
            for code, cloud in self._account.stoves.items():
                state = self.transports.get(code)
                if state is None:
                    cloud.set_cloud_enabled(True)
                elif not state.source.reserved:
                    cloud.set_cloud_enabled(
                        state.phase in ("cloud", "checking_cloud"),
                        observations_only=state.phase == "checking_cloud",
                    )

        cloud_connected_before = {
            code: cloud.is_connected
            for code, cloud in self._account.stoves.items()
            if (state := self.transports.get(code)) is not None
            and state.phase == "cloud"
            and state.last_failure is not None
        }
        try:
            await self._account.async_refresh()
            self.reconcile_features()
        except MaestroAuthenticationException as err:
            self._tick_transports()
            if any(
                state.effective is not BleConnectionPreference.CLOUD_ONLY
                for state in self.transports.values()
            ):
                self.cloud_auth_failed = True
                for cloud in self._account.stoves.values():
                    cloud.set_cloud_enabled(False)
                    cloud.invalidate_cloud_connection()
                assert self.config_entry is not None
                self.config_entry.async_start_reauth(self.hass)
                return
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="account_invalid_auth",
            ) from err
        except MaestroConnectionException as err:
            self._tick_transports()
            if any(
                state.effective is not BleConnectionPreference.CLOUD_ONLY
                for state in self.transports.values()
            ):
                if err.retry_after is not None:
                    self.cloud_retry_at = self.hass.loop.time() + err.retry_after
                    for cloud in self._account.stoves.values():
                        cloud.set_cloud_enabled(False)
                        cloud.invalidate_cloud_connection()
                _LOGGER.warning(
                    "Cloud update failed while an independent BLE path is eligible: %s",
                    err,
                )
                return
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="account_cannot_connect",
                translation_placeholders={"error": str(err)},
                retry_after=err.retry_after,
            ) from err
        for code, connected in cloud_connected_before.items():
            if (
                not connected
                and self.has_cloud_stove(code)
                and self.cloud_stove(code).is_connected
                and self.transports[code].phase == "cloud"
            ):
                _LOGGER.info(
                    "Cloud updates for %s resumed; readings now use Cloud",
                    self.stoves[code].Name,
                )
        self._tick_transports()

        self._prepare_counter_acquisitions()
        self._prepare_firmware_acquisitions()
        self._update_devices()

    @callback
    def _update_devices(self) -> None:
        """Publish physical metadata and confirmed Bluetooth identity, never a proxy route."""
        assert self.config_entry is not None
        registry = dr.async_get(self.hass)
        for code, stove in self.stoves.items():
            device_info = get_device_info(stove)
            address = (
                self.config_entry.data[CONF_BLE_ASSOCIATIONS][code]["address"]
                if self._ble_eligible(code)
                else None
            )
            device = registry.async_get_device_by_identifier(
                (DOMAIN, stove.UniqueCode), self.config_entry.entry_id
            )
            if device is None and address is not None:
                device = registry.async_get_or_create(
                    config_entry_id=self.config_entry.entry_id,
                    identifiers=device_info.identifiers,
                    name=device_info.name,
                    manufacturer=device_info.manufacturer,
                    model=device_info.model,
                )
            if device is not None:
                connections = {
                    connection
                    for connection in device.connections
                    if connection[0] != dr.CONNECTION_BLUETOOTH
                }
                if address is not None:
                    connections.add((dr.CONNECTION_BLUETOOTH, address))
                registry.async_update_device(
                    device.id,
                    new_connections=connections,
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
        except (BleakError, TimeoutError) as error:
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

    async def async_request_refresh(self) -> None:
        """Manual entity refresh also requests counters, without waiting for slow replies."""
        existing = tuple(
            source.counters
            for source in self.cloud_sources.values()
            if source.counters is not None
        )
        await super().async_request_refresh()
        for acquisition in existing:
            acquisition.request_refresh()

    def _prepare_counter_acquisitions(self) -> None:
        """Start native acquisition once; live updates never run an hourly scheduler."""
        if self._account is None or self._transports_stopped:
            return
        assert self.config_entry is not None
        for code, stove in self._account.stoves.items():
            if stove.Model is None or not stove.cloud_enabled:
                continue
            source = self.cloud_sources[code]
            acquisition = source.counters
            if acquisition is None:
                acquisition = MczCounterAcquisitionCoordinator(
                    self.hass, self.config_entry, stove
                )
                source.counters = acquisition
                # One bridge keeps native polling alive and publishes ordinary sensors.
                source.retain_subscription(
                    acquisition.async_add_listener(
                        partial(self._publish_cloud_readings, code)
                    )
                )
                acquisition.request_refresh()
            elif acquisition.update_interval is None:
                acquisition.update_interval = COUNTERS_UPDATE_INTERVAL
                acquisition.request_refresh()

    @callback
    def _publish_cloud_readings(self, code: str) -> None:
        """Attach first Cloud sources before retained operations notify sensor listeners."""
        if self._transports_stopped:
            return
        self.reconcile_features()
        self.async_update_listeners()

    def _prepare_firmware_acquisitions(self) -> None:
        """Start independent daily metadata requests only for confirmed M2 Cloud implementations."""
        if self._account is None or self._transports_stopped:
            return
        assert self.config_entry is not None
        for code, stove in self._account.stoves.items():
            source = self.cloud_sources[code]
            acquisition = source.firmware
            if not stove.cloud_enabled or not supports_firmware_updates(stove):
                if acquisition is not None:
                    acquisition.update_interval = None
                    acquisition._async_unsub_refresh()
                continue
            if acquisition is None:
                acquisition = MczFirmwareAcquisitionCoordinator(
                    self.hass, self.config_entry, stove
                )
                source.firmware = acquisition
                source.retain_subscription(
                    acquisition.async_add_listener(
                        partial(self._publish_cloud_readings, code)
                    )
                )
                acquisition.request_refresh()
            elif acquisition.update_interval is None:
                acquisition.update_interval = FIRMWARE_UPDATE_INTERVAL
                acquisition.request_refresh()

    async def _release_cloud(self, code: str) -> None:
        """Release per-stove Cloud work through the same guarantee as physical sources."""
        if (source := self.cloud_sources.get(code)) is not None:
            await source.async_release()

    @callback
    def request_update_refresh(self, code: str) -> None:
        """Submit an independent metadata check without starting a live update."""
        source = self.cloud_sources.get(code)
        if source is not None and (acquisition := source.firmware) is not None:
            acquisition.request_refresh()

    async def async_shutdown(self) -> None:
        """Cancel shared post-command work along with ordinary polling on unload."""
        self._commands_stopped = True
        await self.async_stop_transports()
        if (task := self._command_refresh_task) is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            self._command_refresh_task = None
        await super().async_shutdown()

    @property
    def stoves(self) -> Mapping[str, MaestroStove]:
        """Return the retained physical mapping without preparing or wiring features."""
        return self._stoves

    @callback
    def reconcile_features(self) -> None:
        """Publish model, account and cached observation changes at explicit runtime boundaries."""
        cloud_stoves = self._account.stoves if self._account is not None else {}
        for code, saved_definition in self.saved_models.items():
            if code not in cloud_stoves and code in self.cloud_sources:
                source: CloudSourceRuntime | None = self.cloud_sources.pop(code)
                assert source is not None
                source.retire()
                self._retired_sources.append(source)
                self._stoves[code] = _create_saved_model_stove(
                    saved_definition, features=self._saved_features(code)
                )
        for code, cloud_stove in cloud_stoves.items():
            if (saved := self.saved_models.get(code)) is not None and (
                saved.request.model_id != cloud_stove.ModelId
                or saved.request.sensor_set_type_id != cloud_stove.SensorSetTypeId
            ):
                raise SavedModelError(
                    "Saved model conflicts with the linked Cloud stove"
                )
            source = self.cloud_sources.get(code)
            if source is None or source.stove is not cloud_stove:
                if source is not None:
                    source.retire()
                    self._retired_sources.append(source)
                self.cloud_sources[code] = CloudSourceRuntime(cloud_stove)
                self._stoves[code] = _create_stove(
                    cloud_stove,
                    partial(self._has_ble_association, cloud_stove),
                    partial(self._ble_connected, code),
                    partial(self._ble_firmware, code),
                )
            else:
                self._stoves[code].features = prepare_cloud_features(
                    cloud_stove,
                    lambda: dt_util.DEFAULT_TIME_ZONE,
                    facts=(
                        ble_installation_facts(state.source.controller.data)
                        if (state := self.transports.get(code)) is not None
                        and state.phase == "ble"
                        and state.source.controller is not None
                        and state.source.controller.is_connected
                        else None
                    ),
                )
            self._feature_compositions.setdefault(code, ConfiguredFeatures())
            self._wire_readings(code, self._stoves[code], self.transports.get(code))
        for code in self.saved_models:
            self._feature_compositions.setdefault(code, ConfiguredFeatures())
        for code in (
            self._stoves.keys() - cloud_stoves.keys() - self.saved_models.keys()
        ):
            del self._stoves[code]
            if (source := self.cloud_sources.pop(code, None)) is not None:
                source.retire()
                self._retired_sources.append(source)

    def has_cloud_stove(self, unique_code: str) -> bool:
        """Whether this physical stove has a configured Cloud implementation."""
        return self._account is not None and unique_code in self._account.stoves

    def cloud_stove(self, unique_code: str) -> CloudStove:
        """Supply runtime wiring and raw Cloud diagnostics, never entity composition."""
        if self._account is None:
            raise FeatureUnavailable("No Cloud account is configured for this stove")
        return self._account.stoves[unique_code]


@dataclass(frozen=True)
class ConsumptionData:
    """An explicitly dated snapshot; missing history is not a zero reading."""

    date: date
    value: float | None
    last_updated: datetime


class MczCloudAcquisitionCoordinator(DataUpdateCoordinator[None]):
    """Acquire independent Cloud data into the provider cache, with no entity API.

    HA owns scheduling, debounce, retries and error publication. Only the active
    fetch is tracked because native shutdown cancels timers, not an in-flight GET.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: MczConfigEntry,
        stove: CloudStove,
        *,
        kind: str,
        interval: timedelta,
        refresh: Callable[[Callable[[], datetime]], Awaitable[None]],
    ) -> None:
        super().__init__(
            # The entry's polling switch controls live readings, not auxiliary metadata.
            hass,
            _LOGGER,
            config_entry=None,
            name=f"{config_entry.title} / {stove.Name} {kind}",
            update_interval=interval,
        )
        self._entry = config_entry
        self.stove = stove
        self._kind = kind
        self._refresh = refresh
        self._fetch_task: asyncio.Task[object] | None = None

    @callback
    def request_refresh(self) -> None:
        """Submit a native debounced request without waiting for a slow reply."""
        if (
            self._shutdown_requested
            or not self.stove.cloud_enabled
            or self._fetch_task is not None
        ):
            return
        self._entry.async_create_background_task(
            self.hass, self.async_request_refresh(), name=f"{self.name} refresh"
        )

    async def _async_update_data(self) -> None:
        self._fetch_task = asyncio.current_task()
        try:
            await self._refresh(dt_util.utcnow)
        except FeatureUnavailable as err:
            raise UpdateFailed(
                f"Cloud {self._kind} are inactive for this stove"
            ) from err
        except MaestroAuthenticationException as err:
            self._entry.async_start_reauth_if_available(self.hass)
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key=f"{self._kind}_invalid_auth"
            ) from err
        except MaestroConnectionException as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key=f"{self._kind}_cannot_connect",
                translation_placeholders={"error": str(err)},
                retry_after=err.retry_after,
            ) from err
        except (TypeError, ValueError) as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key=f"{self._kind}_invalid_response",
            ) from err
        finally:
            self._fetch_task = None

    async def async_pause(self) -> None:
        """Stop scheduling and join an active GET before changing physical transport."""
        self.update_interval = None
        self._async_unsub_refresh()
        self._debounced_refresh.async_cancel()
        if (task := self._fetch_task) is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def async_shutdown(self) -> None:
        await super().async_shutdown()
        await self.async_pause()


class MczCounterAcquisitionCoordinator(MczCloudAcquisitionCoordinator):
    """Keep hourly counters separate from live polling and firmware metadata."""

    def __init__(
        self, hass: HomeAssistant, config_entry: MczConfigEntry, stove: CloudStove
    ) -> None:
        super().__init__(
            hass,
            config_entry,
            stove,
            kind="counters",
            interval=COUNTERS_UPDATE_INTERVAL,
            refresh=stove._cloud_provider.async_refresh_counters,
        )


class MczFirmwareAcquisitionCoordinator(MczCloudAcquisitionCoordinator):
    """Acquire daily read-only metadata and join its fetch before releasing Cloud."""

    def __init__(
        self, hass: HomeAssistant, config_entry: MczConfigEntry, stove: CloudStove
    ) -> None:
        super().__init__(
            hass,
            config_entry,
            stove,
            kind="firmware",
            interval=FIRMWARE_UPDATE_INTERVAL,
            refresh=partial(
                self._refresh_metadata,
                language=hass.config.language.lower().replace("_", "-"),
            ),
        )

    async def _refresh_metadata(
        self, now: Callable[[], datetime], *, language: str
    ) -> None:
        if not supports_firmware_updates(self.stove):
            raise FeatureUnavailable("The model does not support firmware information")
        await self.stove._cloud_provider.async_refresh_firmware(now, language=language)


class MczInformationAcquisitionCoordinator(DataUpdateCoordinator[None]):
    """Schedule slow information capture on the already-owned, serialized BLE connection."""

    def __init__(
        self, owner: MczAccountCoordinator, code: str, state: StoveTransportState
    ) -> None:
        super().__init__(
            owner.hass,
            _LOGGER,
            config_entry=None,
            name=f"{owner.name} information",
            update_interval=INFORMATION_UPDATE_INTERVAL,
        )
        self.owner = owner
        self.code = code
        self.state = state
        self._fetch_task: asyncio.Task[object] | None = None

    async def _async_update_data(self) -> None:
        self._fetch_task = asyncio.current_task()
        try:
            await self.owner._async_refresh_information(self.code, self.state)
        finally:
            self._fetch_task = None

    async def async_pause(self) -> None:
        """Cancel native timers and join the actual exchange before transport handoff."""
        self.update_interval = None
        self._async_unsub_refresh()
        self._debounced_refresh.async_cancel()
        task = self._fetch_task
        if task is not None and task is not asyncio.current_task():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def async_shutdown(self) -> None:
        await super().async_shutdown()
        await self.async_pause()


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
        self._fetch_task: asyncio.Task[object] | None = None

    @property
    def yesterday(self) -> date:
        """Return yesterday in the stove's local calendar, not UTC."""
        return dt_util.now(self._time_zone).date() - timedelta(days=1)

    @callback
    def async_resume(self) -> None:
        """Resume native scheduling; retain the initial queued request with its source."""
        if self._shutdown_requested or not self.stove.cloud_enabled:
            return
        was_paused = self.update_interval is None
        self.update_interval = CONSUMPTION_UPDATE_INTERVAL
        if (
            self.data is None
            and self.last_exception is None
            and self._fetch_task is None
        ):
            assert self.config_entry is not None
            self._fetch_task = self.config_entry.async_create_background_task(
                self.hass,
                self.async_refresh(),
                name=f"{self.name} initial refresh",
                eager_start=False,
            )
        elif was_paused:
            self._schedule_refresh()

    async def _async_refresh(
        self,
        log_failures: bool = True,
        raise_on_auth_failed: bool = False,
        scheduled: bool = False,
        raise_on_entry_error: bool = False,
    ) -> None:
        """Discard inactive queued/timer work before HA changes dated cache/error state."""
        try:
            if not self.stove.cloud_enabled:
                self._async_unsub_refresh()
                self._debounced_refresh.async_cancel()
                return
            await super()._async_refresh(
                log_failures=log_failures,
                raise_on_auth_failed=raise_on_auth_failed,
                scheduled=scheduled,
                raise_on_entry_error=raise_on_entry_error,
            )
        finally:
            if self._fetch_task is asyncio.current_task():
                self._fetch_task = None

    async def _async_update_data(self) -> ConsumptionData:
        """Request only the week needed to find yesterday's exact dated bucket."""
        self._fetch_task = asyncio.current_task()
        try:
            if not self.stove.cloud_enabled:
                raise UpdateFailed("Cloud history is inactive for this stove")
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
                async with self.stove.cloud_operation():
                    history = await self._controller.get_consumption_for_stove(
                        self.stove.UniqueCode, day
                    )
            except FeatureUnavailable as err:
                raise UpdateFailed("Cloud history is inactive for this stove") from err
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
        finally:
            self._fetch_task = None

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
        if (
            self.config_entry is not None
            and not self.config_entry.pref_disable_polling
            and self.stove.cloud_enabled
        ):
            self.config_entry.async_create_background_task(
                self.hass,
                self.async_request_refresh(),
                name=f"{self.name} midnight refresh",
            )

    async def async_pause(self) -> None:
        """Join optional HTTP work before source release waits for request admission."""
        self.update_interval = None
        self._async_unsub_refresh()
        self._debounced_refresh.async_cancel()
        if (task := self._fetch_task) is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            if self._fetch_task is task:
                self._fetch_task = None

    async def async_shutdown(self) -> None:
        """Cancel the calendar callback along with the ordinary polling timer."""
        if self._shutdown_requested:
            return
        await self.async_pause()
        if self._unsub_midnight is not None:
            self._unsub_midnight()
            self._unsub_midnight = None
        await super().async_shutdown()
