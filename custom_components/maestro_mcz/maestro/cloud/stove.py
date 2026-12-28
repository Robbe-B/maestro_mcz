"""Own one Cloud stove's model, protocol compatibility and retained identity."""

import logging
from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar

from ...const import M1_BOARD_TYPES
from ..features.errors import FeatureUnavailable
from ..features.identity import StoveIdentity
from .binding_types import (
    CloudFeatureBinding,
    CloudSensorReadingBinding,
    StoveGeneration,
)
from .controller.controller_interface import MaestroControllerInterface
from .feature_bindings import SUPPORTED_CURRENT_STATES
from .model_matching import CloudModelMatcher, get_model_generation
from .model_metadata import SavedModelDefinition, SavedModelError
from .model_value_reader import (
    get_response_value,
    normalize_sensor_value,
)
from .provider import CloudStoveProvider
from .requests.activate_program import ProgramCommand
from .responses.counters import Counters
from .responses.model import (
    Model,
    ModelConfiguration,
    SensorConfiguration,
    SensorConfigurationMultipleModes,
)
from .responses.state import State as StateResponse
from .responses.status import Status as StatusResponse
from .responses.stove_info import StoveInfo

if TYPE_CHECKING:
    from .model_features import CloudModelFeatures

_LOGGER = logging.getLogger(__name__)

type ModelFetchedCallback = Callable[[str, str, str, Model], Awaitable[None]]


@dataclass
class MaestroStoveDeviceMetadata:
    """Retain device identity and derive firmware/database diagnostic metadata.

    Decode reported device details without fetching replies or constructing HA metadata.
    """

    _DATABASE_NAMES: ClassVar[dict[int, str]] = dict(
        enumerate(
            (
                "TA08",
                "TC08",
                "SA10",
                "SC10",
                "SC12",
                "SC14",
                "SL08",
                "SA08",
                "TA08-BRI",
                "SC08",
                "IK70-BRI",
                "IK80-BRI",
                "SC12-BRI",
                "LU10-BRI",
                "SL07",
                "LO08",
                " BT60",
                "BT70",
                "PH14",
                "IS07-BRI",
                "CO09",
                "ST12",
                "SC14-BRI",
                "TE06",
                "CUTHDE08",
                "SC14-MAT",
                "SC24-HYD",
                "SC16-HYD",
                "SC12-HYD",
                "IPV60",
                "IPV70",
                "JZ30-HYD",
                "VI09",
                "VI11",
                "FPC09",
                "FPC11",
                "FLOW10",
                "AKI16-HY",
                "AKI24-HY",
                "GR14",
                "VI90-H24",
                "AV12-BRI",
                "VI90-H16",
                "SL07-C",
                "IS07-B-C",
                "SA08-C",
                "SA08-C",
                "PH14-C",
                "VALMO-BR",
            ),
            start=1,
        )
    )

    serial_number: str | None = None
    board_type: str | None = None
    firmware_version: str | None = None
    active_database: str | None = None
    panel_firmware: str | None = None

    @property
    def software_version(self) -> str | None:
        """Combine known board type and firmware without inventing a version."""
        if self.firmware_version is None:
            return None
        if self.board_type is not None:
            return f"{self.board_type}.{self.firmware_version}"
        return self.firmware_version

    def update_from_status(
        self,
        status: StatusResponse | None,
        sensor_set_type_id: str,
        model_generation: StoveGeneration,
    ) -> None:
        """Retain motherboard identity and refresh the currently reported diagnostics."""
        self.active_database = None
        self.panel_firmware = None
        if status is None:
            return
        serial_number = status.sm_sn
        if isinstance(serial_number, str) and serial_number.strip():
            self.serial_number = serial_number
        board_type = M1_BOARD_TYPES.get(sensor_set_type_id)
        if board_type is None and model_generation is not StoveGeneration.M1:
            board_type = status.sm_nome_app
        if isinstance(board_type, str) and board_type.strip():
            self.board_type = board_type
        firmware = status.sm_vs_app
        if isinstance(firmware, str) and firmware.strip():
            self.firmware_version = firmware
        is_m1 = (
            model_generation is StoveGeneration.M1
            or sensor_set_type_id in M1_BOARD_TYPES
        )
        self.active_database = self._get_database_name(
            status.nome_banca_dati_sel, is_m1
        )
        if not is_m1 and isinstance(status.mc_vs_app, str) and status.mc_vs_app.strip():
            self.panel_firmware = status.mc_vs_app

    def _get_database_name(self, value: str | int | None, is_m1: bool) -> str | None:
        """Resolve supported numeric identifiers or preserve a reported database name."""
        if type(value) is int and is_m1:
            return self._DATABASE_NAMES.get(value)
        if isinstance(value, str) and value.strip() and not value.strip().isdecimal():
            return value
        return None

    def get_sensor_value(self, name: str) -> str | None:
        """Return a prepared diagnostic without exposing response or model handling."""
        match name:
            case "sm_vs_app":
                return self.software_version
            case "nome_banca_dati_sel":
                return self.active_database
            case "mc_vs_app":
                return self.panel_firmware
            case _:
                raise ValueError(f"Unknown system information sensor: {name}")


class CloudStove:
    """Own one Cloud stove's model, cached responses and command access.

    CloudModelMatcher owns model matching; CloudStoveProvider handles live
    requests. Feature implementations use this object, not Home Assistant
    entities. MaestroAccount owns linked stoves; coordinators schedule refreshes.
    Displaying a value must not rewrite the original replies or model controls.
    Report unfamiliar operating values only when read, once per value for this
    stove's lifetime.
    """

    def __init__(
        self,
        controller: MaestroControllerInterface,
        stove: StoveInfo,
        *,
        on_model_fetched: ModelFetchedCallback | None = None,
    ) -> None:
        """Prepare one linked stove without fetching its model or live readings.

        Reuse the account's controller for both model loading and the cloud
        provider, so creating a provider does not create a separate login.
        """
        self._node = stove.node
        self._controller: MaestroControllerInterface = controller
        self._on_model_fetched = on_model_fetched
        self._model: Model | None = None
        self.saved_model: SavedModelDefinition | None = None
        self._model_features: CloudModelFeatures | None = None
        self._device_metadata = MaestroStoveDeviceMetadata()
        self._cloud_provider = CloudStoveProvider(
            controller,
            identity=self.identity,
            device_id=self.Id,
            name=self.Name,
            model_id=self.ModelId,
            sensor_set_type_id=self.SensorSetTypeId,
        )
        self._warned_states: set[str] = set()

    @property
    def controller(self) -> MaestroControllerInterface:
        """Expose the injected account controller for runtime's scoped lifecycle wiring."""
        return self._controller

    async def async_init(self) -> None:
        """Load the model needed to discover controls before the first live refresh."""
        if self.saved_model is None:
            await self._load_model()

    def use_saved_model(self, saved: SavedModelDefinition) -> None:
        """Attach validated metadata for an explicit BLE-only startup, never live replies."""
        if (
            saved.request.identity.unique_code != self.UniqueCode
            or saved.request.model_id != self.ModelId
            or saved.request.sensor_set_type_id != self.SensorSetTypeId
        ):
            raise SavedModelError("Saved model conflicts with the configured stove")
        self._model = saved.model
        self.saved_model = saved

    @property
    def cloud_enabled(self) -> bool:
        return self._cloud_provider.live_enabled

    @property
    def cloud_polling_enabled(self) -> bool:
        return self._cloud_provider.enabled

    @property
    def cloud_observed_connected(self) -> bool:
        return self._cloud_provider.observed_connected

    def set_cloud_enabled(
        self, enabled: bool, *, observations_only: bool = False
    ) -> None:
        """Apply runtime permission without manufacturing or replacing cached replies."""
        self._cloud_provider.set_enabled(enabled, observations_only=observations_only)

    def invalidate_cloud_connection(self) -> None:
        self._cloud_provider.invalidate_connection()

    def cloud_operation(
        self, *, allow_recovery_check: bool = False
    ) -> AbstractAsyncContextManager[None]:
        """Use controller-owned admission for this stove's live requests and history."""
        return self._cloud_provider.lifecycle.operation(
            allow_recovery_check=allow_recovery_check
        )

    @property
    def is_connected(self) -> bool:
        """Report online only when both the cloud service and the stove are reachable."""
        return (
            self.is_integration_connected_to_cloud and self.is_stove_connected_to_cloud
        )

    @property
    def is_stove_connected_to_cloud(self) -> bool:
        """Return the connection status of the stove to the cloud."""
        return self._cloud_provider.is_stove_connected

    @property
    def is_integration_connected_to_cloud(self) -> bool:
        """Return the connection status of the integration to the cloud."""
        return self._cloud_provider.is_cloud_connected

    @property
    def Id(self) -> str:
        """Return the stove ID."""
        assert self._node is not None and self._node.id is not None
        return self._node.id

    @property
    def ModelId(self) -> str:
        """Return the model ID."""
        assert self._node is not None and self._node.model_id is not None
        return self._node.model_id

    @property
    def SensorSetTypeId(self) -> str:
        """Return the sensor set type ID."""
        assert self._node is not None and self._node.sensor_set_type_id is not None
        return self._node.sensor_set_type_id

    @property
    def Name(self) -> str:
        """Return the stove name."""
        assert self._node is not None and self._node.name is not None
        return self._node.name

    @property
    def mac_address_ble(self) -> str | None:
        """Return the cached Cloud-reported BLE address, not a verified BLE identity."""
        assert self._node is not None
        return self._node.mac_address_ble

    @property
    def UniqueCode(self) -> str:
        """Return the stove unique code."""
        assert self._node is not None and self._node.unique_code is not None
        return self._node.unique_code

    @property
    def time_zone_iana(self) -> str | None:
        """Return the cloud's timezone for calendar-based history."""
        assert self._node is not None
        return self._node.time_zone_iana

    @property
    def State(self) -> StateResponse | None:
        """Return the stove state."""
        return self._cloud_provider.state

    @property
    def Status(self) -> StatusResponse | None:
        """Return the stove status."""
        return self._cloud_provider.status

    @property
    def Counters(self) -> Counters | None:
        """Return the independently cached lifetime counters."""
        return self._cloud_provider.counters

    @property
    def Model(self) -> Model | None:
        """Return the stove model."""
        return self._model

    def get_sensor_value(
        self,
        config: CloudSensorReadingBinding,
    ) -> bool | int | float | str | None:
        """Interpret a cached reading without changing its original response."""
        raw_value = get_response_value(
            config,
            self.State,
            self.Status,
            self.model_generation,
            counters=self.Counters,
        )
        value = normalize_sensor_value(config, raw_value)
        if (
            config.sensor_get_name == "state"
            and self.is_integration_connected_to_cloud
            and isinstance(raw_value, str)
            and raw_value.strip()
            and raw_value not in {"unknown", "unavailable"}
            and value not in SUPPORTED_CURRENT_STATES
            and raw_value not in self._warned_states
        ):
            self._warned_states.add(raw_value)
            _LOGGER.warning(
                "Current state %r is unrecognized (model=%r, generation=%s). "
                "This does not necessarily indicate a stove fault. "
                "Please report it at https://github.com/Robbe-B/maestro_mcz/issues",
                raw_value,
                self.Model.model_name if self.Model is not None else None,
                self.model_generation.name,
            )
        return value

    @property
    def model_generation(self) -> StoveGeneration:
        """Recognize known M1 boards or their ping command, otherwise use M2+."""
        return get_model_generation(self.Model, self.SensorSetTypeId)

    async def _load_model(self) -> None:
        """Fetch the cloud model and notify the optional model-saving callback.

        Saving belongs outside live communication. Finish the callback before
        returning so a later failed reading does not prevent the save attempt.
        """
        self._model = await self._controller.get_stove_model_for_stove(
            self.ModelId, self.Name
        )
        if self._model is not None and self._on_model_fetched is not None:
            await self._on_model_fetched(
                self.UniqueCode, self.ModelId, self.SensorSetTypeId, self._model
            )

    async def refresh(self) -> None:
        """Match the stove's read command and delegate live requests to the provider.

        Model matching stays here; the provider handles request order and cloud
        failures. Process each returned status through the callback so device
        details survive even when the separate state request fails.
        """
        async with self.cloud_operation(allow_recovery_check=True):
            m1_ping = self.find_control("PING STOVE", "m1_cod_for_spe_mqtt")
            await self._cloud_provider.async_refresh(
                m1_ping, on_status_received=self._update_device_metadata
            )

    def _update_device_metadata(self, status: StatusResponse | None) -> None:
        """Update known serial and firmware details from a received status reply."""
        self._device_metadata.update_from_status(
            status, self.SensorSetTypeId, self.model_generation
        )

    async def activateProgram(
        self,
        sensor_id: str | None,
        configuration_id: str | None,
        value: object,
        callback_on_success: Callable[[], None] | None = None,
    ) -> None:
        """Send one user setting through the same path used for command batches."""
        await self.activateProgramMultipleCommands(
            configuration_id, [ProgramCommand(sensor_id, value)], callback_on_success
        )

    async def activateProgramMultipleCommands(
        self,
        configuration_id: str | None,
        commands: list[ProgramCommand] | Callable[[], list[ProgramCommand]],
        callback_on_success: Callable[[], None] | None = None,
    ) -> None:
        """Admit once, then prepare current commands without replaying a failed dispatch.

        Prepared operations validate model permission and encode values here, after
        queued requests and refreshes have finished. Fixed command batches retain
        their existing behavior; the HA boundary still translates failures.
        """
        async with self.cloud_operation():
            await self._cloud_provider.async_activate_program(
                configuration_id,
                commands() if callable(commands) else commands,
                callback_on_success,
            )

    @property
    def identity(self) -> StoveIdentity:
        """Expose physical identity independently of Cloud addresses and HA."""
        return StoveIdentity(
            unique_code=self.UniqueCode,
            name=self.Name,
            model_name=self.Model.model_name if self.Model is not None else None,
            serial_number=self._device_metadata.serial_number,
            software_version=self._device_metadata.software_version,
        )

    @property
    def device_metadata(self) -> MaestroStoveDeviceMetadata:
        """Return the stove's prepared device details and diagnostic readings."""
        return self._device_metadata

    def find_group(self, group_name: str) -> ModelConfiguration | None:
        return self.model_matcher.find_group(group_name)

    def find_control(
        self, group_name: str, sensor_name: str | None
    ) -> SensorConfiguration | None:
        return self.model_matcher.find_control(group_name, sensor_name)

    def is_feature_supported(
        self,
        binding: CloudFeatureBinding,
        *,
        measured_temperature: bool | None = None,
    ) -> bool:
        return self.model_matcher.is_feature_supported(
            binding, measured_temperature=measured_temperature
        )

    @property
    def model_matcher(self) -> CloudModelMatcher:
        """Match controls against the current Cloud model and installation."""
        return CloudModelMatcher(self.Model, self.State, self.model_generation)

    def require_feature_support(self, *bindings: CloudFeatureBinding) -> None:
        """Reject stale commands even before the next entity state update."""
        if not all(self.is_feature_supported(binding) for binding in bindings):
            raise FeatureUnavailable()

    def match_first[T: CloudFeatureBinding](
        self, bindings: Sequence[T]
    ) -> tuple[T, SensorConfiguration] | None:
        return self.model_matcher.match_first(bindings)

    def match_all[T: CloudFeatureBinding](
        self, bindings: Sequence[T]
    ) -> list[tuple[T, SensorConfiguration]] | None:
        return self.model_matcher.match_all(bindings)

    def match_by_mode[T: CloudFeatureBinding](
        self, bindings: Sequence[T]
    ) -> list[tuple[T, SensorConfigurationMultipleModes]] | None:
        return self.model_matcher.match_by_mode(bindings)

    def match_supported[T: CloudFeatureBinding](
        self, bindings: Sequence[T]
    ) -> list[tuple[T, SensorConfiguration]] | None:
        return self.model_matcher.match_supported(bindings)

    def match_first_supported[T: CloudFeatureBinding](
        self, bindings: Sequence[T]
    ) -> tuple[T, SensorConfiguration] | None:
        return self.model_matcher.match_first_supported(bindings)
