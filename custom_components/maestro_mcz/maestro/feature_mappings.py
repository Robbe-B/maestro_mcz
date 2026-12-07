"""Assemble transport readings for the same shared feature and retained operation.

Concrete fields, registers and decoders belong to each transport's bindings.
This composition knows the implemented transports; shared feature contracts do not.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from ..transport_failover import TransportFailover
from .ble import feature_bindings as ble_bindings
from .ble.binding_types import BleReadingBinding
from .ble.readings import READING_MAX_AGE, BleReading
from .features.catalogue import ResolvedFeature, StoveFeatures
from .features.types import CachedReading, FeatureValue, Reading, SensorReading


@dataclass
class ConfiguredTransportReading[T: FeatureValue]:
    """Retain one entity-facing operation while its configured live path changes.

    Value and availability callbacks read existing caches only; they neither acquire
    data nor switch the physical transport.
    """

    policy: TransportFailover
    ble: BleReading[T]
    cloud: Reading[T] | None = None
    operation: CachedReading[T] = field(init=False)

    def __post_init__(self) -> None:
        self.operation = CachedReading(
            self.ble.definition, self._value, self._available
        )

    def _value(self) -> T | None:
        if self.policy.phase == "ble":
            return self.ble.value
        return (
            self.cloud.value
            if self.policy.phase == "cloud"
            and self.cloud is not None
            and self.cloud.available
            else None
        )

    def _available(self) -> bool:
        if self.policy.phase == "ble":
            return self.ble.available
        return (
            self.policy.phase == "cloud"
            and self.cloud is not None
            and self.cloud.available
        )


def _wire_readings(
    features: StoveFeatures,
    policy: TransportFailover,
    readings: list[ConfiguredTransportReading[FeatureValue]],
    binary_readings: list[ConfiguredTransportReading[bool]],
    ble_connected: Callable[[], bool],
    system_info: list[ConfiguredTransportReading[FeatureValue]],
) -> None:
    """Join owned BLE mappings to prepared Cloud operations by semantic identity."""
    _wire_sensor_readings(
        features.readings, ble_bindings.SENSOR_READINGS, policy, readings, ble_connected
    )
    _wire_sensor_readings(
        features.system_info,
        ble_bindings.SYSTEM_INFO_READINGS,
        policy,
        system_info,
        ble_connected,
        max_age=None,
    )
    for binary_binding in ble_bindings.BINARY_READINGS:
        binary_entry = next(
            (
                entry
                for entry in features.binary_readings
                if entry.operation.definition.key == binary_binding.feature.key
                and (
                    binary_binding.identity_suffix is None
                    or entry.identity_suffix == binary_binding.identity_suffix
                )
            ),
            None,
        )
        binary_operation = _configure_reading(
            policy,
            binary_binding,
            binary_readings,
            ble_connected,
            binary_entry.operation if binary_entry is not None else None,
        )
        if binary_entry is None:
            features.binary_readings.append(
                ResolvedFeature(
                    binary_operation,
                    binary_binding.presentation_key,
                    binary_binding.identity_suffix,
                )
            )
        else:
            binary_entry.operation = binary_operation


def _wire_sensor_readings(
    entries: list[ResolvedFeature[SensorReading]],
    bindings: tuple[BleReadingBinding[FeatureValue], ...],
    policy: TransportFailover,
    resources: list[ConfiguredTransportReading[FeatureValue]],
    connected: Callable[[], bool],
    *,
    max_age: int | None = READING_MAX_AGE,
) -> None:
    """Use the same retained sensor operation for live and independently refreshed information."""
    for binding in bindings:
        existing = next(
            (
                entry
                for entry in entries
                if entry.operation.definition.key == binding.feature.key
                and (
                    binding.identity_suffix is None
                    or entry.identity_suffix == binding.identity_suffix
                )
            ),
            None,
        )
        operation = _configure_reading(
            policy,
            binding,
            resources,
            connected,
            existing.operation if existing is not None else None,
            max_age=max_age,
        )
        if existing is None:
            entries.append(
                ResolvedFeature(
                    operation, binding.presentation_key, binding.identity_suffix
                )
            )
        else:
            existing.operation = operation


def _configure_reading[T: FeatureValue](
    policy: TransportFailover,
    binding: BleReadingBinding[T],
    resources: list[ConfiguredTransportReading[T]],
    ble_connected: Callable[[], bool],
    cloud: Reading[T] | None,
    *,
    max_age: int | None = READING_MAX_AGE,
) -> CachedReading[T]:
    """Retain typed operations without making the wire decoder own entity lifecycle.

    Re-enumeration can pass our cached wrapper back as ``cloud``. Keep the original
    Cloud reader instead of making the wrapper its own fallback.
    """
    configured = next((item for item in resources if item.ble.binding == binding), None)
    if configured is None:
        configured = ConfiguredTransportReading(
            policy, BleReading(binding, ble_connected, max_age=max_age)
        )
        resources.append(configured)
    if cloud is not configured.operation:
        configured.cloud = cloud
    return configured.operation
