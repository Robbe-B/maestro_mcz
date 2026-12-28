"""Resolve Cloud fan bindings, mode groups, readings and commands."""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from ...features.errors import FeatureUnavailable
from ...features.fan import (
    FanCapabilities,
    FanModes,
    FanState,
    fan_state,
    select_fan_capabilities,
    validate_fan_speed,
)
from ...features.types import FeatureDefinition, validate_choice_value
from .. import binding_types
from ..model_value_reader import get_response_value, read_response_value
from ..requests.activate_program import ProgramCommand
from ..responses.model import SensorConfiguration, SensorConfigurationMultipleModes

if TYPE_CHECKING:
    from ..stove import CloudStove


class CloudFan:
    """Interpret cached fan observations and prepare admitted Cloud commands.

    Normalized mode capabilities carry model permission. Cached values supply
    display state, never permission; the stove owns connection admission.
    """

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
        return self.write_available and not self._is_silent()

    @property
    def write_available(self) -> bool:
        """Combine a selected command, model permission, connection and eligibility."""
        return (
            self._select_configuration() is not None
            and self._current_capabilities().supports_commands
            and self._stove.is_connected
            and self._stove.is_feature_supported(self._binding)
        )

    def _current_capabilities(self) -> FanCapabilities:
        """Select normalized capabilities; never derive limits from the observation."""
        return select_fan_capabilities(self._capabilities(), self._current_mode())

    def _is_silent(self) -> bool:
        """Apply the existing optional Silent field's display policy, without fetching."""
        name = self._binding.silent_enabled_get_name
        if name is None:
            return False
        return bool(
            get_response_value(
                self._binding,
                self._stove.State,
                self._stove.Status,
                self._stove.model_generation,
                name,
            )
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
        configuration = self._select_configuration()
        capabilities = self._current_capabilities()
        # Disabled and Silent fans retain their previous displayed state.
        if (
            configuration is not None
            and capabilities.supports_commands
            and not self._is_silent()
        ):
            self._read_value(configuration, capabilities)
        return FanState(
            capabilities.supports_speed,
            capabilities.speed_count,
            capabilities.presets,
            self._is_on,
            self._speed,
            self._speed_range,
            self._preset,
            supports_off=capabilities.supports_off,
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
        """Set a numbered speed using the active declaration's numeric limits."""
        return await self._send(speed, partial(validate_fan_speed, speed))

    async def _send(
        self, value: str | int, validate: Callable[[FanCapabilities], None]
    ) -> bool:
        """Prepare permission, validation and encoding once at actual Cloud admission."""
        configuration = self._select_configuration()
        if configuration is None:
            return False

        def prepare() -> list[ProgramCommand]:
            self.require_write_support()
            # A queued request must not target an obsolete mode's command group.
            if self._select_configuration() is not configuration:
                raise FeatureUnavailable(
                    "Cloud fan mode changed before command admission"
                )
            capabilities = self._current_capabilities()
            validate(capabilities)
            return [ProgramCommand(configuration.configuration.sensor_id, value)]

        await self._stove.activateProgramMultipleCommands(
            configuration.configuration_id, prepare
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
        """Send only a preset present in the normalized mode declaration."""
        return await self._send(
            preset,
            lambda capabilities: validate_choice_value(
                preset, capabilities.presets or ()
            ),
        )

    async def turn_off(self) -> bool:
        """Encode the fan's off command without exposing that value to HA."""
        return await self.set_speed(0)
