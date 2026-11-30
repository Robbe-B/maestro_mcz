"""Platform for Number integration."""

from __future__ import annotations

from homeassistant.components.number import (
    DEFAULT_MAX_VALUE,
    DEFAULT_MIN_VALUE,
    DEFAULT_STEP,
    NumberEntity,
)
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MczAccountCoordinator, MczConfigEntry
from .entity import prevent_duplicate_unique_ids
from .maestro.cloud.model_value_reader import get_response_value
from .maestro.cloud.responses.model import SensorConfiguration
from .maestro.models import model_definitions, models_types
from .maestro.stove import MaestroStove
from .maestro.types.enums import SensorTypeEnum


class MczNumberEntity(CoordinatorEntity[MczAccountCoordinator], NumberEntity):
    """Expose an advertised numeric setting and route typed writes through the stove.

    Use cached readings and model bounds; the coordinator owns refresh timing.
    """

    _attr_has_entity_name = True
    _attr_native_value = None
    _number_configuration: SensorConfiguration | None = None

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        supported_number: models_types.NumberMczConfigItem,
        matching_number_configuration: SensorConfiguration,
    ) -> None:
        """Initialize the number entity."""
        super().__init__(coordinator)
        self.coordinator: MczAccountCoordinator = coordinator
        self._stove: MaestroStove = coordinator.stoves[stove_unique_code]
        if supported_number.translation_key is None:
            self._attr_name = supported_number.user_friendly_name
        self._attr_native_unit_of_measurement = supported_number.unit
        self._attr_device_class = supported_number.device_class
        self._attr_unique_id = f"{stove_unique_code}-{supported_number.sensor_get_name}"
        self._attr_translation_key = supported_number.translation_key
        self._attr_device_info = self._stove.get_device_info()
        self._attr_mode = supported_number.mode
        self._prop = supported_number.sensor_get_name
        self._supported_number = supported_number
        self.entity_registry_enabled_default = supported_number.enabled_by_default
        self.entity_category = supported_number.category
        self._number_configuration = matching_number_configuration
        if matching_number_configuration.configuration.type in {
            SensorTypeEnum.INT.value,
            SensorTypeEnum.DOUBLE.value,
        }:
            self._attr_native_step = (
                supported_number.step
                if supported_number.step is not None
                else DEFAULT_STEP
            )
            self._attr_native_min_value = float(
                matching_number_configuration.configuration.min or DEFAULT_MIN_VALUE
            )
            self._attr_native_max_value = float(
                matching_number_configuration.configuration.max or DEFAULT_MAX_VALUE
            )
        self._handle_coordinator_update_internal()  # getting the initial update directly without delay

    @property
    def available(self) -> bool:
        """Require the connection and the definition's supported configuration."""
        # Check 1: coordinator is available
        if not super().available:
            return False
        # HYDRO installation configuration can change after discovery.
        return self._stove.is_connected and self._stove.is_feature_supported(
            self._supported_number
        )

    @property
    def native_value(self) -> float | None:
        return self._attr_native_value

    async def async_set_native_value(self, value: float) -> None:
        """Set the value."""
        # A stale control must not dispatch after its configuration becomes unsupported.
        if self._supported_number.installation_rule is not None and not self.available:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="feature_unavailable"
            )
        if self._number_configuration is not None:
            converted_value: float
            if (
                self._number_configuration.configuration.type
                == SensorTypeEnum.INT.value
            ):
                converted_value = int(value)
            else:
                converted_value = value

            await self._stove.activateProgram(
                self._number_configuration.configuration.sensor_id,
                self._number_configuration.configuration_id,
                converted_value,
            )
            await self.coordinator.update_data_after_set()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        if not self._stove.is_feature_supported(self._supported_number):
            self._attr_native_value = None
            return
        value = get_response_value(
            self._supported_number,
            self._stove.State,
            self._stove.Status,
            self._stove.model_generation,
        )
        assert value is None or isinstance(value, (int, float))
        self._attr_native_value = value


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up number entities from a config entry."""
    # Several command groups can describe one numeric setting.
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.NUMBER, async_add_entities
    )
    coordinator: MczAccountCoordinator = entry.runtime_data.coordinator
    entities = []
    for stove in coordinator.stoves.values():
        entities.extend(_getStoveNumberEntities(coordinator, stove))
    async_add_entities(entities)


def _getStoveNumberEntities(
    coordinator: MczAccountCoordinator,
    stove: MaestroStove,
) -> list[CoordinatorEntity[MczAccountCoordinator]]:
    """Get the number entities to create for this stove."""
    entities: list[CoordinatorEntity[MczAccountCoordinator]] = []
    supported_numbers = stove.get_supported_sensor_configurations(
        # Shared matching omits unsupported installations, not just missing commands.
        model_definitions.supported_numbers
    )
    if supported_numbers is not None:
        entities.extend(
            MczNumberEntity(
                coordinator, stove.UniqueCode, supported_number[0], supported_number[1]
            )
            for supported_number in supported_numbers
            if supported_number[0] is not None and supported_number[1] is not None
        )
    return entities
