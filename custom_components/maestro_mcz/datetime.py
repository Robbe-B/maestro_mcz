"""Adapt semantic stove clock readings and actions to Home Assistant."""

from collections.abc import Sequence
from datetime import datetime

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MczAccountCoordinator, MczConfigEntry
from .device import get_device_info
from .entity import prevent_duplicate_unique_ids
from .entity_description import StoveEntityDescription
from .entity_setup import async_watch_features, clock_features
from .maestro.features.types import Clock
from .maestro.stove import MaestroStove


class MczDateTimeEntity(CoordinatorEntity[MczAccountCoordinator], DateTimeEntity):
    """Present a clock without constructing Cloud commands or parsing wire fields."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        clock: Clock,
        description: StoveEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self._stove = coordinator.stoves[stove_unique_code]
        self._clock = clock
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
        return super().available and self._clock.available

    @property
    def native_value(self) -> datetime | None:
        return self._attr_native_value

    @property
    def am_pm(self) -> bool | None:
        return self._clock.afternoon

    @property
    def weekday(self) -> int | None:
        return self._clock.weekday

    async def async_set_value(self, value: datetime) -> None:
        with self.coordinator.command_errors():
            await self._clock.set_value(value)
            await self.coordinator.update_data_after_set()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        self._attr_native_value = self._clock.value


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.DATETIME, async_add_entities
    )
    coordinator = entry.runtime_data.coordinator

    @callback
    def add_eligible_features(
        features: Sequence[tuple[str, Clock, StoveEntityDescription]],
    ) -> None:
        async_add_entities(
            MczDateTimeEntity(coordinator, code, feature, description)
            for code, feature, description in features
        )

    async_watch_features(entry, clock_features, add_eligible_features)
    async_add_entities(
        entity
        for stove in coordinator.stoves.values()
        for entity in _create_stove_entities(coordinator, stove)
    )


def _create_stove_entities(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> list[MczDateTimeEntity]:
    return [
        MczDateTimeEntity(coordinator, stove.UniqueCode, clock, description)
        for clock, description in clock_features(coordinator, stove)
    ]
