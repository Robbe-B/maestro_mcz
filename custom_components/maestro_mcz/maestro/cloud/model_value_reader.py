"""Read and interpret definition-declared fields from cached API responses.

Resolve response sources, canonical aliases and counter units without I/O or
cache mutation. Return values, not localized labels; polling, translation
coverage diagnostics and logging policy belong to callers outside this reader.
"""

import re
from typing import assert_never, cast

from .binding_types import (
    CloudCounterBinding,
    CloudFeatureBinding,
    CloudInstallationRule,
    CloudResponseSource,
    CloudSensorReadingBinding,
    StoveGeneration,
)
from .feature_bindings import SUPPORTED_ALARM_CODES
from .responses.counters import Counters
from .responses.state import State
from .responses.status import Status


def read_response_value(
    source: CloudResponseSource,
    state: State | None,
    status: Status | None,
    sensor_name: str,
    *,
    counters: Counters | None = None,
) -> bool | int | float | str | None:
    """Read one response, preserving None, zero and False."""
    response: State | Status | Counters | None
    match source:
        case CloudResponseSource.STATUS:
            response = status
        case CloudResponseSource.STATE:
            response = state
        case CloudResponseSource.COUNTERS:
            response = counters
        case _:
            assert_never(source)
    # Field names come from the catalogue; getattr loses the response field types.
    return cast(bool | int | float | str | None, getattr(response, sensor_name, None))


def get_response_source(
    config: CloudFeatureBinding,
    model_generation: StoveGeneration | None = None,
) -> CloudResponseSource:
    """Resolve generation-specific source declarations without choosing a fallback cache."""
    source = config.value_response_source
    if isinstance(source, dict):
        return source[
            model_generation
            if model_generation is not None
            else StoveGeneration.M2_PLUS
        ]
    return source


def get_response_value(
    config: CloudFeatureBinding,
    state: State | None,
    status: Status | None,
    model_generation: StoveGeneration | None = None,
    sensor_get_name: str | None = None,
    *,
    counters: Counters | None = None,
) -> bool | int | float | str | None:
    """Resolve a configured primary or auxiliary reading from one response."""
    source = get_response_source(config, model_generation)
    if isinstance(config, CloudCounterBinding) and sensor_get_name is None:
        # These are ordered alternatives, not constituents to sum or fill with zero.
        for source_name, divisor in config.value_sources.items():
            value = read_response_value(
                source, state, status, source_name, counters=counters
            )
            if value is not None:
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise ValueError("Counter reading must be numeric")
                if isinstance(divisor, dict):
                    divisor = divisor[
                        model_generation
                        if model_generation is not None
                        else StoveGeneration.M2_PLUS
                    ]
                return value if divisor == 1 else value / divisor
        return None
    name = sensor_get_name or config.sensor_get_name
    if name is None:
        raise ValueError("A response reading requires a sensor name")
    return read_response_value(source, state, status, name, counters=counters)


def is_installation_supported(
    rule: CloudInstallationRule,
    model_name: str | None,
    generation: StoveGeneration,
    state: State | None,
    *,
    measured_temperature: bool = False,
) -> bool:
    """Extract the cached installation code and apply its transport-neutral rule."""
    if state is None or generation is not rule.generation:
        return False
    installation: int | None = None
    if rule.installation_sensor_get_name is not None:
        value = read_response_value(
            CloudResponseSource.STATE, state, None, rule.installation_sensor_get_name
        )
        if type(value) is int:
            installation = value
    return rule.eligibility.supports(
        model_name, installation, measured_temperature=measured_temperature
    )


def is_feature_supported(
    config: CloudFeatureBinding,
    model_name: str | None,
    generation: StoveGeneration,
    state: State | None,
    *,
    measured_temperature: bool | None = None,
) -> bool:
    """Apply optional catalogue support without changing unrestricted features."""
    rule = config.installation_rule
    if rule is None:
        return True
    if isinstance(rule, dict):
        selected_rule = rule.get(generation)
        if selected_rule is None:
            return False
        rule = selected_rule
    return is_installation_supported(
        rule,
        model_name,
        generation,
        state,
        measured_temperature=(
            config.requires_temperature_probe
            if measured_temperature is None
            else measured_temperature
        ),
    )


def normalize_sensor_value(
    config: CloudSensorReadingBinding,
    value: bool | float | str | None,
) -> bool | int | float | str | None:
    """Interpret cached sensor text without changing its original API response."""
    if not isinstance(value, str):
        return value
    key = value
    if config.sensor_get_name == "state":
        alarm = re.fullmatch(r"[Aa]([0-9]{2}) - ([^\r\n]+)", value)
        if alarm and alarm[2].strip() and f"A{alarm[1]}" in SUPPORTED_ALARM_CODES:
            return f"alarm-a{alarm[1]}"
        key = value.casefold()
    if config.api_value_renames is not None:
        return config.api_value_renames.get(key, value)
    return value
