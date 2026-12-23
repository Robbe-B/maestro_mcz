"""Prepare Cloud operations from normalized declarations and cached replies."""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import tzinfo
from functools import partial
from typing import TYPE_CHECKING

from ..features.catalogue import ResolvedFeature, StoveFeatures, feature_instance_key
from ..features.installation import InstallationFacts
from ..features.types import (
    ChoiceSetting,
    NumericRange,
    NumericSetting,
    Reading,
    SensorReading,
)
from ..features.unavailable import (
    UnavailableAction,
    UnavailableChoiceSetting,
    UnavailableClock,
    UnavailableFan,
    UnavailableNumericSetting,
    UnavailableSetting,
    UnavailableWaterHeater,
)
from . import feature_bindings
from .binding_types import (
    CloudFeatureBinding,
    CloudPowerBinding,
    StoveGeneration,
)
from .model_features import (
    CloudControl,
    CloudModelFeatures,
    decode_model_features,
    decode_water_capabilities,
    installation_facts,
    model_requirement,
)
from .model_value_reader import read_response_value
from .operations.actions import CloudAction
from .operations.climate import CloudClimateFeature
from .operations.clock import CloudClock
from .operations.fan import CloudFan
from .operations.readings import (
    CloudBinaryReading,
    CloudDeviceInfoReading,
    CloudReading,
)
from .operations.settings import (
    CloudBooleanSetting,
    CloudChoiceSetting,
    CloudNumericSetting,
)
from .operations.updates import CloudFirmwareReading, supports_firmware_updates
from .operations.water_heater import CloudWaterHeater
from .responses.model import SensorConfigurationMultipleModes

if TYPE_CHECKING:
    from .stove import CloudStove

_LOGGER = logging.getLogger(__name__)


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


def _declared_choice_options(entry: ResolvedFeature[ChoiceSetting]) -> tuple[str, ...]:
    return entry.choices.options if entry.choices is not None else ()


def _declared_numeric_bounds(
    entry: ResolvedFeature[NumericSetting],
) -> NumericRange | None:
    return entry.numeric.bounds if entry.numeric is not None else None


def prepare_features(
    stove: CloudStove,
    timezone: Callable[[], tzinfo],
    *,
    facts: InstallationFacts | None = None,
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
    supplied_facts = facts is not None
    if facts is None:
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
                    partial(_declared_numeric_bounds, number.feature),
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
                    partial(_declared_choice_options, choice.feature),
                )
        for action in current.actions:
            if isinstance(action.feature.operation, UnavailableAction):
                action.feature.operation = CloudAction(
                    stove, action.binding, action.command
                )
        for controls in (current.clocks, current.clock_sync):
            for clock in controls:
                if isinstance(clock.feature.operation, UnavailableClock):
                    assert clock.feature.clock is not None
                    clock.feature.operation = CloudClock(
                        stove,
                        clock.binding,
                        clock.command,
                        timezone,
                        clock.feature.clock,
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
                    fan.fan_modes or tuple,
                )
            current.features.deferred.pop(binding.feature.key, None)
        for water in current.water_heaters:
            if isinstance(water.feature.operation, UnavailableWaterHeater):
                operation = CloudWaterHeater(
                    stove,
                    water.binding,
                    water.command,
                    partial(
                        decode_water_capabilities,
                        water.binding,
                        water.command,
                        stove.model_matcher,
                    ),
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
    # A live implementation may supply readings even without target limits.
    current.features.water_heaters = []
    for water_heater in current.water_heaters:
        declaration = water_heater.feature
        assert declaration.water_heater is not None
        capabilities = declaration.water_heater()
        support = capabilities.installation.evaluate(facts)
        key = declaration.operation.definition.key
        if support is None:
            current.features.deferred[key] = (
                "HYDRO installation configuration or probe facts are not confirmed"
            )
        elif capabilities.bounds is None:
            current.features.deferred[key] = "No numeric water-target range is declared"
        else:
            current.features.deferred.pop(key, None)
        if support is True:
            current.features.water_heaters.append(declaration)
    _update_readings(stove, current)
    if supplied_facts:
        _add_reading_declarations(
            current.features.readings, current.reading_declarations, facts
        )
        _add_reading_declarations(
            current.features.binary_readings, current.binary_declarations, facts
        )
    current.features.updates = _retain(
        current.features.updates,
        [
            ResolvedFeature(CloudFirmwareReading(stove, binding), binding.binding_id)
            for binding in feature_bindings.FIRMWARE_UPDATES
            if supports_firmware_updates(stove)
            and binding.group in stove._cloud_provider.firmware
        ],
    )
    return current.features


def _add_reading_declarations[T](
    readings: list[ResolvedFeature[T]],
    declarations: tuple[ResolvedFeature[T], ...],
    facts: InstallationFacts,
) -> None:
    """Let another prepared source supply its own observations, never Cloud stand-ins."""
    known = {(entry.presentation_key, entry.identity_suffix) for entry in readings}
    readings.extend(
        replace(entry)
        for entry in declarations
        if (entry.presentation_key, entry.identity_suffix) not in known
        and entry.requirement.evaluate(facts) is True
    )


def _retain[T: Reading[object]](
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
                if feature_instance_key(
                    item.operation.definition,
                    item.presentation_key,
                    item.identity_suffix,
                )
                == feature_instance_key(
                    candidate.operation.definition,
                    candidate.presentation_key,
                    candidate.identity_suffix,
                )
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
                ResolvedFeature(
                    feature,
                    binary_binding.binding_id,
                    requirement=model_requirement(binary_binding, stove.model_matcher),
                )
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
            candidates.append(
                ResolvedFeature(
                    reading,
                    presentation_key,
                    requirement=model_requirement(
                        reading._binding, reading._stove.model_matcher
                    ),
                )
            )
    return _retain(previous, candidates)
