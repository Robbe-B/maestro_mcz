"""Prepare implemented BLE operations using declared capabilities and retained caches."""

from collections.abc import Awaitable, Callable, Iterable
from datetime import tzinfo

from ..features.catalogue import ResolvedFeature, StoveFeatures
from . import feature_bindings
from .binding_types import BleReadingBinding, BleRegisterWrite, BleRegisterWriteMultiple
from .operations.climate import prepare_climates
from .operations.clock import prepare_clocks
from .operations.fan import prepare_fans
from .operations.readings import prepare_readings
from .operations.settings import (
    prepare_boolean_settings,
    prepare_choice_settings,
    prepare_numeric_settings,
)


def _operations[Operation](
    entries: Iterable[ResolvedFeature[Operation]],
) -> Iterable[Operation]:
    return (item.operation for item in entries)


def _entry[Operation, T](
    operation: Operation, binding: BleReadingBinding[T]
) -> ResolvedFeature[Operation]:
    return ResolvedFeature(operation, binding.presentation_key, binding.identity_suffix)


def prepare_features(
    catalogue: StoveFeatures,
    previous: StoveFeatures,
    *,
    connected: Callable[[], bool],
    write: BleRegisterWrite,
    write_sequence: Callable[[tuple[tuple[int, int], ...]], Awaitable[None]]
    | None = None,
    write_multiple: BleRegisterWriteMultiple | None = None,
    timezone: Callable[[], tzinfo] | None = None,
) -> StoveFeatures:
    """Prepare each implemented family at its owner, never reconstruct Cloud operations.

    The catalogue carries normalized model choices independently of source
    availability. Retained readers keep their acquisition and freshness policy.
    """

    previous_readings = _operations(previous.readings)
    previous_information = _operations(previous.system_info)
    readings = prepare_readings(
        feature_bindings.SENSOR_READINGS,
        connected,
        previous_readings,
    )
    information = prepare_readings(
        feature_bindings.SYSTEM_INFO_READINGS,
        connected,
        previous_information,
        information=True,
    )
    binary = prepare_readings(
        feature_bindings.BINARY_READINGS,
        connected,
        _operations(previous.binary_readings),
    )
    settings = prepare_boolean_settings(
        feature_bindings.BOOLEAN_SETTINGS,
        connected,
        write,
        _operations(previous.switches),
    )
    choices = prepare_choice_settings(
        feature_bindings.CHOICE_SETTINGS,
        connected,
        write,
        catalogue.choices,
        _operations(previous.choices),
    )
    numbers = prepare_numeric_settings(
        feature_bindings.NUMERIC_SETTINGS,
        connected,
        write,
        catalogue.numbers,
        _operations(previous.numbers),
    )
    return StoveFeatures(
        clocks=(
            prepare_clocks(
                feature_bindings.CLOCK,
                connected,
                write_multiple,
                timezone,
                catalogue.clocks,
                _operations(previous.clocks),
            )
            if write_multiple is not None and timezone is not None
            else []
        ),
        clock_sync=(
            prepare_clocks(
                feature_bindings.CLOCK_SYNC,
                connected,
                write_multiple,
                timezone,
                catalogue.clock_sync,
                _operations(previous.clock_sync),
            )
            if write_multiple is not None and timezone is not None
            else []
        ),
        readings=[_entry(item, item.binding) for item in readings],
        system_info=[_entry(item, item.binding) for item in information],
        binary_readings=[_entry(item, item.binding) for item in binary],
        switches=[_entry(item, item.binding) for item in settings],
        choices=[_entry(item, item.binding) for item in choices],
        numbers=[_entry(item, item.binding) for item in numbers],
        climates=prepare_climates(
            feature_bindings.CLIMATES,
            connected,
            write,
            catalogue.climates,
            _operations(previous.climates),
        ),
        fans=(
            prepare_fans(
                feature_bindings.FANS,
                connected,
                write_sequence,
                catalogue.fans,
                _operations(previous.fans),
            )
            if write_sequence is not None
            else []
        ),
    )
