"""Match supported stove features and prepare Home Assistant entity descriptions.

This module connects Cloud feature implementations to Home Assistant setup.
Entity classes receive feature operations, never Cloud model addresses.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import tzinfo
from typing import TYPE_CHECKING

from .entity_description import StoveEntityDescription
from .entity_descriptions import get_action_description, get_entity_description
from .maestro.cloud import feature_bindings
from .maestro.cloud.actions import CloudAction
from .maestro.cloud.climate import CloudClimateFeature
from .maestro.cloud.clock import CloudClock
from .maestro.cloud.counters import CloudCounterReading
from .maestro.cloud.fan import discover_fans
from .maestro.cloud.readings import (
    CloudBinaryReading,
    CloudDeviceInfoReading,
    CloudReading,
)
from .maestro.cloud.settings import (
    CloudBooleanSetting,
    CloudChoiceSetting,
    CloudNumericSetting,
)
from .maestro.cloud.water_heater import discover_water_heaters
from .maestro.features.climate import ClimateFeature
from .maestro.features.fan import Fan
from .maestro.features.types import (
    Action,
    ChoiceSetting,
    Clock,
    NumericSetting,
    Reading,
    SensorReading,
    Setting,
)
from .maestro.features.water_heater import WaterHeater
from .maestro.stove import MaestroStove


def number_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[NumericSetting, StoveEntityDescription]]:
    if (metadata := coordinator.saved_model_entities(stove.UniqueCode)) is not None:
        yield from metadata.numbers
        return
    cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
    for binding, command in (
        cloud_stove.match_supported(feature_bindings.supported_numeric_settings) or ()
    ):
        feature = CloudNumericSetting(cloud_stove, binding.feature, binding, command)
        stove.numeric_settings.setdefault(binding.feature.key, feature)
        yield feature, get_entity_description(binding)


def switch_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[Setting[bool], StoveEntityDescription]]:
    if (metadata := coordinator.saved_model_entities(stove.UniqueCode)) is not None:
        yield from metadata.switches
        return
    cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
    for binding, command in (
        cloud_stove.match_supported(feature_bindings.supported_boolean_settings) or ()
    ):
        feature = CloudBooleanSetting(cloud_stove, binding.feature, binding, command)
        stove.boolean_settings.setdefault(binding.feature.key, feature)
        yield feature, get_entity_description(binding)


def choice_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[ChoiceSetting, StoveEntityDescription]]:
    if (metadata := coordinator.saved_model_entities(stove.UniqueCode)) is not None:
        yield from metadata.choices
        return
    cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
    for bindings in (
        feature_bindings.supported_power_levels,
        feature_bindings.supported_choice_settings,
    ):
        for binding, command in cloud_stove.match_supported(bindings) or ():
            feature = CloudChoiceSetting(cloud_stove, binding.feature, binding, command)
            stove.choice_settings.setdefault(binding.feature.key, feature)
            yield feature, get_entity_description(binding)


def action_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[Action, StoveEntityDescription]]:
    if (metadata := coordinator.saved_model_entities(stove.UniqueCode)) is not None:
        yield from metadata.actions
        return
    cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
    for binding, command in (
        cloud_stove.match_supported(feature_bindings.supported_actions) or ()
    ):
        feature = CloudAction(cloud_stove, binding, command)
        if not feature.supported:
            continue
        stove.actions.setdefault(binding.feature.key, feature)
        yield feature, get_action_description(binding, command)


def clock_features(
    coordinator: MczAccountCoordinator,
    stove: MaestroStove,
    timezone: Callable[[], tzinfo],
    *,
    synchronize: bool = False,
) -> Iterator[tuple[Clock, StoveEntityDescription]]:
    if (metadata := coordinator.saved_model_entities(stove.UniqueCode)) is not None:
        yield from metadata.clock_sync if synchronize else metadata.clocks
        return
    cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
    bindings = (
        feature_bindings.supported_clock_sync
        if synchronize
        else feature_bindings.supported_clocks
    )
    for binding, command in cloud_stove.match_all(bindings) or ():
        assert binding.sensor_set_name is not None
        feature = CloudClock(cloud_stove, binding, command, timezone)
        stove.clocks.setdefault(binding.feature.key, feature)
        yield (
            feature,
            get_entity_description(binding, identity_suffix=binding.sensor_set_name),
        )


def sensor_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[SensorReading, StoveEntityDescription]]:
    if not coordinator.has_cloud_stove(stove.UniqueCode):
        return
    cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
    for binding in feature_bindings.supported_sensor_readings:
        feature = CloudReading(cloud_stove, binding.feature, binding)
        if feature.supported and feature.value is not None:
            stove.readings.setdefault(binding.feature.key, feature)
            yield (feature, get_entity_description(binding))


def binary_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[Reading[bool], StoveEntityDescription]]:
    if not coordinator.has_cloud_stove(stove.UniqueCode):
        return
    cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
    for binding in feature_bindings.supported_binary_readings:
        count = 1
        if (
            binding.sensor_set_name_m1 is not None
            or binding.sensor_set_name_m2 is not None
        ):
            count = len(cloud_stove.match_supported([binding]) or ())
        feature = CloudBinaryReading(cloud_stove, binding.feature, binding)
        if (
            feature.supported
            and feature.enabled
            and (
                binding.sensor_get_name in dir(cloud_stove.State)
                or feature._raw_value() is not None
            )
        ):
            stove.binary_readings.setdefault(binding.feature.key, feature)
            for _ in range(count):
                yield (feature, get_entity_description(binding))


def system_info_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[SensorReading, StoveEntityDescription]]:
    if not coordinator.has_cloud_stove(stove.UniqueCode):
        return
    cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
    for binding in feature_bindings.supported_device_info_readings:
        feature = CloudDeviceInfoReading(cloud_stove, binding.feature, binding)
        if feature.supported and feature.value is not None:
            stove.readings.setdefault(binding.feature.key, feature)
            yield (feature, get_entity_description(binding))


def climate_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[ClimateFeature, StoveEntityDescription]]:
    if (metadata := coordinator.saved_model_entities(stove.UniqueCode)) is not None:
        yield from metadata.climates
        return
    cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
    feature = CloudClimateFeature.discover(cloud_stove)
    if feature is not None:
        stove.climate = feature
        description = get_entity_description(
            feature._thermostat or feature._power, identity_suffix="climate"
        )
        yield feature, replace(description, name=None, translation_key="main_climate")


def fan_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[Fan, StoveEntityDescription]]:
    if (metadata := coordinator.saved_model_entities(stove.UniqueCode)) is not None:
        yield from metadata.fans
        return
    cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
    for feature in discover_fans(cloud_stove):
        binding = feature._binding
        stove.fans.setdefault(binding.feature.key, feature)
        yield (feature, get_entity_description(binding))


def water_heater_features(
    coordinator: MczAccountCoordinator, stove: MaestroStove
) -> Iterator[tuple[WaterHeater, StoveEntityDescription]]:
    if (metadata := coordinator.saved_model_entities(stove.UniqueCode)) is not None:
        yield from metadata.water_heaters
        return
    cloud_stove = coordinator.cloud_stove(stove.UniqueCode)
    for feature in discover_water_heaters(cloud_stove):
        binding = feature._binding
        stove.water_heaters.setdefault(binding.feature.key, feature)
        yield (feature, get_entity_description(binding))


if TYPE_CHECKING:
    from .coordinator import MczAccountCoordinator, MczCountersCoordinator


def counter_features(
    coordinator: MczCountersCoordinator,
) -> Iterator[tuple[Reading[float], StoveEntityDescription]]:
    cloud_stove = coordinator.stove
    for binding in feature_bindings.supported_counters:
        feature = CloudCounterReading(
            cloud_stove,
            binding,
            lambda: coordinator.data.values if coordinator.data is not None else None,
        )
        if feature.supported:
            yield feature, get_entity_description(binding)


def connection_status(
    coordinator: MczAccountCoordinator, unique_code: str, link: str
) -> bool:
    cloud_stove = coordinator.cloud_stove(unique_code)
    if link == "is_integration_connected_to_cloud":
        return cloud_stove.is_integration_connected_to_cloud
    if link == "is_stove_connected_to_cloud":
        return cloud_stove.is_stove_connected_to_cloud
    raise ValueError(f"Unknown connection diagnostic: {link}")
