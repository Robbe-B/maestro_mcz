"""Read and interpret definition-declared fields from cached API responses.

Resolve response sources, canonical aliases and counter units without I/O or
cache mutation. Return values, not localized labels; polling, translation
coverage diagnostics and logging policy belong to callers outside this reader.
"""

import re
from typing import assert_never, cast

from ..features.installation import InstallationFacts
from .binding_types import (
    CloudCounterBinding,
    CloudFeatureBinding,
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
    if (
        isinstance(config, CloudSensorReadingBinding)
        and model_generation is StoveGeneration.M1
    ):
        if sensor_get_name is None and config.sensor_get_name_m1 is not None:
            name = config.sensor_get_name_m1
        if config.status_condition_m1 is not None:
            status_name, expected = config.status_condition_m1
            if (
                read_response_value(
                    CloudResponseSource.STATUS, state, status, status_name
                )
                is not expected
            ):
                return None
    if name is None:
        raise ValueError("A response reading requires a sensor name")
    return read_response_value(source, state, status, name, counters=counters)


def installation_facts(
    state: State | None, generation: StoveGeneration
) -> InstallationFacts:
    """Translate cached Cloud selectors without deciding support or freshness.

    An absent, boolean or malformed selector is unknown. M2 uses one installation
    selector for all circuits. M1's two optional inputs remain independent.
    """
    if state is None:
        return InstallationFacts()
    if generation is StoveGeneration.M2_PLUS:
        value = read_response_value(CloudResponseSource.STATE, state, None, "conf_imp")
        code = value if type(value) is int else None
        return InstallationFacts(code, code, code)
    domestic = read_response_value(CloudResponseSource.STATE, state, None, "ingr_ntc3")
    buffer = read_response_value(CloudResponseSource.STATE, state, None, "ingr_ntc2")
    return InstallationFacts(
        domestic_water=domestic if type(domestic) is int else None,
        buffer=buffer if type(buffer) is int else None,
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
