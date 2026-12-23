"""Prepare implemented BLE operations using declared capabilities and retained caches."""

from collections.abc import Awaitable, Callable, Iterable
from datetime import tzinfo

from ..features.catalogue import (
    ResolvedFeature,
    StoveFeatures,
    feature_instance_key,
    match_feature_entry,
)
from ..features.installation import InstallationFacts
from . import feature_bindings
from .binding_types import BleReadingBinding, BleRegisterWrite, BleRegisterWriteMultiple
from .data import (
    HEATING_WATER_LIMIT_BLOCK,
    MEASUREMENT_BLOCKS,
    BleData,
    MeasurementBlock,
)
from .operations.actions import prepare_actions
from .operations.climate import prepare_climates
from .operations.clock import prepare_clocks
from .operations.fan import prepare_fans
from .operations.readings import installation_facts as read_installation_facts
from .operations.readings import prepare_readings
from .operations.settings import (
    prepare_boolean_settings,
    prepare_choice_settings,
    prepare_numeric_settings,
)
from .operations.water_heater import (
    prepare_water_heaters,
)


def installation_facts(data: BleData) -> InstallationFacts:
    """Normalize the current BLE selector before decoding saved model eligibility."""
    return read_installation_facts(
        data, feature_bindings.INSTALLATION_CONFIGURATION_ADDRESS
    )


def measurement_blocks(catalogue: StoveFeatures) -> tuple[MeasurementBlock, ...]:
    """Acquire the independent flow cap only for an implemented heating-water control."""
    for entry in catalogue.water_heaters:
        if entry.water_heater is None or not entry.water_heater().enabled:
            continue
        if any(
            binding.feature == entry.operation.definition
            and binding.maximum_temperature is not None
            for binding in feature_bindings.WATER_HEATERS
        ):
            return (*MEASUREMENT_BLOCKS, HEATING_WATER_LIMIT_BLOCK)
    return MEASUREMENT_BLOCKS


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
    data: BleData | None = None,
    information_data: BleData | None = None,
) -> StoveFeatures:
    """Prepare each implemented family at its owner, never reconstruct Cloud operations.

    The catalogue carries normalized model choices independently of source
    availability. Retained readers keep their acquisition and freshness policy.
    """

    previous_readings = list(_operations(previous.readings))
    previous_information = _operations(previous.system_info)
    readings = prepare_readings(
        feature_bindings.SENSOR_READINGS,
        connected,
        previous_readings,
        declarations=catalogue.readings,
        data=data,
    )
    information_instances: set[int] = set()
    readings.extend(
        item
        for item in prepare_readings(
            feature_bindings.INFORMATION_READINGS,
            connected,
            previous_readings,
            information=True,
            data=information_data,
        )
        if item.available
        or item in previous_readings
        or match_feature_entry(
            catalogue.readings,
            feature_instance_key(
                item.definition,
                item.binding.presentation_key,
                item.binding.identity_suffix,
            ),
            information_instances,
        )
        is not None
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
        declarations=catalogue.binary_readings,
        data=data,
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
        actions=prepare_actions(
            feature_bindings.ACTIONS,
            connected,
            write,
            catalogue.actions,
            _operations(previous.actions),
        ),
        water_heaters=prepare_water_heaters(
            feature_bindings.WATER_HEATERS,
            connected,
            write,
            catalogue.water_heaters,
            _operations(previous.water_heaters),
        ),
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
        readings=[
            ResolvedFeature(
                item,
                item.binding.presentation_key,
                item.binding.identity_suffix,
                requirement=item.requirement,
            )
            for item in readings
        ],
        system_info=[_entry(item, item.binding) for item in information],
        binary_readings=[
            ResolvedFeature(
                item,
                item.binding.presentation_key,
                item.binding.identity_suffix,
                requirement=item.requirement,
            )
            for item in binary
        ],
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
