"""Cloud-specific action values and command resolution."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..features.errors import FeatureUnavailable
from .binding_types import CloudActionBinding, ControlValueType
from .responses.model import SensorConfiguration

if TYPE_CHECKING:
    from .stove import CloudStove


def get_action_value(command: SensorConfiguration) -> bool | int | None:
    """Resolve the model's declared action value without a live controller."""
    control = command.configuration
    if control.type == ControlValueType.BOOLEAN.value:
        return True
    if control.type == ControlValueType.INT.value:
        assert control.variants is not None
        assert control.mappings is not None
        if "reset" in control.variants and "reset" in control.mappings:
            return int(control.mappings["reset"])
    return None


class CloudAction:
    """Keep boolean toggles and numeric reset encodings out of button entities."""

    def __init__(
        self,
        stove: CloudStove,
        binding: CloudActionBinding,
        command: SensorConfiguration,
    ) -> None:
        self._stove = stove
        self._binding = binding
        self._command = command
        self._value = get_action_value(command)

    @property
    def supported(self) -> bool:
        return self._value is not None and self._stove.is_feature_supported(
            self._binding
        )

    @property
    def available(self) -> bool:
        return self._stove.is_connected and self.supported

    async def invoke(self) -> None:
        self._stove.require_feature_support(self._binding)
        if self._value is None:
            raise FeatureUnavailable("The model does not advertise an action value")
        await self._stove.activateProgram(
            self._command.configuration.sensor_id,
            self._command.configuration_id,
            self._value,
        )
