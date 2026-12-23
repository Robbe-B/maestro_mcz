"""Present resolved boolean stove settings in Home Assistant."""

from collections.abc import Sequence
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MczAccountCoordinator, MczConfigEntry
from .device import get_device_info
from .entity import prevent_duplicate_unique_ids
from .entity_description import StoveEntityDescription
from .entity_setup import async_watch_features, switch_features
from .maestro.features.types import Setting
from .maestro.stove import MaestroStove


class MczSwitchEntity(CoordinatorEntity[MczAccountCoordinator], SwitchEntity):
    """Send explicit boolean actions without knowing their transport encoding."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        feature: Setting[bool],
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
        self._handle_coordinator_update_internal()

    @property
    def available(self) -> bool:
        return super().available and self._feature.available

    @property
    def is_on(self) -> bool | None:
        return self._attr_is_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        with self.coordinator.command_errors():
            await self._feature.set_value(True)
            await self.coordinator.update_data_after_set()

    async def async_turn_off(self, **kwargs: Any) -> None:
        with self.coordinator.command_errors():
            await self._feature.set_value(False)
            await self.coordinator.update_data_after_set()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        self._attr_is_on = self._feature.value


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.SWITCH, async_add_entities
    )
    coordinator = entry.runtime_data.coordinator

    @callback
    def add_eligible_features(
        features: Sequence[tuple[str, Setting[bool], StoveEntityDescription]],
    ) -> None:
        async_add_entities(
            MczSwitchEntity(coordinator, code, feature, description)
            for code, feature, description in features
        )

    async_watch_features(entry, switch_features, add_eligible_features)
    async_add_entities(
        entity
        for stove in coordinator.stoves.values()
        for entity in _create_stove_entities(coordinator, stove)
    )


def _create_stove_entities(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> list[MczSwitchEntity]:
    return [
        MczSwitchEntity(coordinator, stove.UniqueCode, feature, description)
        for feature, description in switch_features(coordinator, stove)
    ]
