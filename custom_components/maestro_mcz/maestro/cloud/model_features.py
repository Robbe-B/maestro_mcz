"""Decode Cloud model declarations once, retaining wire bindings only here."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import tzinfo
from functools import partial
from math import isfinite
from typing import TYPE_CHECKING

from ..features.catalogue import ResolvedFeature, StoveFeatures
from ..features.climate import ClimateCapabilities
from ..features.fan import Fan, FanCapabilities, FanModes, select_fan_capabilities
from ..features.installation import (
    InstallationFacts,
    InstallationInput,
    ModelRequirement,
)
from ..features.types import (
    Action,
    ChoiceSetting,
    Clock,
    NumericRange,
    NumericSetting,
    Reading,
    SensorReading,
    Setting,
)
from ..features.unavailable import (
    UnavailableAction,
    UnavailableChoiceSetting,
    UnavailableClimate,
    UnavailableClock,
    UnavailableFan,
    UnavailableNumericSetting,
    UnavailableSetting,
    UnavailableWaterHeater,
)
from ..features.water_heater import WaterCapabilities, WaterHeater
from . import feature_bindings
from .actions import CloudAction, action_identity, get_action_value
from .binding_types import (
    CloudActionBinding,
    CloudBooleanSettingBinding,
    CloudChoiceSettingBinding,
    CloudClimateModeBinding,
    CloudClockBinding,
    CloudFanBinding,
    CloudFeatureBinding,
    CloudPowerBinding,
    CloudResponseSource,
    CloudRoomThermostatBinding,
    CloudWaterHeaterBinding,
    ControlValueType,
    StoveGeneration,
)
from .climate import CloudClimateFeature
from .clock import CloudClock
from .fan import CloudFan
from .model_matching import CloudModelMatcher, get_control_names, get_model_generation
from .model_value_reader import read_response_value
from .readings import CloudBinaryReading, CloudDeviceInfoReading, CloudReading
from .responses.model import (
    Configuration,
    Model,
    SensorConfiguration,
    SensorConfigurationMultipleModes,
)
from .settings import CloudBooleanSetting, CloudChoiceSetting, CloudNumericSetting
from .water_heater import CloudWaterHeater

if TYPE_CHECKING:
    from .stove import CloudStove

_LOGGER = logging.getLogger(__name__)


def get_numeric_bounds(command: SensorConfiguration) -> NumericRange | None:
    """Require real, finite, ordered model limits, including legitimate zero."""
    control = command.configuration
    if (
        control.type not in {ControlValueType.INT.value, ControlValueType.DOUBLE.value}
        or control.min is None
        or control.max is None
        or isinstance(control.min, bool)
        or isinstance(control.max, bool)
    ):
        return None
    try:
        minimum, maximum = float(control.min), float(control.max)
    except (ValueError, TypeError, OverflowError):
        return None
    if not isfinite(minimum) or not isfinite(maximum) or minimum > maximum:
        return None
    return NumericRange(minimum, maximum, control.type == ControlValueType.INT.value)


def get_choice_options(
    binding: CloudChoiceSettingBinding, command: SensorConfiguration
) -> tuple[str, ...]:
    """Normalize canonical options without leaking their Cloud encodings."""
    bounds = get_numeric_bounds(command)
    if bounds is None or not bounds.integer:
        return ()
    aliases = binding.value_mappings or {}
    return tuple(
        aliases.get(str(value), str(value))
        for value in range(int(bounds.minimum), int(bounds.maximum) + 1)
    )


def get_preset_name_mapping(
    mode: CloudClimateModeBinding, sensor: Configuration
) -> dict[str, str]:
    """Normalize model-specific names, preserving the existing alias priority."""
    name = sensor.sensor_name
    assert name is not None
    aliases = mode.api_mappings_key_rename
    if (
        mode.sensor_set_name_m2
        and name.casefold() == mode.sensor_set_name_m2.casefold()
    ):
        if mode.api_mappings_key_rename_m2 is not None:
            aliases = mode.api_mappings_key_rename_m2
    elif (
        mode.sensor_set_name_m1
        and name.casefold() == mode.sensor_set_name_m1.casefold()
        and mode.api_mappings_key_rename_m1 is not None
    ):
        aliases = mode.api_mappings_key_rename_m1
    return dict(aliases or {})


@dataclass(frozen=True)
class CloudControl[D, B: CloudFeatureBinding]:
    """Directly pair a configured feature with its private Cloud command."""

    feature: ResolvedFeature[D]
    binding: B
    command: SensorConfiguration


@dataclass
class CloudClimateBinding:
    """Resolved composite commands; shared consumers only receive capabilities."""

    power: tuple[CloudPowerBinding, SensorConfiguration]
    thermostat: tuple[CloudRoomThermostatBinding, SensorConfiguration] | None = None
    mode: tuple[CloudClimateModeBinding, SensorConfiguration] | None = None
    required: list[CloudFeatureBinding] = field(default_factory=list)
    power_values: dict[bool, int | str] = field(default_factory=dict)
    preset_names: dict[str, str] = field(default_factory=dict)
    preset_values: dict[str, bool | int | str] | None = None
    legacy_commands: dict[str, tuple[SensorConfiguration, bool | int]] = field(
        default_factory=dict
    )


def decode_climate(
    matcher: CloudModelMatcher,
    legacy: bool | None,
    facts: InstallationFacts,
) -> tuple[ClimateCapabilities, CloudClimateBinding] | None:
    """Interpret one composite using model declarations and confirmed compatibility."""

    def first[B: CloudFeatureBinding](
        bindings: list[B],
    ) -> tuple[B, SensorConfiguration] | None:
        for binding, command in matcher.match_model_controls(bindings) or ():
            if model_requirement(binding, matcher).evaluate(facts):
                return binding, command
        return None

    power = first(feature_bindings.supported_power_settings)
    if power is None:
        return None
    plan = CloudClimateBinding(power, required=[power[0]])
    sensor = power[1].configuration
    if sensor.type == ControlValueType.INT.value:
        for name in sensor.variants or ():
            if name in (sensor.mappings or {}) and name in ("on", "off"):
                assert sensor.mappings is not None
                plan.power_values[name == "on"] = sensor.mappings[name]
    target_range = None
    thermostat = first(feature_bindings.supported_room_thermostats)
    if thermostat is not None:
        bounds = get_numeric_bounds(thermostat[1])
        if bounds is not None and not bounds.integer:
            plan.thermostat = thermostat
            plan.required.append(thermostat[0])
            target_range = (bounds.minimum, bounds.maximum)
    mode = first(feature_bindings.supported_climate_modes)
    if legacy:
        for binding, expected in (
            (feature_bindings.legacy_climate_modes[0], ControlValueType.BOOLEAN),
            (feature_bindings.legacy_climate_recipe_modes[0], ControlValueType.INT),
        ):
            matched = matcher.match_first([binding])
            if matched is None:
                _LOGGER.warning(
                    "Legacy %s command is missing or invalid; retaining standard mode commands",
                    binding.sensor_set_config_name,
                )
                continue
            control = matched[1].configuration
            if not (
                control.enabled
                and control.type == expected.value
                and control.sensor_id
                and matched[1].configuration_id
            ):
                _LOGGER.warning(
                    "Legacy %s command is missing or invalid; retaining standard mode commands",
                    binding.sensor_set_config_name,
                )
                continue
            plan.required.append(binding)
            if expected is ControlValueType.BOOLEAN:
                plan.legacy_commands.update(
                    manual=(matched[1], False), auto=(matched[1], True)
                )
                if mode is None:
                    mode = matched
            else:
                for name in ("overnight", "comfort", "power"):
                    value = (control.mappings or {}).get(name)
                    if name in (control.variants or ()) and type(value) is int:
                        canonical = (binding.api_mappings_key_rename or {}).get(
                            name, name
                        )
                        plan.legacy_commands[canonical] = (matched[1], value)
                    else:
                        _LOGGER.warning(
                            "Legacy preset '%s' is missing or invalid; retaining standard preset command",
                            name,
                        )
    presets: tuple[str, ...] | None = None
    if mode is not None and legacy is not None:
        control = mode[1].configuration
        if control.type == ControlValueType.BOOLEAN.value:
            plan.preset_values = {"manual": False, "auto": True}
            presets = ("manual", "auto")
        elif (
            control.type == ControlValueType.INT.value
            and control.mappings is not None
            and control.variants is not None
        ):
            plan.preset_names = get_preset_name_mapping(mode[0], control)
            plan.preset_values = dict(control.mappings)
            presets = tuple(
                plan.preset_names.get(name, name) for name in control.variants
            )
            for name in control.variants:
                if name in control.mappings:
                    plan.preset_values[plan.preset_names.get(name, name)] = (
                        control.mappings[name]
                    )
        if presets is not None:
            plan.mode = mode
            plan.required.append(mode[0])
    return (
        ClimateCapabilities(
            sensor.type in {ControlValueType.BOOLEAN.value, ControlValueType.INT.value},
            target_range,
            presets,
        ),
        plan,
    )


@dataclass
class CloudModelFeatures:
    """Private command references into the stove's configured feature entries."""

    features: StoveFeatures
    numbers: tuple[CloudControl[NumericSetting, CloudFeatureBinding], ...] = ()
    switches: tuple[CloudControl[Setting[bool], CloudBooleanSettingBinding], ...] = ()
    choices: tuple[CloudControl[ChoiceSetting, CloudChoiceSettingBinding], ...] = ()
    actions: tuple[CloudControl[Action, CloudActionBinding], ...] = ()
    clocks: tuple[CloudControl[Clock, CloudClockBinding], ...] = ()
    clock_sync: tuple[CloudControl[Clock, CloudClockBinding], ...] = ()
    climate: CloudClimateBinding | None = None
    fans: tuple[
        tuple[
            ResolvedFeature[Fan],
            CloudFanBinding,
            dict[str, SensorConfiguration],
            SensorConfiguration | None,
        ],
        ...,
    ] = ()
    water_heaters: tuple[CloudControl[WaterHeater, CloudWaterHeaterBinding], ...] = ()
    model: Model | None = None
    facts: InstallationFacts = field(default_factory=InstallationFacts)
    legacy: bool | None = None
    extras: StoveFeatures = field(default_factory=StoveFeatures)


def decode_model_features(
    model: Model,
    sensor_set_type_id: str,
    *,
    legacy_climate: bool | None = None,
    facts: InstallationFacts | None = None,
    operating_mode: Callable[[], str | None] = lambda: None,
) -> CloudModelFeatures:
    """Build the same configured controls from a freshly fetched or saved model."""
    generation = get_model_generation(model, sensor_set_type_id)
    if facts is None:
        facts = InstallationFacts()
    matcher = CloudModelMatcher(model, None, generation)
    deferred: dict[str, str] = {}
    features = StoveFeatures(deferred=deferred)

    def eligible(binding: CloudFeatureBinding) -> bool:
        support = model_requirement(binding, matcher).evaluate(facts)
        if support is None:
            deferred[binding.feature.key] = (
                "HYDRO installation configuration or probe facts are not confirmed"
            )
        return support is True

    def fan_capabilities_for_mode(modes: FanModes) -> FanCapabilities:
        return select_fan_capabilities(modes, operating_mode())

    numbers = []
    for binding, command in (
        matcher.match_model_controls(feature_bindings.supported_numeric_settings) or ()
    ):
        bounds = get_numeric_bounds(command)
        if bounds is None:
            deferred[binding.feature.key] = (
                "Numeric bounds or control type are not declared"
            )
        else:
            numbers.append(
                CloudControl[NumericSetting, CloudFeatureBinding](
                    ResolvedFeature(
                        UnavailableNumericSetting(binding.feature, bounds),
                        binding.binding_id,
                    ),
                    binding,
                    command,
                )
            )
    switches = tuple(
        CloudControl[Setting[bool], CloudBooleanSettingBinding](
            ResolvedFeature(
                UnavailableSetting[bool](binding.feature), binding.binding_id
            ),
            binding,
            command,
        )
        for binding, command in matcher.match_model_controls(
            feature_bindings.supported_boolean_settings
        )
        or ()
    )
    choices = []
    for bindings in (
        feature_bindings.supported_power_levels,
        feature_bindings.supported_choice_settings,
    ):
        for choice_binding, command in matcher.match_model_controls(bindings) or ():
            options = get_choice_options(choice_binding, command)
            if not options:
                deferred[choice_binding.feature.key] = "No usable options are declared"
            else:
                choices.append(
                    CloudControl[ChoiceSetting, CloudChoiceSettingBinding](
                        ResolvedFeature(
                            UnavailableChoiceSetting(choice_binding.feature, options),
                            choice_binding.binding_id,
                        ),
                        choice_binding,
                        command,
                    )
                )
    actions = []
    for action_binding, command in (
        matcher.match_model_controls(feature_bindings.supported_actions) or ()
    ):
        if get_action_value(command) is None:
            deferred[action_binding.feature.key] = "No action mapping is declared"
        else:
            actions.append(
                CloudControl[Action, CloudActionBinding](
                    ResolvedFeature(
                        UnavailableAction(action_binding.feature),
                        action_binding.binding_id,
                        action_identity(action_binding, command),
                    ),
                    action_binding,
                    command,
                )
            )
    clocks = tuple(
        CloudControl[Clock, CloudClockBinding](
            ResolvedFeature(
                UnavailableClock(binding.feature),
                binding.binding_id,
                binding.sensor_set_name,
            ),
            binding,
            command,
        )
        for binding, command in matcher.match_model_controls(
            feature_bindings.supported_clocks
        )
        or ()
    )
    sync = tuple(
        CloudControl[Clock, CloudClockBinding](
            ResolvedFeature(
                UnavailableClock(binding.feature),
                binding.binding_id,
                binding.sensor_set_name,
            ),
            binding,
            command,
        )
        for binding, command in matcher.match_model_controls(
            feature_bindings.supported_clock_sync
        )
        or ()
    )
    climate_result = decode_climate(
        matcher,
        legacy_climate if generation is StoveGeneration.M1 else False,
        facts,
    )
    climate = None
    if climate_result is not None:
        capabilities, climate = climate_result
        features.climates.append(
            ResolvedFeature(
                UnavailableClimate(capabilities),
                "main_climate",
                "climate",
            )
        )
        if generation is StoveGeneration.M1 and legacy_climate is None:
            deferred["climate_presets"] = (
                "M1 preset alternatives depend on an unrecorded bootloader version"
            )
    fixed_fans = [
        (binding, command)
        for binding, command in matcher.match_model_controls(
            feature_bindings.supported_fans
        )
        or ()
        if command.configuration.enabled
    ]
    fans: list[
        tuple[
            ResolvedFeature[Fan],
            CloudFanBinding,
            dict[str, SensorConfiguration],
            SensorConfiguration | None,
        ]
    ] = []
    mode_fans = get_supported_fan_configurations(
        matcher,
        feature_bindings.supported_fans,
    )
    for fan_binding, mode_commands in mode_fans or ():
        modes = mode_commands.mode_configurations
        fan_modes = decode_fan_capabilities(modes, None)
        fan_entry: ResolvedFeature[Fan] = ResolvedFeature(
            UnavailableFan(
                fan_binding.feature,
                partial(fan_capabilities_for_mode, fan_modes),
            ),
            fan_binding.binding_id,
        )
        fans.append((fan_entry, fan_binding, modes, None))
    for fan_binding, fixed in fixed_fans:
        fan_modes = decode_fan_capabilities({}, fixed)
        fixed_entry: ResolvedFeature[Fan] = ResolvedFeature(
            UnavailableFan(
                fan_binding.feature,
                partial(fan_capabilities_for_mode, fan_modes),
            ),
            fan_binding.binding_id,
        )
        fans.append((fixed_entry, fan_binding, {}, fixed))
    water_heaters = []
    for water_binding, command in (
        matcher.match_model_controls(feature_bindings.supported_water_heaters) or ()
    ):
        bounds = get_numeric_bounds(command)
        if bounds is None:
            deferred[water_binding.feature.key] = (
                "No numeric water-target range is declared"
            )
        water_capabilities = decode_water_capabilities(water_binding, command)
        water_heaters.append(
            CloudControl[WaterHeater, CloudWaterHeaterBinding](
                ResolvedFeature(
                    UnavailableWaterHeater(
                        water_binding.feature,
                        water_capabilities.bounds,
                        water_capabilities.precision,
                    ),
                    water_binding.binding_id,
                ),
                water_binding,
                command,
            )
        )
    features.numbers = [item.feature for item in numbers if eligible(item.binding)]
    features.switches = [item.feature for item in switches if eligible(item.binding)]
    features.choices = [item.feature for item in choices if eligible(item.binding)]
    features.actions = [item.feature for item in actions if eligible(item.binding)]
    features.clocks = [item.feature for item in clocks if eligible(item.binding)]
    features.clock_sync = [item.feature for item in sync if eligible(item.binding)]
    eligible_fans = [item for item in fans if eligible(item[1])]
    fixed_by_sensor = {
        binding.sensor_get_name: entry
        for entry, binding, _, fixed in eligible_fans
        if fixed is not None
    }
    features.fans = [
        entry
        for entry, binding, _, _ in eligible_fans
        if binding.sensor_get_name not in fixed_by_sensor
    ] + list(fixed_by_sensor.values())
    for entry in features.fans:
        deferred[entry.operation.definition.key] = (
            "Fan values, active speeds and presets require confirmed operating mode"
        )
    features.water_heaters = [
        item.feature
        for item in water_heaters
        if eligible(item.binding) and get_numeric_bounds(item.command) is not None
    ]
    deferred.update(
        sensor_readings="Model metadata does not confirm live reading fields or probes",
        binary_readings="Reading fields and enable conditions require live observations",
        device_info_readings="Firmware and board diagnostics are not stored in the model",
        counters_and_consumption="History support and observations are not stored in the model",
    )
    return CloudModelFeatures(
        features,
        tuple(numbers),
        switches,
        tuple(choices),
        tuple(actions),
        clocks,
        sync,
        climate,
        tuple(fans),
        tuple(water_heaters),
        deepcopy(model),
        facts,
        legacy_climate,
    )


def fan_capabilities(command: SensorConfiguration) -> FanCapabilities:
    """Decode declared speed/preset metadata, not the current selected speed."""
    control = command.configuration
    if (
        not control.enabled
        or control.type != ControlValueType.INT.value
        or control.max is None
    ):
        return FanCapabilities(False, 0, None)
    presets = (
        tuple(name for name in control.variants if name in (control.mappings or {}))
        if control.variants
        else None
    )
    return FanCapabilities(True, int(control.max), presets)


def decode_fan_capabilities(
    modes: dict[str, SensorConfiguration],
    fixed: SensorConfiguration | None,
) -> FanModes:
    """Keep initial and updated mode declarations on the same interpretation path."""
    if fixed is not None:
        return ((None, fan_capabilities(fixed)),)
    return tuple((mode, fan_capabilities(command)) for mode, command in modes.items())


def model_requirement(
    binding: CloudFeatureBinding,
    matcher: CloudModelMatcher,
) -> ModelRequirement:
    """Normalize wire installation selectors before applying the shared policy."""
    rule = binding.installation_rule
    if rule is None:
        return ModelRequirement()
    if isinstance(rule, dict):
        rule = rule.get(matcher.generation)
        if rule is None:
            return ModelRequirement(False)
    if rule.generation is not matcher.generation:
        return ModelRequirement(False)
    model_name = matcher.model.model_name if matcher.model is not None else None
    support = (
        None
        if model_name is None
        else rule.generation is matcher.generation
        and rule.eligibility.supports_model(model_name)
    )
    accepted = (
        rule.eligibility.measured_temperature_installations
        if binding.requires_temperature_probe
        else rule.eligibility.supported_installations
    )
    inputs: dict[str, InstallationInput] = {
        "conf_imp": "heating_water",
        "ingr_ntc3": "domestic_water",
        "ingr_ntc2": "buffer",
    }
    return ModelRequirement(
        support, inputs.get(rule.installation_sensor_get_name or ""), accepted
    )


def get_supported_fan_configurations(
    matcher: CloudModelMatcher,
    fans: list[CloudFanBinding],
) -> list[tuple[CloudFanBinding, SensorConfigurationMultipleModes]] | None:
    """Decode all mode-group aliases without inferring installation or current mode."""
    matches = []
    for fan in fans:
        for sensor_name in get_control_names(fan):
            mode_groups = fan.mode_to_configuration_name_mapping
            if sensor_name == fan.sensor_set_name_m2:
                generation_groups = fan.mode_to_configuration_name_mapping_m2
            elif sensor_name == fan.sensor_set_name_m1:
                generation_groups = fan.mode_to_configuration_name_mapping_m1
            else:
                generation_groups = None
            if generation_groups is not None:
                mode_groups = generation_groups
            if mode_groups is None:
                continue
            configurations = {}
            for mode, group in mode_groups.items():
                command = matcher.find_control(group, sensor_name)
                if command is not None:
                    configurations[mode] = command
            if configurations:
                matches.append((fan, SensorConfigurationMultipleModes(configurations)))
    return matches or None


def decode_water_capabilities(
    binding: CloudWaterHeaterBinding, command: SensorConfiguration
) -> WaterCapabilities:
    """Keep initial declarations and subsequently updated model limits consistent."""
    return WaterCapabilities(
        get_numeric_bounds(command),
        0.1 if binding.stove_model_generation is StoveGeneration.M2_PLUS else None,
    )


def installation_facts(stove: CloudStove) -> InstallationFacts:
    """Translate cached Cloud fields into confirmed installation facts."""
    state = stove.State
    if state is None:
        return InstallationFacts()
    if stove.model_generation is StoveGeneration.M2_PLUS:
        value = read_response_value(CloudResponseSource.STATE, state, None, "conf_imp")
        code = value if type(value) is int else None
        return InstallationFacts(code, code, code)
    domestic = read_response_value(CloudResponseSource.STATE, state, None, "ingr_ntc3")
    buffer = read_response_value(CloudResponseSource.STATE, state, None, "ingr_ntc2")
    return InstallationFacts(
        domestic_water=domestic if type(domestic) is int else None,
        buffer=buffer if type(buffer) is int else None,
    )


def _keep_controls[T, B: CloudFeatureBinding](
    current: tuple[CloudControl[T, B], ...],
    previous: tuple[CloudControl[T, B], ...],
) -> None:
    """Retain the actual operation when only installation facts have changed."""
    remaining = list(previous)
    for item in current:
        for old in remaining:
            if (
                old.binding is item.binding
                and old.command.configuration is item.command.configuration
                and old.command.configuration_id == item.command.configuration_id
            ):
                item.feature.operation = old.feature.operation
                remaining.remove(old)
                break


def get_cloud_features(
    stove: CloudStove, timezone: Callable[[], tzinfo]
) -> StoveFeatures:
    """Prepare configured features on model/fact changes and update cached readings."""
    if stove.Model is None:
        if stove._model_features is None or stove._model_features.model is not None:
            stove._model_features = CloudModelFeatures(StoveFeatures())
        return stove._model_features.features
    legacy: bool | None = False
    if stove.model_generation is StoveGeneration.M1:
        bootloader = read_response_value(
            CloudPowerBinding.bootloader_response_source,
            stove.State,
            stove.Status,
            "sm_vs_bootloader",
        )
        version = (
            re.fullmatch(r"([0-9]+)\.([0-9]+)(?:\.[0-9]+)*", bootloader)
            if isinstance(bootloader, str)
            else None
        )
        legacy = (int(version[1]), int(version[2])) < (1, 3) if version else None
    facts = installation_facts(stove)
    previous = stove._model_features
    changed_model = previous is None or previous.model != stove.Model
    if (
        changed_model
        or previous is None
        or previous.facts != facts
        or previous.legacy != legacy
    ):
        current = decode_model_features(
            stove.Model, stove.SensorSetTypeId, legacy_climate=legacy, facts=facts
        )
        if previous is not None and not changed_model:
            _keep_controls(current.numbers, previous.numbers)
            _keep_controls(current.switches, previous.switches)
            _keep_controls(current.choices, previous.choices)
            _keep_controls(current.actions, previous.actions)
            _keep_controls(current.clocks, previous.clocks)
            _keep_controls(current.clock_sync, previous.clock_sync)
            _keep_controls(current.water_heaters, previous.water_heaters)
            remaining_fans = list(previous.fans)
            for entry, binding, modes, fixed in current.fans:
                for old in remaining_fans:
                    old_entry, old_binding, old_modes, old_fixed = old
                    if (
                        binding is old_binding
                        and modes == old_modes
                        and fixed == old_fixed
                    ):
                        entry.operation = old_entry.operation
                        remaining_fans.remove(old)
                        break
            current.extras = previous.extras
        for number in current.numbers:
            if isinstance(number.feature.operation, UnavailableNumericSetting):
                number.feature.operation = CloudNumericSetting(
                    stove,
                    number.binding.feature,
                    number.binding,
                    number.command,
                    partial(get_numeric_bounds, number.command),
                )
        for switch in current.switches:
            if isinstance(switch.feature.operation, UnavailableSetting):
                switch.feature.operation = CloudBooleanSetting(
                    stove, switch.binding.feature, switch.binding, switch.command
                )
        for choice in current.choices:
            if isinstance(choice.feature.operation, UnavailableChoiceSetting):
                choice.feature.operation = CloudChoiceSetting(
                    stove,
                    choice.binding.feature,
                    choice.binding,
                    choice.command,
                    partial(get_choice_options, choice.binding, choice.command),
                )
        for action in current.actions:
            if isinstance(action.feature.operation, UnavailableAction):
                action.feature.operation = CloudAction(
                    stove, action.binding, action.command
                )
        for controls in (current.clocks, current.clock_sync):
            for clock in controls:
                if isinstance(clock.feature.operation, UnavailableClock):
                    clock.feature.operation = CloudClock(
                        stove, clock.binding, clock.command, timezone
                    )
        if current.climate is not None:
            climate = current.features.climates[0]
            climate.operation = CloudClimateFeature(
                stove, current.climate, climate.operation.capabilities
            )
        for fan, binding, modes, fixed in current.fans:
            if isinstance(fan.operation, UnavailableFan):
                fan.operation = CloudFan(
                    stove,
                    binding,
                    SensorConfigurationMultipleModes(modes) if modes else None,
                    fixed,
                    partial(decode_fan_capabilities, modes, fixed),
                )
            current.features.deferred.pop(binding.feature.key, None)
        for water in current.water_heaters:
            if isinstance(water.feature.operation, UnavailableWaterHeater):
                operation = CloudWaterHeater(
                    stove,
                    water.binding,
                    water.command,
                    partial(decode_water_capabilities, water.binding, water.command),
                )
                water.feature.operation = operation
                control = water.command.configuration
                if (
                    model_requirement(water.binding, stove.model_matcher).evaluate(
                        facts
                    )
                    and control.enabled
                    and control.visible
                    and not operation._can_set_target()
                ):
                    _LOGGER.warning(
                        "Hydro control %s has incomplete or invalid command metadata; it is read-only",
                        water.binding.sensor_get_name,
                    )
        # A live implementation may supply a valid reading even without target limits.
        current.features.water_heaters = [
            item.feature
            for item in current.water_heaters
            if model_requirement(item.binding, stove.model_matcher).evaluate(facts)
        ]
        if legacy is None:
            _LOGGER.warning(
                "Cannot determine bootloader version for '%s'; preset controls are deferred",
                stove.Name,
            )
        for key in (
            "sensor_readings",
            "binary_readings",
            "device_info_readings",
            "counters_and_consumption",
        ):
            current.features.deferred.pop(key, None)
        for key, reason in current.features.deferred.items():
            _LOGGER.warning("Model control %s is deferred: %s", key, reason)
        stove._model_features = current
    else:
        current = previous
    _update_readings(stove, current)
    return current.features


def _retain[T](
    previous: list[ResolvedFeature[T]], candidates: list[ResolvedFeature[T]]
) -> list[ResolvedFeature[T]]:
    """Keep reading instances through temporary gaps in cached observations."""
    remaining = list(previous)
    result = []
    for candidate in candidates:
        existing = next(
            (
                item
                for item in remaining
                if item.presentation_key == candidate.presentation_key
                and item.identity_suffix == candidate.identity_suffix
            ),
            None,
        )
        if existing is not None:
            remaining.remove(existing)
        else:
            previous.append(candidate)
        result.append(existing if existing is not None else candidate)
    return result


def _update_readings(stove: CloudStove, model: CloudModelFeatures) -> None:
    """Add genuine Cloud observations without changing the configured controls."""
    features, retained = model.features, model.extras
    features.readings = _retain_observations(
        retained.readings,
        [
            CloudReading(stove, binding.feature, binding)
            for binding in feature_bindings.SENSOR_READINGS
        ],
    )
    features.system_info = _retain_observations(
        retained.system_info,
        [
            CloudDeviceInfoReading(stove, binding.feature, binding)
            for binding in feature_bindings.supported_device_info_readings
        ],
    )
    binary: list[ResolvedFeature[Reading[bool]]] = []
    for binary_binding in feature_bindings.BINARY_READINGS:
        count = 1
        if (
            binary_binding.sensor_set_name_m1 is not None
            or binary_binding.sensor_set_name_m2 is not None
        ):
            count = len(stove.match_supported([binary_binding]) or ())
        feature = CloudBinaryReading(stove, binary_binding.feature, binary_binding)
        if (
            feature.supported
            and feature.enabled
            and (
                binary_binding.sensor_get_name in dir(stove.State)
                or feature._raw_value() is not None
            )
        ):
            binary.extend(
                ResolvedFeature(feature, binary_binding.binding_id)
                for _ in range(count)
            )
    features.binary_readings = _retain(retained.binary_readings, binary)


def _retain_observations(
    previous: list[ResolvedFeature[SensorReading]], readings: list[CloudReading]
) -> list[ResolvedFeature[SensorReading]]:
    """Discover from source evidence, retaining supported observations through temporary gaps."""
    supported = {
        reading._binding.binding_id for reading in readings if reading.supported
    }
    previous[:] = [item for item in previous if item.presentation_key in supported]
    candidates: list[ResolvedFeature[SensorReading]] = []
    for reading in readings:
        presentation_key = reading._binding.binding_id
        known = any(item.presentation_key == presentation_key for item in previous)
        if reading.supported and (known or reading.has_value):
            candidates.append(ResolvedFeature(reading, presentation_key))
    return _retain(previous, candidates)
