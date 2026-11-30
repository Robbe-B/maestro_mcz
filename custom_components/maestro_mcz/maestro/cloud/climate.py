"""Bind composite room heating to cached Cloud readings and model commands."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

from ..features.climate import (
    ClimateCapabilities,
    ClimateState,
    HeatingActivity,
)
from . import binding_types, feature_bindings
from .binding_types import ControlValueType
from .model_value_reader import get_response_value, read_response_value
from .responses.model import Configuration, SensorConfiguration

if TYPE_CHECKING:
    from .stove import CloudStove

_LOGGER = logging.getLogger(__name__)


def get_preset_name_mapping(
    mode: binding_types.CloudClimateModeBinding, sensor: Configuration
) -> dict[str, str]:
    """Derive stable preset names from the matched command family."""
    control_name = sensor.sensor_name
    assert control_name is not None
    renames = mode.api_mappings_key_rename
    if (
        mode.sensor_set_name_m2 is not None
        and control_name.casefold() == mode.sensor_set_name_m2.casefold()
    ):
        if mode.api_mappings_key_rename_m2 is not None:
            renames = mode.api_mappings_key_rename_m2
    elif (
        mode.sensor_set_name_m1 is not None
        and control_name.casefold() == mode.sensor_set_name_m1.casefold()
        and mode.api_mappings_key_rename_m1 is not None
    ):
        renames = mode.api_mappings_key_rename_m1
    return dict(renames or {})


class CloudClimateFeature:
    """Keep Cloud bindings and compatibility inside the Cloud implementation."""

    def __init__(
        self,
        stove: CloudStove,
        power: binding_types.CloudPowerBinding,
        power_configuration: SensorConfiguration,
    ) -> None:
        """Match supported controls once, preserving binding priority."""
        self._stove = stove
        self._power = power
        self._power_configuration = power_configuration
        self._required_bindings: list[binding_types.CloudFeatureBinding] = [power]
        self._thermostat: binding_types.CloudRoomThermostatBinding | None = None
        self._thermostat_configuration: SensorConfiguration | None = None
        self._mode: binding_types.CloudClimateModeBinding | None = None
        self._mode_configuration: SensorConfiguration | None = None
        self._legacy_preset_commands: dict[
            str, tuple[SensorConfiguration, bool | int]
        ] = {}
        self._preset_name_mapping: dict[str, str] = {}
        self._preset_values: dict[str, bool | int | str] | None = None
        self._power_values: dict[bool, int | str] = {}
        power_sensor = power_configuration.configuration
        power_control = power_sensor.type in (
            ControlValueType.BOOLEAN.value,
            ControlValueType.INT.value,
        )
        if power_sensor.type == ControlValueType.INT.value:
            assert power_sensor.variants is not None
            assert power_sensor.mappings is not None
            for name in power_sensor.variants:
                if name in power_sensor.mappings and name in ("on", "off"):
                    self._power_values[name == "on"] = power_sensor.mappings[name]

        thermostat = stove.match_first_supported(
            feature_bindings.supported_room_thermostats
        )
        target_range = None
        if thermostat is not None:
            self._thermostat, self._thermostat_configuration = thermostat
            self._required_bindings.append(self._thermostat)
            sensor = self._thermostat_configuration.configuration
            if sensor.type == ControlValueType.DOUBLE.value:
                assert sensor.min is not None
                assert sensor.max is not None
                target_range = (float(sensor.min), float(sensor.max))

        mode = stove.match_first_supported(feature_bindings.supported_climate_modes)
        if self._uses_legacy_mode_commands():
            legacy_mode = self._set_legacy_preset_commands()
            if mode is None:
                mode = legacy_mode
        presets = None
        if mode is not None:
            self._mode, self._mode_configuration = mode
            self._required_bindings.append(self._mode)
            presets = self._bind_presets(self._mode, self._mode_configuration)
        self._capabilities = ClimateCapabilities(
            power_control=power_control,
            target_temperature_range=target_range,
            presets=presets,
        )

    @classmethod
    def discover(cls, stove: CloudStove) -> CloudClimateFeature | None:
        """Discover the first eligible power binding for this composite."""
        power = stove.match_first_supported(feature_bindings.supported_power_settings)
        return cls(stove, *power) if power is not None else None

    @property
    def capabilities(self) -> ClimateCapabilities:
        """Return immutable control capabilities."""
        return self._capabilities

    @property
    def available(self) -> bool:
        """Require the connection and every bound part of the composite."""
        return self._stove.is_connected and all(
            self._stove.is_feature_supported(binding)
            for binding in self._required_bindings
        )

    def _uses_legacy_mode_commands(self) -> bool:
        if self._stove.model_generation != binding_types.StoveGeneration.M1:
            return False
        bootloader = read_response_value(
            binding_types.CloudPowerBinding.bootloader_response_source,
            self._stove.State,
            self._stove.Status,
            "sm_vs_bootloader",
        )
        version = (
            re.fullmatch(r"([0-9]+)\.([0-9]+)(?:\.[0-9]+)*", bootloader)
            if isinstance(bootloader, str)
            else None
        )
        if version is None:
            _LOGGER.warning(
                "Cannot determine bootloader version for '%s'; retaining standard mode commands",
                self._stove.Name,
            )
            return False
        return (int(version[1]), int(version[2])) < (1, 3)

    def _get_legacy_mode_configuration(
        self,
        mode: binding_types.CloudClimateModeBinding,
        expected_type: ControlValueType,
    ) -> SensorConfiguration | None:
        match = self._stove.match_first([mode])
        configuration = match[1] if match is not None else None
        sensor = configuration.configuration if configuration is not None else None
        if (
            configuration is None
            or sensor is None
            or not sensor.enabled
            or sensor.type != expected_type.value
            or not sensor.sensor_id
            or not configuration.configuration_id
        ):
            _LOGGER.warning(
                "Legacy %s command is missing or invalid for '%s'; retaining standard mode commands",
                mode.sensor_set_config_name,
                self._stove.Name,
            )
            return None
        self._required_bindings.append(mode)
        return configuration

    def _set_legacy_preset_commands(
        self,
    ) -> tuple[binding_types.CloudClimateModeBinding, SensorConfiguration] | None:
        mode = feature_bindings.legacy_climate_modes[0]
        mode_configuration = self._get_legacy_mode_configuration(
            mode, ControlValueType.BOOLEAN
        )
        if mode_configuration is not None:
            self._legacy_preset_commands["manual"] = (mode_configuration, False)
            self._legacy_preset_commands["auto"] = (mode_configuration, True)

        recipe = feature_bindings.legacy_climate_recipe_modes[0]
        recipe_configuration = self._get_legacy_mode_configuration(
            recipe, ControlValueType.INT
        )
        if recipe_configuration is not None:
            sensor = recipe_configuration.configuration
            preset_names = recipe.api_mappings_key_rename or {}
            for name in ("overnight", "comfort", "power"):
                mappings = sensor.mappings
                if (
                    sensor.variants is None
                    or name not in sensor.variants
                    or not isinstance(mappings, dict)
                    or type(mappings.get(name)) is not int
                ):
                    _LOGGER.warning(
                        "Legacy preset '%s' is missing or invalid for '%s'; retaining standard preset command",
                        name,
                        self._stove.Name,
                    )
                    continue
                mapped_value = mappings[name]
                assert isinstance(mapped_value, int)
                self._legacy_preset_commands[preset_names.get(name, name)] = (
                    recipe_configuration,
                    mapped_value,
                )
        return (mode, mode_configuration) if mode_configuration is not None else None

    def _bind_presets(
        self,
        mode: binding_types.CloudClimateModeBinding,
        configuration: SensorConfiguration,
    ) -> tuple[str, ...] | None:
        sensor = configuration.configuration
        self._preset_name_mapping = get_preset_name_mapping(mode, sensor)
        if sensor.type == ControlValueType.BOOLEAN.value:
            self._preset_values = {"manual": False, "auto": True}
            return ("manual", "auto")
        if sensor.type == ControlValueType.INT.value:
            assert sensor.mappings is not None
            assert sensor.variants is not None
            self._preset_values = dict(sensor.mappings)
            presets = []
            for key in sensor.variants:
                preset = self._preset_name_mapping.get(key, key)
                presets.append(preset)
                if key in self._preset_values:
                    self._preset_values[preset] = self._preset_values[key]
            return tuple(presets)
        return None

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
        """Read only cached replies, without refreshing or altering raw values."""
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
        """Send the target through its own binding, never the measured value."""
        self._stove.require_feature_support(*self._required_bindings)
        configuration = self._thermostat_configuration
        if configuration is None:
            return False
        await self._stove.activateProgram(
            configuration.configuration.sensor_id,
            configuration.configuration_id,
            float(temperature),
        )
        return True

    async def set_preset(self, preset: str) -> bool:
        """Keep advertised presets authoritative over compatibility overrides."""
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
