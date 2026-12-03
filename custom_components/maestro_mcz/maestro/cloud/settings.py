"""Read adjustable settings and encode their values for Cloud commands."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from ..features.errors import FeatureUnavailable
from ..features.types import FeatureDefinition, FeatureValue, NumericRange
from .binding_types import (
    CloudChoiceSettingBinding,
    CloudFeatureBinding,
)
from .readings import CloudReading
from .responses.model import SensorConfiguration

if TYPE_CHECKING:
    from .stove import CloudStove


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

    def __init__(
        self,
        stove: CloudStove,
        definition: FeatureDefinition,
        binding: CloudFeatureBinding,
        command: SensorConfiguration,
        bounds: Callable[[], NumericRange | None],
    ) -> None:
        super().__init__(stove, definition, binding, command)
        self._bounds = bounds

    @property
    def value(self) -> float | None:
        value = super().value
        assert value is None or isinstance(value, (int, float))
        return value

    @property
    def bounds(self) -> NumericRange | None:
        return self._bounds()

    @property
    def writable(self) -> bool:
        return super().writable and self.bounds is not None

    async def set_value(self, value: float) -> None:
        bounds = self.bounds
        if bounds is None:
            raise FeatureUnavailable("The model does not declare valid numeric limits")
        await self._send(int(value) if bounds.integer else value)


class CloudChoiceSetting(CloudSetting):
    """Keep option encoding and advertised variants local to Cloud."""

    def __init__(
        self,
        stove: CloudStove,
        definition: FeatureDefinition,
        binding: CloudChoiceSettingBinding,
        command: SensorConfiguration,
        options: Callable[[], tuple[str, ...]],
    ) -> None:
        super().__init__(stove, definition, binding, command)
        self._options = options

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
        return self._options()

    @property
    def writable(self) -> bool:
        return super().writable and bool(self.options)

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
        if not self.options:
            raise FeatureUnavailable("The model does not declare usable options")
        mappings = self._mappings
        encoded = next(
            (key for key, option in mappings.items() if option == value), value
        )
        await self._send(int(encoded))
