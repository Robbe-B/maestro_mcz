"""Assemble unavailable HA features from validated, associated model metadata.

The model declares controls, not transport implementations or live installation
facts. Ordinary platforms present these operations using their existing IDs.
"""

from collections.abc import Iterator, Sequence
from dataclasses import replace

from .entity_description import StoveEntityDescription
from .entity_descriptions import get_action_description, get_entity_description
from .maestro.cloud import feature_bindings
from .maestro.cloud.actions import get_action_value
from .maestro.cloud.binding_types import (
    CloudFeatureBinding,
    ControlValueType,
    StoveGeneration,
)
from .maestro.cloud.climate import get_preset_name_mapping
from .maestro.cloud.fan import get_supported_fan_configurations
from .maestro.cloud.model_matching import CloudModelMatcher, get_model_generation
from .maestro.cloud.model_metadata import SavedModelDefinition
from .maestro.cloud.responses.model import SensorConfiguration
from .maestro.cloud.settings import get_choice_options, get_numeric_bounds
from .maestro.features.climate import ClimateCapabilities, ClimateFeature
from .maestro.features.fan import Fan
from .maestro.features.types import (
    Action,
    ChoiceSetting,
    Clock,
    NumericSetting,
    Setting,
)
from .maestro.features.unavailable import (
    UnavailableAction,
    UnavailableChoiceSetting,
    UnavailableClimate,
    UnavailableClock,
    UnavailableFan,
    UnavailableNumericSetting,
    UnavailableSetting,
    UnavailableWaterHeater,
)
from .maestro.features.water_heater import WaterHeater
from .maestro.stove import MaestroStove


class SavedModelEntities:
    """One stove's model-derived operations, presentation and discovery limitations."""

    def __init__(self, saved: SavedModelDefinition, stove: MaestroStove) -> None:
        self.saved = saved
        self.generation = get_model_generation(
            saved.model, saved.request.sensor_set_type_id
        )
        self._matcher = CloudModelMatcher(saved.model, None, self.generation)
        self.deferred: dict[str, str] = {
            "sensor_readings": "Model metadata does not confirm live reading fields or probes",
            "binary_readings": "Reading fields and enable conditions require live observations",
            "device_info_readings": "Firmware and board diagnostics are not stored in the model",
            "counters_and_consumption": "History support and observations are not stored in the model",
        }
        self.numbers: list[tuple[NumericSetting, StoveEntityDescription]] = []
        self.switches: list[tuple[Setting[bool], StoveEntityDescription]] = []
        self.choices: list[tuple[ChoiceSetting, StoveEntityDescription]] = []
        self.actions: list[tuple[Action, StoveEntityDescription]] = []
        self.clocks: list[tuple[Clock, StoveEntityDescription]] = []
        self.clock_sync: list[tuple[Clock, StoveEntityDescription]] = []
        self.climates: list[tuple[ClimateFeature, StoveEntityDescription]] = []
        self.fans: list[tuple[Fan, StoveEntityDescription]] = []
        self.water_heaters: list[tuple[WaterHeater, StoveEntityDescription]] = []

        for number_binding, command in self._matches(
            feature_bindings.supported_numeric_settings
        ):
            control = command.configuration
            if control.min is None or control.max is None:
                self.deferred[number_binding.feature.key] = (
                    "Numeric bounds are not declared"
                )
                continue
            bounds = get_numeric_bounds(command)
            if bounds is None:
                self.deferred[number_binding.feature.key] = (
                    "No numeric control type is declared"
                )
                continue
            number = UnavailableNumericSetting(number_binding.feature, bounds)
            stove.numeric_settings.setdefault(number_binding.feature.key, number)
            self.numbers.append((number, get_entity_description(number_binding)))
        for switch_binding, _ in self._matches(
            feature_bindings.supported_boolean_settings
        ):
            switch = UnavailableSetting[bool](switch_binding.feature)
            stove.boolean_settings.setdefault(switch_binding.feature.key, switch)
            self.switches.append((switch, get_entity_description(switch_binding)))
        for choice_bindings in (
            feature_bindings.supported_power_levels,
            feature_bindings.supported_choice_settings,
        ):
            for choice_binding, command in self._matches(choice_bindings):
                options = get_choice_options(choice_binding, command)
                if not options:
                    self.deferred[choice_binding.feature.key] = (
                        "No usable options are declared"
                    )
                    continue
                choice = UnavailableChoiceSetting(choice_binding.feature, options)
                stove.choice_settings.setdefault(choice_binding.feature.key, choice)
                self.choices.append((choice, get_entity_description(choice_binding)))
        for action_binding, command in self._matches(
            feature_bindings.supported_actions
        ):
            control = command.configuration
            if control.type == ControlValueType.INT.value and (
                control.variants is None or control.mappings is None
            ):
                self.deferred[action_binding.feature.key] = (
                    "No action mapping is declared"
                )
                continue
            if get_action_value(command) is not None:
                action = UnavailableAction()
                stove.actions.setdefault(action_binding.feature.key, action)
                self.actions.append(
                    (action, get_action_description(action_binding, command))
                )
        for clock_bindings, destination in (
            (feature_bindings.supported_clocks, self.clocks),
            (feature_bindings.supported_clock_sync, self.clock_sync),
        ):
            for clock_binding, _ in self._matches(clock_bindings):
                clock = UnavailableClock(clock_binding.feature)
                stove.clocks.setdefault(clock_binding.feature.key, clock)
                destination.append(
                    (
                        clock,
                        get_entity_description(
                            clock_binding, identity_suffix=clock_binding.sensor_set_name
                        ),
                    )
                )
        self._add_climate(stove)
        fixed_fans = {
            binding.sensor_get_name: (binding, command)
            for binding, command in self._matches(feature_bindings.supported_fans)
            if command.configuration.enabled
        }
        mode_fans = (
            get_supported_fan_configurations(
                self._matcher,
                [
                    binding
                    for binding in feature_bindings.supported_fans
                    if binding.sensor_get_name not in fixed_fans
                ],
            )
            or []
        )
        for fan_binding, _ in [*mode_fans, *fixed_fans.values()]:
            fan = UnavailableFan(fan_binding.feature)
            stove.fans.setdefault(fan_binding.feature.key, fan)
            self.fans.append((fan, get_entity_description(fan_binding)))
            self.deferred[fan_binding.feature.key] = (
                "Fan values, active speeds and presets require confirmed operating mode"
            )
        for water_binding, command in self._matches(
            feature_bindings.supported_water_heaters
        ):
            control = command.configuration
            bounds = (
                get_numeric_bounds(command)
                if control.min is not None and control.max is not None
                else None
            )
            if bounds is None:
                self.deferred[water_binding.feature.key] = (
                    "No numeric water-target range is declared"
                )
                continue
            water_heater = UnavailableWaterHeater(
                water_binding.feature,
                bounds,
                0.1 if self.generation is StoveGeneration.M2_PLUS else None,
            )
            stove.water_heaters.setdefault(water_binding.feature.key, water_heater)
            self.water_heaters.append(
                (water_heater, get_entity_description(water_binding))
            )

    def _matches[T: CloudFeatureBinding](
        self, bindings: Sequence[T]
    ) -> Iterator[tuple[T, SensorConfiguration]]:
        """Preserve model matching order, but never invent installation facts."""
        for binding, command in self._matcher.match_model_controls(bindings) or ():
            support = self._matcher.model_support(binding)
            if support is None:
                self.deferred[binding.feature.key] = (
                    "HYDRO installation configuration or probe facts are not saved in the model"
                )
                continue
            if support:
                yield binding, command

    def _add_climate(self, stove: MaestroStove) -> None:
        power = next(self._matches(feature_bindings.supported_power_settings), None)
        if power is None:
            return
        thermostat = next(
            self._matches(feature_bindings.supported_room_thermostats), None
        )
        target_range = None
        if thermostat is not None:
            control = thermostat[1].configuration
            if control.type == ControlValueType.DOUBLE.value:
                bounds = (
                    get_numeric_bounds(thermostat[1])
                    if control.min is not None and control.max is not None
                    else None
                )
                if bounds is not None:
                    target_range = (bounds.minimum, bounds.maximum)
        mode = next(self._matches(feature_bindings.supported_climate_modes), None)
        presets: tuple[str, ...] | None = None
        if self.generation is StoveGeneration.M1:
            self.deferred["climate_presets"] = (
                "M1 preset alternatives depend on an unrecorded bootloader version"
            )
        elif mode is not None:
            binding, command = mode
            control = command.configuration
            if control.type == ControlValueType.BOOLEAN.value:
                presets = ("manual", "auto")
            elif (
                control.type == ControlValueType.INT.value
                and control.variants is not None
            ):
                aliases = get_preset_name_mapping(binding, control)
                presets = tuple(aliases.get(name, name) for name in control.variants)
        feature = UnavailableClimate(
            ClimateCapabilities(
                power_control=power[1].configuration.type
                in {
                    ControlValueType.BOOLEAN.value,
                    ControlValueType.INT.value,
                },
                target_temperature_range=target_range,
                presets=presets,
            )
        )
        stove.climate = feature
        description = get_entity_description(
            thermostat[0] if thermostat is not None else power[0],
            identity_suffix="climate",
        )
        self.climates.append(
            (feature, replace(description, name=None, translation_key="main_climate"))
        )
