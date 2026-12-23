"""Decode Cloud model declarations into normalized capabilities and binding references."""

from __future__ import annotations

import logging
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field, replace
from functools import partial
from math import isfinite
from typing import TYPE_CHECKING

from ..features.catalogue import (
    ChoiceCapabilities,
    NumericCapabilities,
    ResolvedFeature,
    StoveFeatures,
)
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
    ClockCapabilities,
    ClockField,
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
    UnavailableReading,
    UnavailableSetting,
    UnavailableWaterHeater,
)
from ..features.water_heater import WaterCapabilities, WaterHeater
from . import feature_bindings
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
from .model_matching import CloudModelMatcher, get_control_names, get_model_generation
from .model_value_reader import read_response_value
from .operations.actions import action_identity, get_action_value
from .responses.model import (
    Configuration,
    Model,
    SensorConfiguration,
    SensorConfigurationMultipleModes,
)

if TYPE_CHECKING:
    from .stove import CloudStove

_LOGGER = logging.getLogger(__name__)


def get_clock_capabilities(
    matcher: CloudModelMatcher, binding: CloudClockBinding
) -> ClockCapabilities:
    """Normalize advertised calendar fields, preserving partial older clocks."""
    fields: tuple[ClockField, ...] = (
        "weekday",
        "year",
        "month",
        "day",
        "hour",
        "minute",
        "second",
        "afternoon",
    )
    declared = []
    group = binding.sensor_set_config_name
    if group is not None:
        for field in fields:
            suffix = "am_pm" if field == "afternoon" else field
            control = matcher.find_control(
                group, getattr(binding, f"sensor_set_name_{suffix}")
            )
            expected = (
                ControlValueType.BOOLEAN
                if field == "afternoon"
                else ControlValueType.INT
            )
            if control is not None and control.configuration.type == expected.value:
                declared.append(field)
    return ClockCapabilities(tuple(declared))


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
    except ValueError, TypeError, OverflowError:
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


def is_control_enabled(command: SensorConfiguration) -> bool:
    """Keep model permissions distinct from advertised bounds."""
    return (
        command.configuration.enabled is True and command.configuration.visible is True
    )


def is_action_enabled(command: SensorConfiguration) -> bool:
    """Keep advertised action permission and usable encoding on the declaration."""
    return is_control_enabled(command) and get_action_value(command) is not None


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
            plan.thermostat[0].feature if plan.thermostat is not None else None,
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
    reading_declarations: tuple[ResolvedFeature[SensorReading], ...] = ()
    binary_declarations: tuple[ResolvedFeature[Reading[bool]], ...] = ()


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
    confirmed_facts = facts is not None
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

    def fan_capabilities_for_mode(
        modes: Callable[[], FanModes],
    ) -> FanCapabilities:
        return select_fan_capabilities(modes(), operating_mode())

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
                        numeric=NumericCapabilities(
                            partial(get_numeric_bounds, command),
                            partial(is_control_enabled, command),
                        ),
                        requirement=model_requirement(binding, matcher),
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
                            choices=ChoiceCapabilities(
                                partial(get_choice_options, choice_binding, command)
                            ),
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
                        action_enabled=partial(is_action_enabled, command),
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
                clock=get_clock_capabilities(matcher, binding),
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
                clock=get_clock_capabilities(matcher, binding),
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
                climate=capabilities,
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
        fan_modes = partial(decode_fan_capabilities, modes, None)
        fan_entry: ResolvedFeature[Fan] = ResolvedFeature(
            UnavailableFan(
                fan_binding.feature,
                partial(fan_capabilities_for_mode, fan_modes),
            ),
            fan_binding.binding_id,
            fan_modes=fan_modes,
        )
        fans.append((fan_entry, fan_binding, modes, None))
    for fan_binding, fixed in fixed_fans:
        fan_modes = partial(decode_fan_capabilities, {}, fixed)
        fixed_entry: ResolvedFeature[Fan] = ResolvedFeature(
            UnavailableFan(
                fan_binding.feature,
                partial(fan_capabilities_for_mode, fan_modes),
            ),
            fan_binding.binding_id,
            fan_modes=fan_modes,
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
        read_water_capabilities = partial(
            decode_water_capabilities, water_binding, command, matcher
        )
        water_capabilities = read_water_capabilities()
        water_heaters.append(
            CloudControl[WaterHeater, CloudWaterHeaterBinding](
                ResolvedFeature(
                    UnavailableWaterHeater(
                        water_binding.feature,
                        water_capabilities.bounds,
                        water_capabilities.precision,
                    ),
                    water_binding.binding_id,
                    water_heater=read_water_capabilities,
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
    # These are model declarations, not evidence that either source observed a
    # reading. Runtime preparation must still require its own actual observation.
    reading_declarations: tuple[ResolvedFeature[SensorReading], ...] = tuple(
        ResolvedFeature[SensorReading](
            UnavailableReading(binding.feature),
            binding.binding_id,
            requirement=model_requirement(binding, matcher),
        )
        for binding in feature_bindings.SENSOR_READINGS
        if binding.installation_rule is not None
        and model_requirement(binding, matcher).model_support is True
    )
    binary_declarations: tuple[ResolvedFeature[Reading[bool]], ...] = tuple(
        ResolvedFeature[Reading[bool]](
            UnavailableReading(binding.feature),
            binding.binding_id,
            requirement=model_requirement(binding, matcher),
        )
        for binding in feature_bindings.BINARY_READINGS
        if (
            binding.installation_rule is not None
            or matcher.match_model_controls([binding])
        )
        and model_requirement(binding, matcher).model_support is True
    )
    if confirmed_facts:
        features.readings = [
            replace(entry)
            for entry in reading_declarations
            if entry.requirement.evaluate(facts) is True
        ]
        features.binary_readings = [
            replace(entry)
            for entry in binary_declarations
            if entry.requirement.evaluate(facts) is True
        ]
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
        reading_declarations=reading_declarations,
        binary_declarations=binary_declarations,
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
    return FanCapabilities(True, int(control.max), presets, get_numeric_bounds(command))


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
    binding: CloudWaterHeaterBinding,
    command: SensorConfiguration,
    matcher: CloudModelMatcher,
) -> WaterCapabilities:
    """Keep initial declarations and subsequently updated model limits consistent."""
    return WaterCapabilities(
        get_numeric_bounds(command),
        0.1 if binding.stove_model_generation is StoveGeneration.M2_PLUS else None,
        is_control_enabled(command),
        model_requirement(binding, matcher),
        model_requirement(replace(binding, requires_temperature_probe=True), matcher),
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
