"""Protect platform discovery from conflicting entity definitions."""

import logging
from collections.abc import Iterable

from homeassistant.const import Platform
from homeassistant.core import callback
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .maestro.cloud.responses.model import (
    SensorConfiguration,
    SensorConfigurationMultipleModes,
)
from .maestro.models.models_types import MczConfigItem

_LOGGER = logging.getLogger(__name__)


def prevent_duplicate_unique_ids(
    platform: Platform, async_add_entities: AddConfigEntryEntitiesCallback
) -> AddConfigEntryEntitiesCallback:
    """Keep the first entity with each unique ID throughout one platform setup."""
    # Each platform gets its own guard: HA permits the same ID in other domains.
    # Keep it for later discovery batches too, not just the first list of entities.
    entities_by_unique_id: dict[str, Entity] = {}
    warned_unique_ids: set[str] = set()

    @callback
    def async_add_unique_entities(
        new_entities: Iterable[Entity],
        update_before_add: bool = False,
        *,
        config_subentry_id: str | None = None,
    ) -> None:
        unique_entities = []
        for entity in new_entities:
            unique_id = entity.unique_id
            if not unique_id:
                # Missing IDs are not evidence that two entities are the same.
                unique_entities.append(entity)
                continue
            if unique_id in entities_by_unique_id:
                if unique_id not in warned_unique_ids:
                    _LOGGER.warning(
                        "Skipping duplicate %s unique ID %s: keeping %s; skipping %s. "
                        "Check the stove model's overlapping entity definitions",
                        platform,
                        unique_id,
                        _describe_entity_source(entities_by_unique_id[unique_id]),
                        _describe_entity_source(entity),
                    )
                    warned_unique_ids.add(unique_id)
                continue
            # Discovery order resolves collisions; this is not app command routing.
            entities_by_unique_id[unique_id] = entity
            unique_entities.append(entity)
        if config_subentry_id is None:
            async_add_entities(unique_entities, update_before_add)
        else:
            async_add_entities(
                unique_entities,
                update_before_add,
                config_subentry_id=config_subentry_id,
            )

    return async_add_unique_entities


def _describe_entity_source(entity: Entity) -> str:
    """Describe existing catalogue names and command addresses, never live data."""
    sources = [type(entity).__name__]
    for value in vars(entity).values():
        if isinstance(value, MczConfigItem):
            if value.user_friendly_name is not None:
                sources.append(value.user_friendly_name)
            if value.sensor_set_config_name is not None:
                sources.append(f"group={value.sensor_set_config_name}")
        elif isinstance(value, SensorConfiguration):
            sources.append(
                f"command={value.configuration.sensor_name}"
                f" (configuration={value.configuration_id})"
            )
        elif isinstance(value, SensorConfigurationMultipleModes):
            for mode, configuration in value.mode_configurations.items():
                sources.append(
                    f"{mode}: command={configuration.configuration.sensor_name}"
                    f" (configuration={configuration.configuration_id})"
                )
    return ", ".join(sources)
