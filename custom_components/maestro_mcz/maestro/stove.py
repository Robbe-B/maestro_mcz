"""Give entities one stove object while keeping live Cloud requests separate."""

import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import ClassVar

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo

from ..const import DOMAIN, M1_BOARD_TYPES, MANUFACTURER
from .cloud.controller.controller import (
    MaestroAuthenticationException,
    MaestroConnectionException,
)
from .cloud.controller.controller_interface import MaestroControllerInterface
from .cloud.model_value_reader import (
    get_response_value,
    is_feature_supported,
    normalize_sensor_value,
)
from .cloud.provider import CloudStoveProvider
from .cloud.requests.activate_program import ProgramCommand
from .cloud.responses.model import (
    Model,
    ModelConfiguration,
    SensorConfiguration,
    SensorConfigurationMultipleModes,
)
from .cloud.responses.state import State as StateResponse
from .cloud.responses.status import Status as StatusResponse
from .cloud.responses.stove_info import StoveInfo
from .models.model_definitions import SUPPORTED_CURRENT_STATES
from .models.models_types import (
    MczConfigItem,
    MczStoveModelGeneration,
    SensorMczConfigItem,
)

_LOGGER = logging.getLogger(__name__)

type ModelFetchedCallback = Callable[[str, str, str, Model], Awaitable[None]]


def get_control_names(definition: MczConfigItem) -> tuple[str, ...]:
    """Try declared names against the model, independently of the detected generation."""
    if (
        definition.sensor_set_name_m1 is not None
        or definition.sensor_set_name_m2 is not None
    ):
        # Keep the original M2-before-M1 priority without changing the shared definition.
        names: tuple[str | None, ...] = (
            definition.sensor_set_name_m2,
            definition.sensor_set_name_m1,
        )
    else:
        names = (definition.sensor_set_name,)
    return tuple(name for name in names if name is not None)


@dataclass
class MaestroStoveDeviceMetadata:
    """Retain device identity and derive firmware/database diagnostic metadata.

    Adapt those details to Home Assistant DeviceInfo without fetching replies,
    scheduling updates or interpreting operating states.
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
        model_generation: MczStoveModelGeneration,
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
        if board_type is None and model_generation is not MczStoveModelGeneration.M1:
            board_type = status.sm_nome_app
        if isinstance(board_type, str) and board_type.strip():
            self.board_type = board_type
        firmware = status.sm_vs_app
        if isinstance(firmware, str) and firmware.strip():
            self.firmware_version = firmware
        is_m1 = (
            model_generation is MczStoveModelGeneration.M1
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

    def get_device_info(
        self, *, unique_code: str, name: str, model_name: str | None
    ) -> DeviceInfo:
        """Map stove identity and retained motherboard details to Home Assistant."""
        device_info = DeviceInfo(
            identifiers={(DOMAIN, unique_code)},
            name=name,
            manufacturer=MANUFACTURER,
            model=model_name,
        )
        if self.serial_number is not None:
            device_info.serial_number = self.serial_number
        if self.software_version is not None:
            device_info.sw_version = self.software_version
        return device_info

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


class MaestroStove:
    """Give entities one stove object for identity, readings, and user commands.

    Keep model matching and reading interpretation here; CloudStoveProvider
    handles the actual live requests. MaestroAccount owns the list of linked
    stoves, and coordinators decide when to refresh them.
    Displaying a value must not rewrite the original replies or model controls.
    Report unfamiliar operating values only when read, once per value for this
    stove's lifetime.
    """

    def __init__(
        self,
        controller: MaestroControllerInterface,
        stove: StoveInfo,
        on_authentication_failed: Callable[[], None] | None = None,
        *,
        on_model_fetched: ModelFetchedCallback | None = None,
    ) -> None:
        """Prepare one linked stove without fetching its model or live readings.

        Reuse the account's controller for both model loading and the cloud
        provider, so creating a provider does not create a separate login.
        """
        self._node = stove.node
        self._controller: MaestroControllerInterface = controller
        self._on_authentication_failed = on_authentication_failed
        self._on_model_fetched = on_model_fetched
        self._model: Model | None = None
        self._cloud_provider = CloudStoveProvider(
            controller,
            device_id=self.Id,
            name=self.Name,
            model_id=self.ModelId,
            sensor_set_type_id=self.SensorSetTypeId,
        )
        self._device_metadata = MaestroStoveDeviceMetadata()
        self._warned_states: set[str] = set()

    async def async_init(self) -> None:
        """Load the model needed to discover controls before the first live refresh."""
        await self._getStoveModel()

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
    def Model(self) -> Model | None:
        """Return the stove model."""
        return self._model

    def get_sensor_value(
        self,
        config: SensorMczConfigItem,
    ) -> bool | int | float | str | None:
        """Interpret a cached reading without changing its original response."""
        raw_value = get_response_value(
            config,
            self.State,
            self.Status,
            self.model_generation,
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
    def model_generation(self) -> MczStoveModelGeneration:
        """Recognize known M1 boards or their ping command, otherwise use M2+."""
        # Catalogue generation labels describe feature definitions, not stove identity.
        # Matching a feature must not reclassify the stove.
        if self.Model is None:
            return MczStoveModelGeneration.M2_PLUS

        # Older M1 models can omit PING STOVE. Their known board identity still
        # selects M1 probe-input rules, rather than M2 installation numbers.
        if self.SensorSetTypeId in M1_BOARD_TYPES:
            return MczStoveModelGeneration.M1

        find_ping = (
            self.get_sensor_configuration_by_model_configuration_name_and_sensor_name
        )
        if find_ping("PING STOVE", "m1_cod_for_spe_mqtt") is not None:
            return MczStoveModelGeneration.M1

        return MczStoveModelGeneration.M2_PLUS

    async def _getStoveModel(self) -> None:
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
        m1_ping = (
            self.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                "PING STOVE", "m1_cod_for_spe_mqtt"
            )
        )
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
        commands: list[ProgramCommand],
        callback_on_success: Callable[[], None] | None = None,
    ) -> None:
        """Send user commands and turn cloud failures into clear Home Assistant errors.

        Rejected credentials also request account reauthentication when an
        account callback is available. Do not report success or send an extra
        command when dispatch fails.
        """
        try:
            await self._cloud_provider.async_activate_program(
                configuration_id, commands, callback_on_success
            )
        except MaestroAuthenticationException as err:
            if self._on_authentication_failed is not None:
                self._on_authentication_failed()
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_invalid_auth",
            ) from err
        except MaestroConnectionException as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err

    def get_device_info(self) -> DeviceInfo:
        """Return the stove's identity and retained motherboard details."""
        assert self.Model is not None
        return self._device_metadata.get_device_info(
            unique_code=self.UniqueCode,
            name=self.Name,
            model_name=self.Model.model_name,
        )

    @property
    def device_metadata(self) -> MaestroStoveDeviceMetadata:
        """Return the stove's prepared device details and diagnostic readings."""
        return self._device_metadata

    def get_model_configuration_by_model_configuration_name(
        self, model_configuration_name: str
    ) -> ModelConfiguration | None:
        """Get the model configuration by the name of the model configuration."""
        assert self.Model is not None
        assert self.Model.model_configurations is not None
        return next(
            (
                x
                for x in self.Model.model_configurations
                if x.configuration_name is not None
                and model_configuration_name is not None
                and x.configuration_name.lower().strip()
                == model_configuration_name.lower().strip()
            ),
            None,
        )

    def get_sensor_configuration_by_model_configuration_name_and_sensor_name(
        self, model_configuration_name: str, sensor_name: str | None
    ) -> SensorConfiguration | None:
        """Get the sensor configuration by the name of the model configuration and sensor name."""
        model_configuration = self.get_model_configuration_by_model_configuration_name(
            model_configuration_name
        )
        if model_configuration is None:
            return None

        assert model_configuration.configurations is not None
        sensor_configuration = next(
            (
                x
                for x in model_configuration.configurations
                if x.sensor_name is not None
                and sensor_name is not None
                and x.sensor_name.lower() == sensor_name.lower()
            ),
            None,
        )
        if sensor_configuration is not None:
            return SensorConfiguration(
                sensor_configuration, model_configuration.configuration_id
            )
        return None

    def is_feature_supported(
        self,
        definition: MczConfigItem,
        *,
        measured_temperature: bool | None = None,
    ) -> bool:
        """Check declared support through the cached Cloud response boundary."""
        return is_feature_supported(
            definition,
            self.Model.model_name if self.Model is not None else None,
            self.model_generation,
            self.State,
            measured_temperature=measured_temperature,
        )

    def require_feature_support(self, *definitions: MczConfigItem) -> None:
        """Reject stale commands even before the next entity state update."""
        if not all(self.is_feature_supported(definition) for definition in definitions):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="feature_unavailable"
            )

    def get_first_matching_sensor_configuration_by_model_configuration_name_and_sensor_name[
        T: MczConfigItem
    ](
        self, mcz_config_items_list_to_match: Sequence[T]
    ) -> tuple[T, SensorConfiguration] | None:
        """Get the first sensor configuration matching by the name of the model configuration and sensor name."""
        for x in mcz_config_items_list_to_match:
            # Advertised commands alone do not prove this installation supports them.
            if not self.is_feature_supported(x):
                continue
            if x.sensor_set_config_name is not None:
                matching_configuration = self.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                    x.sensor_set_config_name, x.sensor_set_name
                )
                if matching_configuration is not None:
                    return (x, matching_configuration)
        return None

    def get_all_matching_sensor_configurations_by_model_configuration_name_and_sensor_name[
        T: MczConfigItem
    ](
        self, mcz_config_items_list_to_match: Sequence[T]
    ) -> list[tuple[T, SensorConfiguration]] | None:
        """Get the all sensor configurations matching by the name of the model configuration and sensor name."""
        temp_list = []
        for x in mcz_config_items_list_to_match:
            if not self.is_feature_supported(x):
                continue
            if x.sensor_set_config_name is not None:
                matching_configuration = self.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                    x.sensor_set_config_name, x.sensor_set_name
                )
                if matching_configuration is not None:
                    temp_list.append((x, matching_configuration))
        if temp_list:
            return temp_list
        return None

    def get_all_matching_sensor_for_all_configurations_by_model_mode_and_sensor_name[
        T: MczConfigItem
    ](
        self, mcz_config_items_list_to_match: Sequence[T]
    ) -> list[tuple[T, SensorConfigurationMultipleModes]] | None:
        """Get the all sensor configurations matching for the matching mode by the name of the model configuration and sensor name."""
        temp_list = []
        for x in mcz_config_items_list_to_match:
            if not self.is_feature_supported(x):
                continue
            temp_mode_configurations: dict[str, SensorConfiguration] = {}
            if x.mode_to_configuration_name_mapping is not None:
                for mode in x.mode_to_configuration_name_mapping:
                    matching_configuration = self.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                        x.mode_to_configuration_name_mapping[mode], x.sensor_set_name
                    )
                    if matching_configuration is not None:
                        temp_mode_configurations[mode] = matching_configuration
            if (
                temp_mode_configurations is not None
                and len(temp_mode_configurations) > 0
            ):
                temp_list.append(
                    (x, SensorConfigurationMultipleModes(temp_mode_configurations))
                )
        if temp_list:
            return temp_list
        return None

    def get_supported_sensor_configurations[T: MczConfigItem](
        self, definitions: Sequence[T]
    ) -> list[tuple[T, SensorConfiguration]] | None:
        """Select declared generation-specific commands, then match their advertised names."""
        matches = []
        for definition in definitions:
            if not self.is_feature_supported(definition):
                continue
            if definition.sensor_set_config_name is None:
                continue
            for sensor_name in get_control_names(definition):
                configuration = self.get_sensor_configuration_by_model_configuration_name_and_sensor_name(
                    definition.sensor_set_config_name, sensor_name
                )
                if configuration is not None:
                    matches.append((definition, configuration))
        return matches or None

    def get_first_supported_sensor_configuration[T: MczConfigItem](
        self, definitions: Sequence[T]
    ) -> tuple[T, SensorConfiguration] | None:
        """Find the first supported generation-specific command in catalogue order."""
        for definition in definitions:
            matches = self.get_supported_sensor_configurations([definition])
            if matches:
                return matches[0]
        return None
