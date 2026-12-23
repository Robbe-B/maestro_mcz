"""Present semantic stove actions, including synchronization of the stove clock."""

from collections.abc import Sequence
from functools import partial

from homeassistant.components.button import ButtonEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .coordinator import MczAccountCoordinator, MczConfigEntry
from .device import get_device_info
from .entity import prevent_duplicate_unique_ids
from .entity_description import StoveEntityDescription
from .entity_setup import action_features, async_watch_features, clock_features
from .maestro.features.types import Action, Clock
from .maestro.stove import MaestroStove


class MczButtonEntity(CoordinatorEntity[MczAccountCoordinator], ButtonEntity):
    """Expose one action without owning its transport address or encoding."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        action: Action,
        description: StoveEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self._stove = coordinator.stoves[stove_unique_code]
        self._action = action
        self._description = description
        self._prop = description.identity_suffix
        self._attr_unique_id = f"{stove_unique_code}-{description.identity_suffix}"
        self._attr_translation_key = description.translation_key
        if description.translation_key is None:
            self._attr_name = description.name
        self._attr_device_info = get_device_info(self._stove)
        self._attr_entity_registry_enabled_default = description.enabled_by_default
        self._attr_entity_category = description.category

    @property
    def available(self) -> bool:
        return super().available and self._action.available

    async def async_press(self) -> None:
        with self.coordinator.command_errors():
            await self._action.invoke()
            await self.coordinator.update_data_after_set()


class MczTimeSyncButtonEntity(CoordinatorEntity[MczAccountCoordinator], ButtonEntity):
    """Synchronize the reusable clock operation without constructing another entity."""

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

    @property
    def available(self) -> bool:
        return super().available and self._clock.available

    async def async_press(self) -> None:
        with self.coordinator.command_errors():
            await self._clock.set_value(dt_util.utcnow())
            # Preserve the shared/coalesced post-command refresh sequence.
            await self.coordinator.update_data_after_set()
            await self.coordinator.update_data_after_set()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.BUTTON, async_add_entities
    )
    coordinator = entry.runtime_data.coordinator

    @callback
    def add_eligible_actions(
        features: Sequence[tuple[str, Action, StoveEntityDescription]],
    ) -> None:
        async_add_entities(
            MczButtonEntity(coordinator, code, feature, description)
            for code, feature, description in features
        )

    @callback
    def add_eligible_clocks(
        features: Sequence[tuple[str, Clock, StoveEntityDescription]],
    ) -> None:
        async_add_entities(
            MczTimeSyncButtonEntity(coordinator, code, feature, description)
            for code, feature, description in features
        )

    async_watch_features(entry, action_features, add_eligible_actions)
    async_watch_features(
        entry, partial(clock_features, synchronize=True), add_eligible_clocks
    )
    entities: list[CoordinatorEntity[MczAccountCoordinator]] = []
    for stove in coordinator.stoves.values():
        entities.extend(_create_stove_entities(coordinator, stove))
    async_add_entities(entities)


def _create_stove_entities(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> list[CoordinatorEntity[MczAccountCoordinator]]:
    entities: list[CoordinatorEntity[MczAccountCoordinator]] = [
        MczButtonEntity(coordinator, stove.UniqueCode, action, description)
        for action, description in action_features(coordinator, stove)
    ]
    entities.extend(
        MczTimeSyncButtonEntity(coordinator, stove.UniqueCode, clock, description)
        for clock, description in clock_features(coordinator, stove, synchronize=True)
    )
    return entities
