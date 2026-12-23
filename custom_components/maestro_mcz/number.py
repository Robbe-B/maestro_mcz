"""Present resolved numeric stove settings in Home Assistant."""

from collections.abc import Sequence

from homeassistant.components.number import DEFAULT_STEP, NumberEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MczAccountCoordinator, MczConfigEntry
from .device import get_device_info
from .entity import prevent_duplicate_unique_ids
from .entity_description import StoveEntityDescription
from .entity_setup import async_watch_features, number_features
from .maestro.features.types import NumericSetting
from .maestro.stove import MaestroStove


class MczNumberEntity(CoordinatorEntity[MczAccountCoordinator], NumberEntity):
    """Adapt semantic values and bounds; command encoding belongs to the feature."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        feature: NumericSetting,
        description: StoveEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self._stove = coordinator.stoves[stove_unique_code]
        self._feature = feature
        self._description = description
        self._prop = description.identity_suffix
        self._attr_unique_id = f"{stove_unique_code}-{description.identity_suffix}"
        self._attr_translation_key = description.translation_key
        if description.translation_key is None:
            self._attr_name = description.name
        self._attr_device_info = get_device_info(self._stove)
        self._attr_device_class = description.number_device_class
        self._attr_native_unit_of_measurement = description.unit
        self._attr_mode = description.number_mode
        self._attr_entity_registry_enabled_default = description.enabled_by_default
        self._attr_entity_category = description.category
        self._handle_coordinator_update_internal()

    @property
    def available(self) -> bool:
        return super().available and self._feature.available

    @property
    def native_value(self) -> float | None:
        return self._attr_native_value

    async def async_set_native_value(self, value: float) -> None:
        with self.coordinator.command_errors():
            if not self._feature.writable:
                raise ServiceValidationError(
                    translation_domain=DOMAIN, translation_key="feature_unavailable"
                )
            await self._feature.set_value(value)
            await self.coordinator.update_data_after_set()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        bounds = self._feature.bounds
        if bounds is not None:
            self._attr_native_min_value = bounds.minimum
            self._attr_native_max_value = bounds.maximum
            self._attr_native_step = (
                self._description.step
                if self._description.step is not None
                else DEFAULT_STEP
            )
        value = self._feature.value
        # Equivalent whole-valued observations must not change HA's state string.
        self._attr_native_value = (
            int(value) if isinstance(value, float) and value.is_integer() else value
        )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.NUMBER, async_add_entities
    )
    coordinator = entry.runtime_data.coordinator

    @callback
    def async_add_features(
        features: Sequence[tuple[str, NumericSetting, StoveEntityDescription]],
    ) -> None:
        async_add_entities(
            MczNumberEntity(coordinator, code, feature, description)
            for code, feature, description in features
        )

    async_watch_features(entry, number_features, async_add_features)
    async_add_entities(
        entity
        for stove in coordinator.stoves.values()
        for entity in _create_stove_entities(coordinator, stove)
    )


def _create_stove_entities(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> list[MczNumberEntity]:
    return [
        MczNumberEntity(coordinator, stove.UniqueCode, feature, description)
        for feature, description in number_features(coordinator, stove)
    ]
