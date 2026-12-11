"""Resolve Cloud fan bindings, mode groups, readings and commands."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from typing import TYPE_CHECKING

from ...features.fan import (
    FanCapabilities,
    FanModes,
    FanState,
    fan_state,
    select_fan_capabilities,
    validate_fan_speed,
)
from ...features.types import FeatureDefinition
from .. import binding_types
from ..model_value_reader import get_response_value, read_response_value
from ..responses.model import SensorConfiguration, SensorConfigurationMultipleModes

if TYPE_CHECKING:
    from ..stove import CloudStove


class CloudFan:
    """Keep one fan's matched Cloud controls behind semantic operations."""

    def __init__(
        self,
        stove: CloudStove,
        binding: binding_types.CloudFanBinding,
        mode_configurations: SensorConfigurationMultipleModes | None,
        fixed_configuration: SensorConfiguration | None = None,
        capabilities: Callable[[], FanModes] = tuple,
    ) -> None:
        """Bind the physical fan without carrying Home Assistant presentation."""
        self._stove = stove
        self._binding = binding
        self._mode_configurations = mode_configurations
        self._fixed_configuration = fixed_configuration
        self._capabilities = capabilities
        self._current_configuration: SensorConfiguration | None = None
        self._is_on: bool | None = None
        self._speed: int | None = None
        self._speed_range: tuple[int, int] | None = None
        self._preset: str | None = None

    @property
    def definition(self) -> FeatureDefinition:
        """Return the binding's explicit transport-independent fan identity."""
        return self._binding.feature

    @property
    def reading_available(self) -> bool:
        """Silent disables fan readings without changing the model's commands."""
        configuration = self._current_configuration
        if (
            configuration is None
            or configuration.configuration is None
            or not configuration.configuration.enabled
            or not self._stove.is_connected
            or not self._stove.is_feature_supported(self._binding)
        ):
            return False
        if self._binding.silent_enabled_get_name is not None:
            silent = get_response_value(
                self._binding,
                self._stove.State,
                self._stove.Status,
                self._stove.model_generation,
                self._binding.silent_enabled_get_name,
            )
            if silent is not None and silent:
                return False
        return True

    @property
    def write_available(self) -> bool:
        """Describe command availability independently of Silent readings."""
        return (
            self._current_configuration is not None
            and self._current_configuration.configuration is not None
            and bool(self._current_configuration.configuration.enabled)
            and self._stove.is_connected
            and self._stove.is_feature_supported(self._binding)
        )

    def _select_configuration(self) -> SensorConfiguration | None:
        if self._fixed_configuration is not None:
            return self._fixed_configuration
        mode = self._current_mode()
        if self._mode_configurations is not None and mode is not None:
            return self._mode_configurations.mode_configurations.get(mode)
        return None

    def read_state(self) -> FanState:
        """Resolve mode-specific capabilities without exposing Cloud metadata."""
        self._current_configuration = self._select_configuration()
        configuration = self._current_configuration
        supports_speed = False
        speed_count = 0
        presets: tuple[str, ...] | None = None
        if (
            configuration is not None
            and configuration.configuration is not None
            and configuration.configuration.enabled
        ):
            capabilities = select_fan_capabilities(
                self._capabilities(),
                self._current_mode(),
            )
            supports_speed = capabilities.supports_speed
            speed_count = capabilities.speed_count
            presets = capabilities.presets

            silent = (
                get_response_value(
                    self._binding,
                    self._stove.State,
                    self._stove.Status,
                    self._stove.model_generation,
                    self._binding.silent_enabled_get_name,
                )
                if self._binding.silent_enabled_get_name is not None
                else None
            )
            # Disabled and Silent fans retain their previous displayed state.
            if silent is None or not silent:
                self._read_value(configuration, capabilities)
        return FanState(
            supports_speed,
            speed_count,
            presets,
            self._is_on,
            self._speed,
            self._speed_range,
            self._preset,
        )

    def _read_value(
        self, configuration: SensorConfiguration, capabilities: FanCapabilities
    ) -> None:
        value = get_response_value(
            self._binding,
            self._stove.State,
            self._stove.Status,
            self._stove.model_generation,
        )
        fan_value: str | int | None = str(value) if value is not None else None
        with contextlib.suppress(Exception):
            assert fan_value is not None
            fan_value = int(fan_value)

        control = configuration.configuration
        mappings = control.mappings
        self._preset = None
        if mappings and fan_value is not None:
            if type(fan_value) is str and fan_value in mappings:
                self._preset = fan_value
            elif (
                type(fan_value) is int
                and fan_value in mappings.values()
                and fan_value != 0
            ):
                self._preset = next(
                    (key for key, mapped in mappings.items() if mapped == fan_value),
                    None,
                )
        state = fan_state(fan_value, capabilities, self._preset)
        self._is_on = state.is_on
        self._speed = state.speed
        self._speed_range = state.speed_range

    def require_write_support(self) -> None:
        """Recheck installation support even when there is no active command."""
        self._stove.require_feature_support(self._binding)

    async def set_speed(self, speed: int) -> bool:
        """Send a numbered fan speed through the selected mode group."""
        self.require_write_support()
        configuration = self._select_configuration()
        if configuration is None:
            return False
        validate_fan_speed(
            speed,
            select_fan_capabilities(
                self._capabilities(),
                self._current_mode(),
            ),
        )
        await self._stove.activateProgram(
            configuration.configuration.sensor_id,
            configuration.configuration_id,
            speed,
        )
        return True

    def _current_mode(self) -> str | None:
        mode = read_response_value(
            self._binding.mode_response_source,
            self._stove.State,
            self._stove.Status,
            self._binding.mode_sensor_get_name,
        )
        return mode if isinstance(mode, str) else None

    async def set_preset(self, preset: str) -> bool:
        """Send only a preset present in this mode's reported mappings."""
        self.require_write_support()
        configuration = self._select_configuration()
        if (
            configuration is None
            or not configuration.configuration.mappings
            or preset not in configuration.configuration.mappings
        ):
            return False
        await self._stove.activateProgram(
            configuration.configuration.sensor_id,
            configuration.configuration_id,
            preset,
        )
        return True

    async def turn_off(self) -> bool:
        """Encode the fan's off command without exposing that value to HA."""
        self.require_write_support()
        configuration = self._select_configuration()
        if configuration is None:
            return False
        await self._stove.activateProgram(
            configuration.configuration.sensor_id,
            configuration.configuration_id,
            0,
        )
        return True
