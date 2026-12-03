"""Platform for Binary Sensor integration."""

from __future__ import annotations

from collections.abc import Sequence

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MczAccountCoordinator, MczConfigEntry
from .device import get_device_info
from .entity import prevent_duplicate_unique_ids
from .entity_description import StoveEntityDescription
from .entity_setup import async_watch_binary_features, binary_features
from .maestro.features.types import Reading
from .maestro.stove import MaestroStove


class MczBinarySensorEntity(
    CoordinatorEntity[MczAccountCoordinator], BinarySensorEntity
):
    """Present a normalized boolean reading without interpreting protocol values."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        feature: Reading[bool],
        description: StoveEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self._stove = coordinator.stoves[stove_unique_code]
        self._feature = feature
        self._prop = description.identity_suffix
        self._description = description
        self._attr_unique_id = f"{stove_unique_code}-{description.identity_suffix}"
        self._attr_translation_key = description.translation_key
        if description.translation_key is None:
            self._attr_name = description.name
        self._attr_device_class = description.binary_device_class
        self._attr_icon = description.icon
        self._attr_device_info = get_device_info(self._stove)
        self._attr_entity_registry_enabled_default = description.enabled_by_default
        self._attr_entity_category = description.category
        self._handle_coordinator_update_internal()

    @property
    def is_on(self) -> bool | None:
        return self._attr_is_on

    @property
    def available(self) -> bool:
        return (
            not self._description.requires_coordinator_success or super().available
        ) and self._feature.available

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
    """Set up binary sensor entities from a config entry."""
    # Model readings and connection diagnostics share this platform's ID space.
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.BINARY_SENSOR, async_add_entities
    )
    coordinator: MczAccountCoordinator = entry.runtime_data.coordinator
    entities = []
    for stove in coordinator.stoves.values():
        entities.extend(_create_stove_entities(coordinator, stove))
    async_add_entities(entities)

    @callback
    def async_add_features(
        features: Sequence[tuple[str, Reading[bool], StoveEntityDescription]],
    ) -> None:
        """Present operations supplied by composition through the same ID guard."""
        async_add_entities(
            MczBinarySensorEntity(coordinator, code, feature, description)
            for code, feature, description in features
        )

    async_watch_binary_features(entry, async_add_features)


def _create_stove_entities(
    coordinator: MczAccountCoordinator,
    stove: MaestroStove,
) -> list[CoordinatorEntity[MczAccountCoordinator]]:
    """Get the binary sensor entities to create for this stove."""
    entities: list[CoordinatorEntity[MczAccountCoordinator]] = []
    entities.extend(
        MczBinarySensorEntity(coordinator, stove.UniqueCode, feature, description)
        for feature, description in binary_features(coordinator, stove)
    )

    return entities
