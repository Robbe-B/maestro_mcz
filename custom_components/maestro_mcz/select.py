"""Present resolved stove choices without interpreting Cloud model mappings."""

from collections.abc import Sequence

from homeassistant.components.select import SelectEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MczAccountCoordinator, MczConfigEntry
from .device import get_device_info
from .entity import prevent_duplicate_unique_ids
from .entity_description import StoveEntityDescription
from .entity_setup import async_watch_features, choice_features
from .maestro.features.types import ChoiceSetting
from .maestro.stove import MaestroStove


class MczSelectEntity(CoordinatorEntity[MczAccountCoordinator], SelectEntity):
    """Keep translated option presentation independent of command addresses."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        feature: ChoiceSetting,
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
        self._attr_entity_registry_enabled_default = description.enabled_by_default
        self._attr_entity_category = description.category
        self._attr_options = list(feature.options)
        self._handle_coordinator_update_internal()

    @property
    def available(self) -> bool:
        return super().available and self._feature.available

    @property
    def current_option(self) -> str | None:
        return self._attr_current_option

    async def async_select_option(self, option: str) -> None:
        with self.coordinator.command_errors():
            await self._feature.set_value(option)
            await self.coordinator.update_data_after_set()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        self._attr_options = list(self._feature.options)
        self._attr_current_option = self._feature.value


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.SELECT, async_add_entities
    )
    coordinator = entry.runtime_data.coordinator

    @callback
    def add_eligible_features(
        features: Sequence[tuple[str, ChoiceSetting, StoveEntityDescription]],
    ) -> None:
        async_add_entities(
            MczSelectEntity(coordinator, code, feature, description)
            for code, feature, description in features
        )

    async_watch_features(entry, choice_features, add_eligible_features)
    async_add_entities(
        entity
        for stove in coordinator.stoves.values()
        for entity in _create_stove_entities(coordinator, stove)
    )


def _create_stove_entities(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> list[MczSelectEntity]:
    return [
        MczSelectEntity(coordinator, stove.UniqueCode, feature, description)
        for feature, description in choice_features(coordinator, stove)
    ]
