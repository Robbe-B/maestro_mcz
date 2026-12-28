"""Prepare implemented BLE operations using declared capabilities and retained caches."""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, tzinfo

from ..features.catalogue import (
    ResolvedFeature,
    StoveFeatures,
    feature_instance_key,
    match_feature_entry,
)
from ..features.climate import ClimateFeature
from ..features.fan import Fan
from ..features.installation import InstallationFacts
from ..features.types import FeatureValue, Reading
from ..features.water_heater import WaterHeater
from . import feature_bindings
from .binding_types import (
    BleReadingBinding,
    BleRegisterWrite,
    BleRegisterWriteMultiple,
    BleRegisterWriteSequence,
)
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
from .operations.readings import BleReading, prepare_readings
from .operations.readings import installation_facts as read_installation_facts
from .operations.settings import (
    prepare_boolean_settings,
    prepare_choice_settings,
    prepare_numeric_settings,
)
from .operations.water_heater import (
    prepare_water_heaters,
)


@dataclass
class BleOperations:
    """Own retained BLE implementations independently of shared composition.

    Preparation updates metadata and attaches newly eligible implementations.
    Supplied complete captures establish first-observation eligibility; publication
    methods update every retained family together. Neither feature lookup nor
    composition owns acquisition or caches.
    """

    _prepared: StoveFeatures = field(default_factory=StoveFeatures)

    @property
    def prepared_features(self) -> StoveFeatures:
        """Expose the retained contribution without preparing or recovering its inventory."""
        return self._prepared

    def prepare(
        self,
        catalogue: StoveFeatures,
        *,
        connected: Callable[[], bool],
        write: BleRegisterWrite,
        write_sequence: BleRegisterWriteSequence | None = None,
        write_multiple: BleRegisterWriteMultiple | None = None,
        timezone: Callable[[], tzinfo] | None = None,
        data: BleData | None = None,
        information_data: BleData | None = None,
    ) -> StoveFeatures:
        """Return prepared semantic operations while retaining their concrete cache owners."""
        self._prepared = _prepare_features(
            catalogue,
            self._prepared,
            connected=connected,
            write=write,
            write_sequence=write_sequence,
            write_multiple=write_multiple,
            timezone=timezone,
            data=data,
            information_data=information_data,
        )
        return self._prepared

    def iter_readings(self) -> Iterator[BleReading[FeatureValue | datetime]]:
        """Inspect retained cache owners for publication and cached-only diagnostics."""
        sources: list[
            Reading[FeatureValue | datetime] | Fan | ClimateFeature | WaterHeater
        ] = [
            *(entry.operation for entry in self._prepared.readings),
            *(entry.operation for entry in self._prepared.binary_readings),
            *(entry.operation for entry in self._prepared.system_info),
            *(entry.operation for entry in self._prepared.switches),
            *(entry.operation for entry in self._prepared.choices),
            *(entry.operation for entry in self._prepared.numbers),
            *(entry.operation for entry in self._prepared.fans),
            *(entry.operation for entry in self._prepared.climates),
            *(entry.operation for entry in self._prepared.water_heaters),
            *(entry.operation for entry in self._prepared.clocks),
            *(entry.operation for entry in self._prepared.clock_sync),
        ]
        for source in sources:
            if isinstance(source, BleReading):
                yield source

    def iter_measurements(self) -> Iterator[BleReading[FeatureValue | datetime]]:
        """Inspect the owners that receive one atomic recurring live publication."""
        return (source for source in self.iter_readings() if not source.is_information)

    def iter_information(self) -> Iterator[BleReading[FeatureValue | datetime]]:
        """Inspect independently acquired information without changing its capture time."""
        return (source for source in self.iter_readings() if source.is_information)

    def invalidate_measurements(self, *, new_session: bool = False) -> None:
        """Withdraw live availability before acquisition or confirmed session replacement."""
        for source in self.iter_measurements():
            source.invalidate(new_session=new_session)

    def invalidate_information(self) -> None:
        """A new or released session cannot borrow the previous link's information."""
        for source in self.iter_information():
            source.invalidate()

    def invalidate(self) -> None:
        """Revoke both publications without discarding retained operation identities."""
        self.invalidate_measurements()
        self.invalidate_information()

    def publish_measurements(self, data: BleData) -> None:
        """Supply one validated complete batch, never partial controller evidence."""
        for source in self.iter_measurements():
            source.data = data

    def publish_information(self, data: BleData) -> None:
        """Supply one complete information capture with its original acquisition times."""
        for source in self.iter_information():
            source.data = data

    @property
    def software_version(self) -> str | None:
        """Read physical software metadata from the owned motherboard implementation."""
        for entry in self._prepared.system_info:
            if entry.operation.definition.key == "motherboard_firmware":
                value = entry.operation.value
                return value if isinstance(value, str) else None
        return None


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


def _prepare_features(
    catalogue: StoveFeatures,
    previous: StoveFeatures,
    *,
    connected: Callable[[], bool],
    write: BleRegisterWrite,
    write_sequence: BleRegisterWriteSequence | None = None,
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
    previous_information = list(_operations(previous.system_info))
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
    information = [
        item
        for item in prepare_readings(
            feature_bindings.SYSTEM_INFO_READINGS,
            connected,
            previous_information,
            information=True,
            data=information_data,
        )
        if item.available or item in previous_information
    ]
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
        catalogue.switches,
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
