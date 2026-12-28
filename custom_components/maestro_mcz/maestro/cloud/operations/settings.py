"""Read adjustable settings and encode their values for Cloud commands."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from ...features.errors import FeatureUnavailable
from ...features.types import (
    FeatureDefinition,
    FeatureValue,
    NumericRange,
    validate_choice_value,
    validate_numeric_value,
)
from ..binding_types import (
    CloudChoiceSettingBinding,
    CloudFeatureBinding,
)
from ..requests.activate_program import ProgramCommand
from ..responses.model import SensorConfiguration
from .readings import CloudReading

if TYPE_CHECKING:
    from ..stove import CloudStove


class CloudSetting(CloudReading):
    """Prepare scalar writes from the declaration at actual Cloud admission.

    Installation support and current model permission are separate from an observed
    value. Neither a cached value nor a previously admitted request grants a write.
    """

    def __init__(
        self,
        stove: CloudStove,
        definition: FeatureDefinition,
        binding: CloudFeatureBinding,
        command: SensorConfiguration,
        enabled: Callable[[], bool],
    ) -> None:
        super().__init__(stove, definition, binding)
        self._command = command
        self._model_permits_write = enabled

    @property
    def writable(self) -> bool:
        """Combine installation eligibility and permission, not observation presence.

        Cloud admission checks the connection later. Unlike BLE's cached-word
        settings, these commands do not require a current value before writing.
        """
        return self.supported and self._model_permits_write()

    async def _send(self, prepare_value: Callable[[], FeatureValue]) -> None:
        """Validate and encode once under the stove's existing Cloud admission lock."""

        def prepare() -> list[ProgramCommand]:
            self._stove.require_feature_support(self._binding)
            if not self._model_permits_write():
                raise FeatureUnavailable("Cloud setting is not currently writable")
            # Keep request validation here so missing limits/options retain their
            # specific error rather than becoming a generic permission failure.
            return [
                ProgramCommand(self._command.configuration.sensor_id, prepare_value())
            ]

        await self._stove.activateProgramMultipleCommands(
            self._command.configuration_id, prepare
        )


class CloudBooleanSetting(CloudSetting):
    """Expose explicit boolean values independently of command addresses."""

    @property
    def value(self) -> bool | None:
        value = super().value
        assert value is None or isinstance(value, bool)
        return value

    async def set_value(self, value: bool) -> None:
        await self._send(lambda: value)


class CloudNumericSetting(CloudSetting):
    """Validate advertised limits before lossless whole-number command conversion."""

    def __init__(
        self,
        stove: CloudStove,
        definition: FeatureDefinition,
        binding: CloudFeatureBinding,
        command: SensorConfiguration,
        bounds: Callable[[], NumericRange | None],
        enabled: Callable[[], bool],
    ) -> None:
        super().__init__(stove, definition, binding, command, enabled)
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
        def prepare_value() -> int | float:
            bounds = validate_numeric_value(value, self.bounds)
            return int(value) if bounds.integer else value

        await self._send(prepare_value)


class CloudChoiceSetting(CloudSetting):
    """Keep option encoding and advertised variants local to Cloud."""

    def __init__(
        self,
        stove: CloudStove,
        definition: FeatureDefinition,
        binding: CloudChoiceSettingBinding,
        command: SensorConfiguration,
        options: Callable[[], tuple[str, ...]],
        enabled: Callable[[], bool],
    ) -> None:
        super().__init__(stove, definition, binding, command, enabled)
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
        def prepare_value() -> int:
            validate_choice_value(value, self.options)
            mappings = self._mappings
            encoded = next(
                (key for key, option in mappings.items() if option == value), value
            )
            return int(encoded)

        await self._send(prepare_value)
