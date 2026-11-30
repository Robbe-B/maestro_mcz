"""Read adjustable settings and encode their values for Cloud commands."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..features.types import FeatureDefinition, FeatureValue, NumericRange
from .binding_types import (
    CloudChoiceSettingBinding,
    CloudFeatureBinding,
    ControlValueType,
)
from .readings import CloudReading
from .responses.model import SensorConfiguration

if TYPE_CHECKING:
    from .stove import CloudStove


def get_numeric_bounds(command: SensorConfiguration) -> NumericRange | None:
    """Read advertised number bounds independently of any live controller."""
    control = command.configuration
    if control.type not in {ControlValueType.INT.value, ControlValueType.DOUBLE.value}:
        return None
    return NumericRange(
        float(control.min or 0),
        float(control.max or 100),
        control.type == ControlValueType.INT.value,
    )


def get_choice_options(
    binding: CloudChoiceSettingBinding, command: SensorConfiguration
) -> tuple[str, ...]:
    """Apply the same stable option names to live and metadata-only entities."""
    control = command.configuration
    if control.type != ControlValueType.INT.value or not control.min or not control.max:
        return ()
    aliases = binding.value_mappings or {}
    return tuple(
        aliases.get(str(value), str(value))
        for value in range(int(control.min), int(control.max) + 1)
    )


class CloudSetting(CloudReading):
    """Keep the resolved command private to the Cloud implementation."""

    def __init__(
        self,
        stove: CloudStove,
        definition: FeatureDefinition,
        binding: CloudFeatureBinding,
        command: SensorConfiguration,
    ) -> None:
        super().__init__(stove, definition, binding)
        self._command = command

    @property
    def writable(self) -> bool:
        return self.supported

    async def _send(self, value: FeatureValue) -> None:
        self._stove.require_feature_support(self._binding)
        await self._stove.activateProgram(
            self._command.configuration.sensor_id, self._command.configuration_id, value
        )


class CloudBooleanSetting(CloudSetting):
    """Expose explicit boolean values independently of command addresses."""

    @property
    def value(self) -> bool | None:
        value = super().value
        assert value is None or isinstance(value, bool)
        return value

    async def set_value(self, value: bool) -> None:
        await self._send(value)


class CloudNumericSetting(CloudSetting):
    """Preserve advertised number bounds and whole-number command conversion."""

    @property
    def value(self) -> float | None:
        value = super().value
        assert value is None or isinstance(value, (int, float))
        return value

    @property
    def bounds(self) -> NumericRange | None:
        return get_numeric_bounds(self._command)

    async def set_value(self, value: float) -> None:
        bounds = self.bounds
        await self._send(int(value) if bounds is not None and bounds.integer else value)


class CloudChoiceSetting(CloudSetting):
    """Keep option encoding and advertised variants local to Cloud."""

    @property
    def _mappings(self) -> dict[str, int | str]:
        # Never add presentation aliases to the server's cached model mapping.
        mappings = dict(self._command.configuration.mappings or {})
        binding = self._binding
        assert isinstance(binding, CloudChoiceSettingBinding)
        mappings.update(binding.value_mappings or {})
        return mappings

    @property
    def options(self) -> tuple[str, ...]:
        binding = self._binding
        assert isinstance(binding, CloudChoiceSettingBinding)
        return get_choice_options(binding, self._command)

    @property
    def value(self) -> str | None:
        value = super().value
        text = str(value) if value is not None else None
        if text is not None and text in self._mappings:
            mapped = self._mappings[text]
            assert isinstance(mapped, str)
            return mapped
        return text

    async def set_value(self, value: str) -> None:
        mappings = self._mappings
        encoded = next(
            (key for key, option in mappings.items() if option == value), value
        )
        await self._send(int(encoded))
