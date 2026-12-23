"""Show water-heater temperatures and targets without independent power controls."""

from collections.abc import Sequence

from homeassistant.components.water_heater import (
    WaterHeaterEntity,
    WaterHeaterEntityFeature,
)
from homeassistant.const import (
    ATTR_TEMPERATURE,
    PRECISION_TENTHS,
    STATE_OFF,
    STATE_ON,
    Platform,
    UnitOfTemperature,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MczAccountCoordinator, MczConfigEntry
from .device import get_device_info
from .entity import prevent_duplicate_unique_ids
from .entity_description import StoveEntityDescription
from .entity_setup import async_watch_features, water_heater_features
from .maestro.features.water_heater import (
    WaterHeater,
    WaterHeaterTargetError,
    WaterHeaterTargetErrorKind,
)
from .maestro.stove import MaestroStove


class MczWaterHeaterEntity(CoordinatorEntity[MczAccountCoordinator], WaterHeaterEntity):
    """Map water-heater readings, controls and validation to Home Assistant."""

    _attr_has_entity_name = True
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        water_heater: WaterHeater,
        description: StoveEntityDescription,
    ) -> None:
        """Keep only the shared water-heater interface and entity description."""
        super().__init__(coordinator)
        self._water_heater = water_heater
        self._description = description
        self._attr_unique_id = f"{stove_unique_code}-{description.identity_suffix}"
        self._attr_translation_key = description.translation_key
        self._attr_device_info = get_device_info(coordinator.stoves[stove_unique_code])
        self.entity_registry_enabled_default = description.enabled_by_default
        self.entity_category = description.category
        if water_heater.reading_precision == 0.1:
            self._attr_precision = PRECISION_TENTHS
        self._attr_min_temp = 0.0
        self._attr_max_temp = 0.0
        self._handle_coordinator_update_internal()

    @property
    def available(self) -> bool:
        """Hide stale water-heater readings when their source or support is lost."""
        return super().available and self._water_heater.reading_available

    @property
    def current_operation(self) -> str | None:
        """Display shared stove power, not whether this water heater is heating."""
        power_on = self._water_heater.power_on
        if power_on is None:
            return None
        return STATE_ON if power_on else STATE_OFF

    async def async_set_temperature(self, **kwargs: object) -> None:
        """Translate rejected water-heater targets to existing HA messages."""
        with self.coordinator.command_errors():
            if not self.available:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="water_heater_unavailable",
                )
            try:
                await self._water_heater.set_target(kwargs.get(ATTR_TEMPERATURE))
            except WaterHeaterTargetError as error:
                translation_key = {
                    WaterHeaterTargetErrorKind.UNAVAILABLE: "water_heater_unavailable",
                    WaterHeaterTargetErrorKind.INVALID_TEMPERATURE: "water_heater_invalid_temperature",
                    WaterHeaterTargetErrorKind.WHOLE_TEMPERATURE: "water_heater_whole_temperature",
                }[error.kind]
                placeholders = None
                if error.kind is WaterHeaterTargetErrorKind.INVALID_TEMPERATURE:
                    assert error.bounds is not None
                    placeholders = {
                        "minimum": str(error.bounds[0]),
                        "maximum": str(error.bounds[1]),
                    }
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key=translation_key,
                    translation_placeholders=placeholders,
                ) from error
            await self.coordinator.update_data_after_set()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Publish the latest water-heater state."""
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        """Present independent readings, precision and target capabilities."""
        state = self._water_heater.read_state()
        self._attr_native_current_temperature = state.current_temperature
        self._attr_native_target_temperature = state.target_temperature
        self._attr_supported_features = WaterHeaterEntityFeature(0)
        self._attr_target_temperature_step = None
        if state.bounds is not None:
            self._attr_min_temp, self._attr_max_temp = state.bounds
        if state.can_set_target:
            self._attr_supported_features = WaterHeaterEntityFeature.TARGET_TEMPERATURE
            if state.whole_degree_target:
                self._attr_target_temperature_step = 1.0
            elif self._water_heater.reading_precision == 0.1:
                self._attr_target_temperature_step = PRECISION_TENTHS


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the water-heater controls supported by this installation."""
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.WATER_HEATER, async_add_entities
    )
    coordinator = entry.runtime_data.coordinator
    initial_entities = []
    for stove in coordinator.stoves.values():
        initial_entities.extend(_create_stove_entities(coordinator, stove))
    async_add_entities(initial_entities)

    @callback
    def add_eligible_features(
        features: Sequence[tuple[str, WaterHeater, StoveEntityDescription]],
    ) -> None:
        async_add_entities(
            MczWaterHeaterEntity(coordinator, code, feature, description)
            for code, feature, description in features
        )

    async_watch_features(entry, water_heater_features, add_eligible_features)


def _create_stove_entities(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> list[MczWaterHeaterEntity]:
    """Create the ordinary water-heater entities already eligible during setup."""
    return [
        MczWaterHeaterEntity(coordinator, stove.UniqueCode, feature, description)
        for feature, description in water_heater_features(coordinator, stove)
    ]
