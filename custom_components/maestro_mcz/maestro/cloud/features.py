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
from . import feature_bindings
from .binding_types import (
    CloudPowerBinding,
    StoveGeneration,
)
from .model_features import (
    INSTALLATION_FACTS_DEFERRED,
    CloudModelFeatures,
    decode_model_features,
)
from .model_value_reader import installation_facts, read_response_value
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


def _prepare_control_operations(
    stove: CloudStove,
    current: CloudModelFeatures,
    timezone: Callable[[], tzinfo],
) -> None:
    """Prepare executable controls once for a genuinely changed Cloud model.

    Eligibility projection only selects these retained sources. It neither
    reconstructs commands nor inspects unavailable adapter types to choose work.
    """
    for number in current.numbers:
        assert number.feature.numeric is not None
        number.feature.operation = CloudNumericSetting(
            stove,
            number.binding.feature,
            number.binding,
            number.command,
            partial(_declared_numeric_bounds, number.feature),
            number.feature.numeric.enabled,
        )
    for switch in current.switches:
        assert switch.feature.setting_enabled is not None
        switch.feature.operation = CloudBooleanSetting(
            stove,
            switch.binding.feature,
            switch.binding,
            switch.command,
            switch.feature.setting_enabled,
        )
    for choice in current.choices:
        assert choice.feature.setting_enabled is not None
        choice.feature.operation = CloudChoiceSetting(
            stove,
            choice.binding.feature,
            choice.binding,
            choice.command,
            partial(_declared_choice_options, choice.feature),
            choice.feature.setting_enabled,
        )
    for action in current.actions:
        action.feature.operation = CloudAction(stove, action.binding, action.command)
    for controls in (current.clocks, current.clock_sync):
        for clock in controls:
            assert clock.feature.clock is not None
            clock.feature.operation = CloudClock(
                stove, clock.binding, clock.command, timezone, clock.feature.clock
            )
    for fan, binding, modes, fixed in current.fans:
        fan.operation = CloudFan(
            stove,
            binding,
            SensorConfigurationMultipleModes(modes) if modes else None,
            fixed,
            fan.fan_modes or tuple,
        )
        current.features.deferred.pop(binding.feature.key, None)
    for water_heater in current.water_heaters:
        assert water_heater.feature.water_heater is not None
        operation = CloudWaterHeater(
            stove,
            water_heater.binding,
            water_heater.command,
            water_heater.feature.water_heater,
        )
        water_heater.feature.operation = operation
        control = water_heater.command.configuration
        if (
            water_heater.feature.requirement.evaluate(current.facts)
            and control.enabled
            and control.visible
            and not operation._can_set_target()
        ):
            _LOGGER.warning(
                "Hydro control %s has incomplete or invalid command metadata; it is read-only",
                water_heater.binding.sensor_get_name,
            )


def _declared_choice_options(entry: ResolvedFeature[ChoiceSetting]) -> tuple[str, ...]:
    return entry.choices.options if entry.choices is not None else ()


def _declared_numeric_bounds(
    entry: ResolvedFeature[NumericSetting],
) -> NumericRange | None:
    return entry.numeric.bounds if entry.numeric is not None else None


def prepared_sources(stove: CloudStove) -> StoveFeatures:
    """Supply retained Cloud implementations, excluding metadata-only declarations.

    A normalized installation declaration may let BLE supply its own observation.
    It must not be registered as an executable Cloud source merely because it
    appears in the shared catalogue.
    """
    current = stove._model_features
    assert current is not None
    sources = current.features.copy()
    sources.readings = [
        entry for entry in sources.readings if isinstance(entry.operation, CloudReading)
    ]
    sources.binary_readings = [
        entry
        for entry in sources.binary_readings
        if isinstance(entry.operation, CloudBinaryReading)
    ]
    return sources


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
        return stove._model_features.features.copy()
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
        facts = installation_facts(stove.State, stove.model_generation)
    previous = stove._model_features
    changed_model = previous is None or previous.model != stove.Model
    climate_changed = changed_model
    if changed_model:
        current = decode_model_features(
            stove.Model, stove.SensorSetTypeId, legacy_climate=legacy, facts=facts
        )
        _prepare_control_operations(stove, current, timezone)
        for key in (
            "sensor_readings",
            "binary_readings",
            "device_info_readings",
            "counters_and_consumption",
        ):
            current.features.deferred.pop(key, None)
        for key, reason in current.features.deferred.items():
            # Bootloader deferral is normal until Status arrives; log it below.
            if key != "climate_presets":
                log = (
                    _LOGGER.debug
                    if reason == INSTALLATION_FACTS_DEFERRED
                    else _LOGGER.warning
                )
                log("Model control %s is deferred: %s", key, reason)
        stove._model_features = current
    else:
        assert previous is not None
        current = previous
        if current.facts != facts or current.legacy != legacy:
            current.legacy = legacy
            climate_changed = current.project_installation(
                facts, matcher=stove.model_matcher
            )
    _warn_missing_bootloader(stove, current)
    if climate_changed and current.climate is not None:
        climate = current.features.climates[0]
        assert climate.climate is not None
        climate.operation = CloudClimateFeature(stove, current.climate, climate.climate)
    for _, binding, _, _ in current.fans:
        current.features.deferred.pop(binding.feature.key, None)
    # A live implementation may supply readings even without target limits.
    current.features.water_heaters = []
    for water_heater in current.water_heaters:
        declaration = water_heater.feature
        assert declaration.water_heater is not None
        capabilities = declaration.water_heater()
        support = capabilities.installation.evaluate(facts)
        key = declaration.operation.definition.key
        if support is None:
            current.features.deferred[key] = INSTALLATION_FACTS_DEFERRED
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
    return current.features.copy()


def _warn_missing_bootloader(stove: CloudStove, current: CloudModelFeatures) -> None:
    """Warn on observed missing compatibility, not model-first bootstrap.

    An acquired Status can lack the version, so this cannot depend on a model
    change. Keep one warning until valid compatibility returns; loss of Status
    alone is neither a fresh missing observation nor recovery.
    """
    if current.legacy is not None:
        current.bootloader_warning_active = False
    elif stove.Status is not None and not current.bootloader_warning_active:
        _LOGGER.warning(
            "Cannot determine bootloader version for '%s'; preset controls are deferred",
            stove.Name,
        )
        current.bootloader_warning_active = True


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
                    requirement=stove.model_matcher.requirement(binary_binding),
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
                    requirement=reading._stove.model_matcher.requirement(
                        reading._binding
                    ),
                )
            )
    return _retain(previous, candidates)
