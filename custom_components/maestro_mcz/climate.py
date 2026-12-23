"""Present semantic room-heating controls as Home Assistant climate entities."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.components.climate.const import DEFAULT_MAX_TEMP, DEFAULT_MIN_TEMP
from homeassistant.const import Platform, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import MczAccountCoordinator, MczConfigEntry
from .device import get_device_info
from .entity import prevent_duplicate_unique_ids
from .entity_description import StoveEntityDescription
from .entity_setup import async_watch_features, climate_features
from .maestro.features.climate import ClimateFeature, HeatingActivity
from .maestro.stove import MaestroStove

_HVAC_ACTIONS = {
    HeatingActivity.OFF: HVACAction.OFF,
    HeatingActivity.IDLE: HVACAction.IDLE,
    HeatingActivity.PREHEATING: HVACAction.PREHEATING,
    HeatingActivity.HEATING: HVACAction.HEATING,
}


class MczClimateEntity(CoordinatorEntity[MczAccountCoordinator], ClimateEntity):
    """Translate room-heating semantics into HA controls and presentation."""

    _attr_has_entity_name = True
    _attr_hvac_mode: HVACMode | None = None
    _attr_hvac_action: HVACAction | None = None
    _attr_native_current_temperature: float | None = None
    _attr_native_target_temperature: float | None = None
    _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_preset_mode: str | None = None
    _attr_preset_modes: list[str] | None = None
    _attr_translation_key: str | None = "main_climate"

    def __init__(
        self,
        coordinator: MczAccountCoordinator,
        stove_unique_code: str,
        feature: ClimateFeature,
        description: StoveEntityDescription,
    ) -> None:
        """Initialize presentation without knowing the feature's Cloud bindings."""
        super().__init__(coordinator)
        self._feature = feature
        self._description = description
        self._attr_name = (
            description.name if description.translation_key is None else None
        )
        self._attr_translation_key = description.translation_key
        self._attr_translation_placeholders = description.translation_placeholders
        self._attr_unique_id = f"{stove_unique_code}"
        self._attr_device_info = get_device_info(coordinator.stoves[stove_unique_code])
        self._attr_entity_registry_enabled_default = description.enabled_by_default
        self._attr_entity_category = description.category
        self._handle_coordinator_update_internal()

    def _update_capabilities(self) -> None:
        capabilities = self._feature.capabilities
        self._attr_supported_features = ClimateEntityFeature(0)
        self._attr_hvac_modes = []
        self._attr_preset_modes = None
        self._attr_min_temp = DEFAULT_MIN_TEMP
        self._attr_max_temp = DEFAULT_MAX_TEMP
        if capabilities.power_control:
            self._attr_supported_features |= (
                ClimateEntityFeature.TURN_OFF | ClimateEntityFeature.TURN_ON
            )
            self._attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
        if capabilities.target_temperature_range is not None:
            self._attr_min_temp, self._attr_max_temp = (
                capabilities.target_temperature_range
            )
            self._attr_supported_features |= ClimateEntityFeature.TARGET_TEMPERATURE
        if capabilities.presets is not None:
            self._attr_preset_modes = list(capabilities.presets)
            self._attr_supported_features |= ClimateEntityFeature.PRESET_MODE

    @property
    def available(self) -> bool:
        """Require coordinator health and the complete composite feature."""
        return super().available and self._feature.available

    @property
    def hvac_mode(self) -> HVACMode | None:
        return self._attr_hvac_mode

    @property
    def hvac_action(self) -> HVACAction | None:
        return self._attr_hvac_action

    @property
    def preset_mode(self) -> str | None:
        return self._attr_preset_mode

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Choose a preset and schedule a refresh only after a command."""
        with self.coordinator.command_errors():
            if await self._feature.set_preset(preset_mode):
                await self.coordinator.update_data_after_set()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Request the corresponding heating state."""
        with self.coordinator.command_errors():
            if await self._feature.set_heating_enabled(hvac_mode == HVACMode.HEAT):
                await self.coordinator.update_data_after_set()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the target temperature, not the measured room temperature."""
        with self.coordinator.command_errors():
            if await self._feature.set_target_temperature(kwargs["temperature"]):
                await self.coordinator.update_data_after_set()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._handle_coordinator_update_internal()
        self.async_write_ha_state()

    def _handle_coordinator_update_internal(self) -> None:
        self._update_capabilities()
        state = self._feature.state
        self._attr_hvac_mode = (
            None
            if state.heating_enabled is None
            else HVACMode.HEAT
            if state.heating_enabled
            else HVACMode.OFF
        )
        self._attr_hvac_action = (
            _HVAC_ACTIONS[state.activity] if state.activity is not None else None
        )
        self._attr_native_current_temperature = state.current_temperature
        self._attr_native_target_temperature = state.target_temperature
        self._attr_preset_mode = state.preset


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MczConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up climate entities from a config entry."""
    async_add_entities = prevent_duplicate_unique_ids(
        Platform.CLIMATE, async_add_entities
    )
    coordinator = entry.runtime_data.coordinator

    @callback
    def add_eligible_features(
        features: Sequence[tuple[str, ClimateFeature, StoveEntityDescription]],
    ) -> None:
        async_add_entities(
            MczClimateEntity(coordinator, code, feature, description)
            for code, feature, description in features
        )

    async_watch_features(entry, climate_features, add_eligible_features)
    entities = []
    for stove in coordinator.stoves.values():
        entities.extend(_create_stove_entities(coordinator, stove))
    async_add_entities(entities)


def _create_stove_entities(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> list[CoordinatorEntity[MczAccountCoordinator]]:
    """Present composite climate features assembled at the HA boundary."""
    return [
        MczClimateEntity(coordinator, stove.UniqueCode, feature, description)
        for feature, description in climate_features(coordinator, stove)
    ]
