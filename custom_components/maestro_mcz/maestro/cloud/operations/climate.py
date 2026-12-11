"""Execute a resolved composite thermostat through Cloud readings and commands."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...features.climate import ClimateCapabilities, ClimateState, HeatingActivity
from ...features.definitions import ROOM_CLIMATE
from ...features.types import NumericRange, validate_numeric_value
from .. import binding_types
from ..binding_types import ControlValueType
from ..model_value_reader import get_response_value, read_response_value

if TYPE_CHECKING:
    from ..model_features import CloudClimateBinding
    from ..stove import CloudStove


class CloudClimateFeature:
    """Execute the model decoder's selected controls without rediscovering them."""

    definition = ROOM_CLIMATE

    def __init__(
        self,
        stove: CloudStove,
        binding: CloudClimateBinding,
        capabilities: ClimateCapabilities,
    ) -> None:
        self._stove = stove
        self._power, self._power_configuration = binding.power
        self._thermostat = binding.thermostat[0] if binding.thermostat else None
        self._thermostat_configuration = (
            binding.thermostat[1] if binding.thermostat else None
        )
        self._mode = binding.mode[0] if binding.mode else None
        self._mode_configuration = binding.mode[1] if binding.mode else None
        self._required_bindings = binding.required
        self._power_values = binding.power_values
        self._preset_name_mapping = binding.preset_names
        self._preset_values = binding.preset_values
        self._legacy_preset_commands = binding.legacy_commands
        self._capabilities = capabilities

    @property
    def capabilities(self) -> ClimateCapabilities:
        """Return the common model interpretation, not separately derived metadata."""
        return self._capabilities

    @property
    def available(self) -> bool:
        """Require the connection and every selected part of the composite."""
        return self._stove.is_connected and all(
            self._stove.is_feature_supported(binding)
            for binding in self._required_bindings
        )

    def _read_power(self) -> tuple[bool | None, HeatingActivity | None]:
        if self._power.sensor_get_name is None or not hasattr(
            self._stove.Status, self._power.sensor_get_name
        ):
            return None, None
        state = get_response_value(
            self._power,
            self._stove.State,
            self._stove.Status,
            self._stove.model_generation,
        )
        phase = get_response_value(
            self._power,
            self._stove.State,
            self._stove.Status,
            self._stove.model_generation,
            self._power.fase_sensor_get_name,
        )
        if state is None:
            return False, HeatingActivity.OFF
        match self._stove.model_generation:
            case binding_types.StoveGeneration.M1:
                if state in (-1, 0, 51):
                    return False, HeatingActivity.OFF
                if state in (1, 40, 41):
                    return False, HeatingActivity.IDLE
                if state == 3:
                    return True, HeatingActivity.PREHEATING
                if state == 46:
                    return True, HeatingActivity.IDLE
                return True, HeatingActivity.HEATING
            case binding_types.StoveGeneration.M2_PLUS:
                if state in (-1, 0):
                    return False, HeatingActivity.OFF
                if state == 1:
                    return False, (
                        HeatingActivity.IDLE
                        if phase == "turning-off"
                        else HeatingActivity.OFF
                    )
                if state == 2:
                    return True, HeatingActivity.IDLE
                if state == 3 and phase == "turning-on":
                    return True, HeatingActivity.PREHEATING
                return True, HeatingActivity.HEATING
            case _:
                return None, None

    @property
    def state(self) -> ClimateState:
        """Read already-owned observations without modifying response data."""
        enabled, activity = self._read_power()
        current = read_response_value(
            binding_types.CloudRoomThermostatBinding.current_temperature_response_source,
            self._stove.State,
            self._stove.Status,
            "temp_amb_install",
        )
        assert current is None or isinstance(current, (int, float))
        target = (
            get_response_value(
                self._thermostat,
                self._stove.State,
                self._stove.Status,
                self._stove.model_generation,
            )
            if self._thermostat is not None
            else None
        )
        assert target is None or isinstance(target, (int, float))
        raw_preset = (
            get_response_value(
                self._mode,
                self._stove.State,
                self._stove.Status,
                self._stove.model_generation,
            )
            if self._mode is not None
            else None
        )
        preset = (
            self._preset_name_mapping.get(str(raw_preset), str(raw_preset))
            if raw_preset is not None
            else None
        )
        return ClimateState(enabled, activity, current, target, preset)

    async def set_heating_enabled(self, enabled: bool) -> bool:
        """Send a toggle only for a known, different heating state."""
        self._stove.require_feature_support(*self._required_bindings)
        current, _ = self._read_power()
        if current is None or current == enabled:
            return False
        configuration = self._power_configuration
        if configuration.configuration.type == ControlValueType.BOOLEAN.value:
            value: bool | int = True
        elif (
            configuration.configuration.type == ControlValueType.INT.value
            and enabled in self._power_values
        ):
            value = int(self._power_values[enabled])
        else:
            return False
        await self._stove.activateProgram(
            configuration.configuration.sensor_id, configuration.configuration_id, value
        )
        return True

    async def set_target_temperature(self, temperature: float) -> bool:
        """Use only the resolved target command, never the measured value."""
        self._stove.require_feature_support(*self._required_bindings)
        configuration = self._thermostat_configuration
        if configuration is None:
            return False
        limits = self.capabilities.target_temperature_range
        validate_numeric_value(
            temperature, NumericRange(*limits) if limits is not None else None
        )
        await self._stove.activateProgram(
            configuration.configuration.sensor_id,
            configuration.configuration_id,
            float(temperature),
        )
        return True

    async def set_preset(self, preset: str) -> bool:
        """Preserve the resolved legacy recipe and canonical preset values."""
        self._stove.require_feature_support(*self._required_bindings)
        if (
            self._mode_configuration is None
            or self._preset_values is None
            or preset not in self._preset_values
        ):
            return False
        configuration, value = self._legacy_preset_commands.get(
            preset, (self._mode_configuration, self._preset_values[preset])
        )
        await self._stove.activateProgram(
            configuration.configuration.sensor_id, configuration.configuration_id, value
        )
        return True
