"""Read sensor values and device details from cached Cloud responses."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...features.types import FeatureDefinition, FeatureValue
from ..binding_types import (
    CloudBinaryReadingBinding,
    CloudFeatureBinding,
    CloudResponseSource,
    CloudSensorReadingBinding,
)
from ..model_value_reader import (
    get_response_source,
    get_response_value,
    normalize_sensor_value,
)

if TYPE_CHECKING:
    from ..stove import CloudStove


class CloudReading:
    """Read one explicitly identified feature from the existing Cloud cache."""

    def __init__(
        self,
        stove: CloudStove,
        definition: FeatureDefinition,
        binding: CloudFeatureBinding,
    ) -> None:
        self._stove = stove
        self.definition = definition
        self._binding = binding

    @property
    def supported(self) -> bool:
        return self._stove.is_feature_supported(self._binding)

    @property
    def available(self) -> bool:
        if (
            get_response_source(self._binding, self._stove.model_generation)
            is CloudResponseSource.COUNTERS
        ):
            # Live Status success must not make an independently failed counter cache fresh.
            return (
                self.supported
                and self._stove.is_integration_connected_to_cloud
                and self._stove._cloud_provider.counters_update_success
                and self.value is not None
            )
        return self.supported and self._stove.is_connected

    @property
    def raw_text(self) -> str | None:
        value = self._raw_value()
        return value if isinstance(value, str) else None

    def _raw_value(self) -> FeatureValue | None:
        return get_response_value(
            self._binding,
            self._stove.State,
            self._stove.Status,
            self._stove.model_generation,
            counters=self._stove.Counters,
        )

    @property
    def value(self) -> FeatureValue | None:
        if not self.supported:
            return None
        if isinstance(self._binding, CloudSensorReadingBinding):
            return self._stove.get_sensor_value(self._binding)
        return self._raw_value()

    @property
    def has_value(self) -> bool:
        """Check discovery eligibility without reporting a value as consumed."""
        value = self._raw_value()
        if isinstance(self._binding, CloudSensorReadingBinding):
            value = normalize_sensor_value(self._binding, value)
        return self.supported and value is not None


class CloudBinaryReading(CloudReading):
    """Decode optional enable fields and Cloud numeric boolean conventions."""

    @property
    def enabled(self) -> bool:
        binding = self._binding
        assert isinstance(binding, CloudBinaryReadingBinding)
        if (
            binding.sensor_set_config_name is not None
            and binding.sensor_set_name is not None
        ):
            match = self._stove.find_control(
                binding.sensor_set_config_name, binding.sensor_set_name
            )
            if match is None:
                return False
        if binding.enabled_sensor_get_name is None:
            return True
        return (
            get_response_value(
                binding,
                self._stove.State,
                self._stove.Status,
                self._stove.model_generation,
                binding.enabled_sensor_get_name,
                counters=self._stove.Counters,
            )
            is True
        )

    @property
    def value(self) -> bool | None:
        if not self.supported or not self.enabled:
            return None
        binding = self._binding
        assert isinstance(binding, CloudBinaryReadingBinding)
        value = self._raw_value()
        if binding.on_when_positive:
            value = value != 0 if type(value) is int and value >= 0 else None
        if value is not None and binding.inverted:
            value = not value
        assert value is None or isinstance(value, bool)
        return value


class CloudDeviceInfoReading(CloudReading):
    """Expose normalized retained motherboard diagnostics, not raw response fields."""

    @property
    def value(self) -> str | None:
        name = self._binding.sensor_get_name
        assert name is not None
        return self._stove.device_metadata.get_sensor_value(name)

    @property
    def raw_text(self) -> str | None:
        return self.value

    @property
    def has_value(self) -> bool:
        """Use normalized source evidence for discovery, independently of live availability."""
        return self.supported and self.value is not None
