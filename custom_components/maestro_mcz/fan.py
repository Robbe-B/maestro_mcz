"""Present semantic fan controls as Home Assistant percentages and presets."""

import math
from collections.abc import Sequence
from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util.percentage import (
    percentage_to_ranged_value,
    ranged_value_to_percentage,
)

from .coordinator import MczAccountCoordinator, MczConfigEntry
from .device import get_device_info
from .entity import prevent_duplicate_unique_ids
from .entity_description import StoveEntityDescription
from .entity_setup import async_watch_features, fan_features
from .maestro.features.fan import Fan
from .maestro.stove import MaestroStove


class MczFanEntity(CoordinatorEntity[MczAccountCoordinator], FanEntity):
    """Adapt one semantic fan's mode-dependent speeds and presets to HA."""

    _attr_has_entity_name = True
    _attr_translation_key: str = "main_fan"
    _attr_is_on: bool | None = None
    _attr_percentage: int | None = None
    _attr_preset_mode: str | None = None
    _attr_preset_modes: list[str] | None = None
    _attr_speed_count: int = 0

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        fan: Fan,
        description: StoveEntityDescription,
    ) -> None:
        """Initialize presentation without retaining protocol binding metadata."""
        super().__init__(coordinator)
        self._fan = fan
        self._description = description
        if description.translation_key is None:
            self._attr_name = description.name
        else:
            self._attr_translation_key = description.translation_key
        self._attr_translation_placeholders = description.translation_placeholders
        self._attr_unique_id = f"{stove_unique_code}-{description.identity_suffix}"
        self._attr_device_info = get_device_info(coordinator.stoves[stove_unique_code])
        self.entity_registry_enabled_default = description.enabled_by_default
        self.entity_category = description.category
        self._handle_coordinator_update_internal()

    @property
    def available(self) -> bool:
        return super().available and self._fan.reading_available

    @property
    def is_on(self) -> bool | None:
        return self._attr_is_on

    @property
    def percentage(self) -> int | None:
        return self._attr_percentage

    @property
    def preset_mode(self) -> str | None:
        return self._attr_preset_mode

    @property
    def preset_modes(self) -> list[str] | None:
        return self._attr_preset_modes

    @property
    def speed_count(self) -> int:
        return self._attr_speed_count

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set a family preset and refresh only after a command was sent."""
        with self.coordinator.command_errors():
            if await self._fan.set_preset(preset_mode):
                await self.coordinator.update_data_after_set()

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Prefer the requested preset, then percentage, then full speed."""
        with self.coordinator.command_errors():
            self._fan.require_write_support()
            if preset_mode is not None:
                await self.async_set_preset_mode(preset_mode)
            elif percentage is not None:
                await self.async_set_percentage(percentage)
            else:
                await self.async_set_percentage(100)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop the fan without choosing a transport-specific off value."""
        with self.coordinator.command_errors():
            if await self._fan.turn_off():
                await self.coordinator.update_data_after_set()

    async def async_set_percentage(self, percentage: int) -> None:
        """Translate HA percentages to numbered family speeds."""
        with self.coordinator.command_errors():
            self._fan.require_write_support()
            if self._attr_speed_count > 1:
                speed = math.ceil(
                    percentage_to_ranged_value((1, self._attr_speed_count), percentage)
                )
                if await self._fan.set_speed(speed):
                    await self.coordinator.update_data_after_set()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Update the displayed fan controls from its current state."""
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        snapshot = self._fan.read_state()
        self._attr_supported_features = FanEntityFeature(0)
        if snapshot.supports_speed:
            self._attr_supported_features |= (
                FanEntityFeature.TURN_ON
                | FanEntityFeature.TURN_OFF
                | FanEntityFeature.SET_SPEED
            )
        elif snapshot.supports_off:
            self._attr_supported_features |= FanEntityFeature.TURN_OFF
        self._attr_speed_count = snapshot.speed_count
        self._attr_preset_modes = (
            list(snapshot.presets) if snapshot.presets is not None else None
        )
        if snapshot.presets is not None:
            self._attr_supported_features |= FanEntityFeature.PRESET_MODE
        self._attr_is_on = snapshot.is_on
        self._attr_preset_mode = snapshot.preset
        self._attr_percentage = (
            ranged_value_to_percentage(snapshot.speed_range, snapshot.speed)
            if snapshot.speed is not None and snapshot.speed_range is not None
            else None
        )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up fan entities from a config entry."""
    async_add_entities = prevent_duplicate_unique_ids(Platform.FAN, async_add_entities)
    coordinator = entry.runtime_data.coordinator

    @callback
    def add_eligible_features(
        features: Sequence[tuple[str, Fan, StoveEntityDescription]],
    ) -> None:
        async_add_entities(
            MczFanEntity(coordinator, code, feature, description)
            for code, feature, description in features
        )

    async_watch_features(entry, fan_features, add_eligible_features)
    entities = []
    for stove in coordinator.stoves.values():
        entities.extend(_create_stove_entities(coordinator, stove))
    async_add_entities(entities)


def _create_stove_entities(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> list[CoordinatorEntity[MczAccountCoordinator]]:
    """Present families assembled independently of this platform."""
    return [
        MczFanEntity(coordinator, stove.UniqueCode, fan, description)
        for fan, description in fan_features(coordinator, stove)
    ]
